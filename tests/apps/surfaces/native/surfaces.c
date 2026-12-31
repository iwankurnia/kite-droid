/* Draws into a surface with the functions of android/native_window.h: once for a view of the app's, and once
 * as a whole activity that has no Java of its own. */

#include "bionic.h"

// android/native_window.h
struct ANativeWindow;
struct picture {
    int width, height, stride, format;
    void *bits;
    unsigned reserved[6];
};
enum { RGBX_8888 = 2, RGB_565 = 4 };
struct ANativeWindow *ANativeWindow_fromSurface(void *env, void *surface);
void ANativeWindow_release(struct ANativeWindow *window);
int ANativeWindow_setBuffersGeometry(struct ANativeWindow *window, int width, int height, int format);
int ANativeWindow_lock(struct ANativeWindow *window, struct picture *into, void *changed);
int ANativeWindow_unlockAndPost(struct ANativeWindow *window);

#define EXPORT __attribute__((visibility("default")))
enum { SIDE = 384, BAR = 48, INFO = 4 };

static void say(const char *what) {
    __android_log_print(INFO, "surfaces", "%s", what);
}

EXPORT void Java_org_kitedroid_surfaces_MainActivity_drawNatively(void *env, void *class, void *surface,
                                                                  int step) {
    enum { YELLOW = 0xffe0, RED = 0xf800 };
    (void)class;
    struct ANativeWindow *window = ANativeWindow_fromSurface(env, surface);
    struct picture picture;
    ANativeWindow_setBuffersGeometry(window, SIDE, SIDE, RGB_565);
    if (ANativeWindow_lock(window, &picture, NULL) == 0) {
        unsigned short *row = picture.bits;
        int bar = 3 * step % (SIDE - BAR);
        for (int y = 0; y < picture.height; y++, row += picture.stride)
            for (int x = 0; x < picture.width; x++) row[x] = x >= bar && x < bar + BAR ? RED : YELLOW;
        ANativeWindow_unlockAndPost(window);
    }
    ANativeWindow_release(window);
}

// android/native_activity.h: the beginning of it.
struct activity;
struct callbacks {
    void *start, *resume, *save, *pause, *stop, *destroy, *focus;
    void (*window_created)(struct activity *activity, struct ANativeWindow *window);
    void *resized, *redraw;
    void (*window_destroyed)(struct activity *activity, struct ANativeWindow *window);
};
struct activity {
    struct callbacks *callbacks;
};

static long thread;
static int stopped;

// Violet with a white bar, in half the window's width and height or so: it is stretched.
static void *draw(void *given) {
    enum { WIDTH = 160, HEIGHT = 240 };
    struct ANativeWindow *window = given;
    ANativeWindow_setBuffersGeometry(window, WIDTH, HEIGHT, RGBX_8888);
    for (int step = 0; !__atomic_load_n(&stopped, __ATOMIC_ACQUIRE); step++) {
        struct picture picture;
        if (ANativeWindow_lock(window, &picture, NULL) != 0) break;
        // The fourth byte is 0: it means nothing in this format.
        const unsigned violet = 0x00ff4080, white = 0x00ffffff;
        unsigned *row = picture.bits;
        int bar = step % (WIDTH - 16);
        for (int y = 0; y < picture.height; y++, row += picture.stride)
            for (int x = 0; x < picture.width; x++) row[x] = x >= bar && x < bar + 16 ? white : violet;
        ANativeWindow_unlockAndPost(window);
        if (step == 0) say("the native activity has drawn");
    }
    return NULL;
}

static void window_created(struct activity *activity, struct ANativeWindow *window) {
    (void)activity;
    stopped = 0;
    pthread_create(&thread, NULL, draw, window);
}

static void window_destroyed(struct activity *activity, struct ANativeWindow *window) {
    (void)activity;
    (void)window;
    __atomic_store_n(&stopped, 1, __ATOMIC_RELEASE);
    pthread_join(thread, NULL);
    say("the native activity's window has gone");
}

EXPORT void ANativeActivity_onCreate(struct activity *activity, void *state, size_t length) {
    (void)state;
    (void)length;
    activity->callbacks->window_created = window_created;
    activity->callbacks->window_destroyed = window_destroyed;
}
