// The windows Android draws into. Each is a real Surface with Android's own queue of buffers behind it, so
// all that an app or the framework can do with a Surface works as on a phone: EGL, lockCanvas, a native
// lock, a codec. On a phone SurfaceFlinger is at the other end of the queue; here it is the receiver that
// kd_window_open is given. libmediandk's AImageReader makes both ends without a service.
//
// The receiver holds up to four pictures: two that the desktop has (the one on the screen and the one that is
// to take its place), the newest, which may not have been sent yet, and room to take the next, which then
// replaces the newest. With less, a drawing thread could wait for a buffer that only the main thread can get
// back from the desktop, while the main thread waits for it (T97). Android's queue makes buffers only as they
// are needed, and lets the drawing thread wait when all are in use.
#include "graphics.h"

enum { SHOWN_AT_MOST = 4, FORMAT_RGBA_8888 = 1 };

struct image_listener {
    void *receiver;
    void (*available)(void *receiver, void *reader);
};

// Written once, under the lock, by whoever opens the first window.
static struct {
    pthread_mutex_t lock;
    int state;  // 0: not tried, 1: ready, -1: missing
    int (*new_reader)(int width, int height, int format, uint64_t usage, int most, void **reader);
    void (*delete_reader)(void *reader);
    int (*set_listener)(void *reader, struct image_listener *listener);
    int (*get_window)(void *reader, struct window **window);
    int (*set_size)(void *reader, int width, int height);
    int (*acquire)(void *reader, void **image, int *fence);
    void (*give_back)(void *image, int fence);
    int (*get_buffer)(const void *image, void **hardware_buffer);
    const struct native_handle *(*get_handle)(const void *hardware_buffer);
} media;

struct kd_window {
    void *reader;
    struct window *native;
    kd_show *show;
    void *receiver;
    // Guards what follows. T91: also held around every call to the reader that takes its lock, so that once
    // `closing` is set nobody waits for that lock.
    pthread_mutex_t lock;
    int closing;
    struct kd_picture pictures[SHOWN_AT_MOST];
};

static int find_functions(void) {
    static const struct {
        const char *library, *name;
        void *into;
    } wanted[] = {
        {"libmediandk.so", "AImageReader_newWithUsage", &media.new_reader},
        {"libmediandk.so", "AImageReader_delete", &media.delete_reader},
        {"libmediandk.so", "AImageReader_setImageListener", &media.set_listener},
        {"libmediandk.so", "AImageReader_getWindow", &media.get_window},
        {"libmediandk.so", "AImageReader_setDefaultBufferSize", &media.set_size},
        {"libmediandk.so", "AImageReader_acquireNextImageAsync", &media.acquire},
        {"libmediandk.so", "AImage_deleteAsync", &media.give_back},
        {"libmediandk.so", "AImage_getHardwareBuffer", &media.get_buffer},
        {"libnativewindow.so", "AHardwareBuffer_getNativeHandle", &media.get_handle},
    };
    for (size_t i = 0; i < sizeof wanted / sizeof *wanted; i++) {
        void *library = dlopen(wanted[i].library, RTLD_NOW);
        void *function = library ? dlsym(library, wanted[i].name) : NULL;
        if (function == NULL) {
            kd_warn("no windows: %s", dlerror());
            return 0;
        }
        memcpy(wanted[i].into, &function, sizeof function);
    }
    return 1;
}

static int ready(void) {
    pthread_mutex_lock(&media.lock);
    if (media.state == 0) media.state = find_functions() ? 1 : -1;
    int state = media.state;
    pthread_mutex_unlock(&media.lock);
    return state > 0;
}

// Takes the next picture out of the queue. NULL if there is none, or if the receiver has not given back
// enough: kd_picture_release looks again.
static struct kd_picture *next_picture(struct kd_window *window) {
    struct kd_picture *picture = NULL;
    pthread_mutex_lock(&window->lock);
    for (int i = 0; i < SHOWN_AT_MOST && picture == NULL && !window->closing; i++)
        if (window->pictures[i].image == NULL) picture = &window->pictures[i];
    if (picture != NULL) {
        void *image = NULL;
        int fence = -1;
        if (media.acquire(window->reader, &image, &fence) != 0 || image == NULL) {
            picture = NULL;
        } else {
            void *hardware = NULL;
            media.get_buffer(image, &hardware);
            *picture = (struct kd_picture){kd_buffer_of(hardware ? media.get_handle(hardware) : NULL), fence,
                                           image, window, 0, 0};
        }
    }
    pthread_mutex_unlock(&window->lock);
    return picture;
}

static void show_what_is_there(void *receiver, void *reader) {
    (void)reader;
    struct kd_window *window = receiver;
    struct kd_picture *picture;
    while ((picture = next_picture(window)) != NULL) {
        if (picture->buffer != NULL) {
            window->show(window->receiver, picture);
        } else {
            kd_warn("a picture in a buffer that is not ours was left out");
            kd_picture_release(picture, picture->fence);
        }
    }
}

KD_EXPORT struct kd_window *kd_window_open(int width, int height, kd_show *show, void *receiver) {
    return kd_window_open_as(width, height, 0, show, receiver);
}

KD_EXPORT struct kd_window *kd_window_open_as(int width, int height, uint64_t usage, kd_show *show,
                                              void *receiver) {
    struct kd_window *window = ready() ? calloc(1, sizeof *window) : NULL;
    if (window == NULL) return NULL;
    window->show = show;
    window->receiver = receiver;
    // Usage 0: whoever draws says what the buffer is for. A canvas then gets plain memory, which is fast for
    // the processor, and the driver gets the chip's (buffers.c).
    if (media.new_reader(width > 0 ? width : 1, height > 0 ? height : 1, FORMAT_RGBA_8888, usage,
                         SHOWN_AT_MOST, &window->reader) != 0) {
        kd_warn("no window of %d x %d", width, height);
        free(window);
        return NULL;
    }
    struct image_listener listener = {window, show_what_is_there};
    media.get_window(window->reader, &window->native);
    // An image reader's queue throws pictures away when they come faster than they are taken, unless the one
    // who draws has a limit for waiting. Ours is ten years: a window that nobody shows needs no pictures.
    window->native->perform(window->native, WINDOW_SET_DEQUEUE_TIMEOUT, 315360000000000000L);
    media.set_listener(window->reader, &listener);
    return window;
}

KD_EXPORT struct window *kd_window_native(struct kd_window *window) {
    return window->native;
}

KD_EXPORT void kd_window_resize(struct kd_window *window, int width, int height) {
    if (width > 0 && height > 0) media.set_size(window->reader, width, height);
}

KD_EXPORT int kd_picture_return(struct kd_picture *picture, int fence) {
    struct kd_window *window = picture->window;
    pthread_mutex_lock(&window->lock);
    int closing = window->closing;
    if (!closing) {
        media.give_back(picture->image, fence);
        picture->image = NULL;
    }
    pthread_mutex_unlock(&window->lock);
    // kd_window_close gives the picture back.
    if (closing && fence >= 0) close(fence);
    return !closing;
}

KD_EXPORT void kd_picture_release(struct kd_picture *picture, int fence) {
    struct kd_window *window = picture->window;
    // One may have been waiting for this.
    if (kd_picture_return(picture, fence)) show_what_is_there(window, window->reader);
}

KD_EXPORT void kd_window_close(struct kd_window *window) {
    // T91: the reader holds its lock while it waits for the thread that shows. From here on that thread, and
    // whoever gives a picture back, leaves the reader alone.
    pthread_mutex_lock(&window->lock);
    window->closing = 1;
    pthread_mutex_unlock(&window->lock);
    // Waits for the thread that shows, and frees whoever waits for a buffer.
    media.delete_reader(window->reader);
    // The buffers have gone back with the reader; what described them has not.
    for (int i = 0; i < SHOWN_AT_MOST; i++)
        if (window->pictures[i].image != NULL) media.give_back(window->pictures[i].image, -1);
    free(window);
}
