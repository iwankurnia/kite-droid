// Android's own libEGL and libGLESv2 with our driver, buffers and windows behind them, and a receiver that
// looks at every picture. Each word on the command line is a check of its own; the program ends with 0 only
// if everything in it held. test_egl.py starts it.
#include "graphics.h"
#include "program.h"

// EGL and GL as an app calls them.
EGLDisplay eglGetDisplay(void *native);
unsigned eglInitialize(EGLDisplay, int *, int *);
const char *eglQueryString(EGLDisplay, int);
unsigned eglChooseConfig(EGLDisplay, const int *, EGLConfig *, int, int *);
unsigned eglGetConfigAttrib(EGLDisplay, EGLConfig, int, int *);
EGLContext eglCreateContext(EGLDisplay, EGLConfig, EGLContext, const int *);
unsigned eglDestroyContext(EGLDisplay, EGLContext);
EGLSurface eglCreateWindowSurface(EGLDisplay, EGLConfig, struct window *, const int *);
EGLSurface eglCreatePbufferSurface(EGLDisplay, EGLConfig, const int *);
unsigned eglDestroySurface(EGLDisplay, EGLSurface);
unsigned eglMakeCurrent(EGLDisplay, EGLSurface, EGLSurface, EGLContext);
unsigned eglQuerySurface(EGLDisplay, EGLSurface, int, int *);
unsigned eglSwapBuffers(EGLDisplay, EGLSurface);
int eglGetError(void);
void *eglGetProcAddress(const char *);
void glBindFramebuffer(unsigned, unsigned);
void glBindTexture(unsigned, unsigned);
unsigned glCheckFramebufferStatus(unsigned);
void glClear(unsigned);
void glClearColor(float, float, float, float);
void glDeleteFramebuffers(int, const unsigned *);
void glDisable(unsigned);
void glEnable(unsigned);
void glFinish(void);
void glFramebufferTexture2D(unsigned, unsigned, unsigned, unsigned, int);
void glGenFramebuffers(int, unsigned *);
void glGenTextures(int, unsigned *);
unsigned glGetError(void);
void glGetFramebufferAttachmentParameteriv(unsigned, unsigned, unsigned, int *);
void glGetIntegerv(unsigned, int *);
const char *glGetString(unsigned);
void glInvalidateFramebuffer(unsigned, int, const unsigned *);
void glReadPixels(int, int, int, int, unsigned, unsigned, void *);
void glScissor(int, int, int, int);

// liblog: what we and Android have to say goes to the test instead of a log service that is not there.
void __android_log_stderr_logger(const void *message);
void __android_log_set_logger(void (*logger)(const void *message));

// libnativewindow
struct hardware_buffer_wish {
    uint32_t width, height, layers, format;
    uint64_t usage;
    uint32_t stride, reserved_1;
    uint64_t reserved_2;
};
struct locked {
    int width, height, stride, format;
    void *bits;
    uint32_t reserved[6];
};
int AHardwareBuffer_allocate(const struct hardware_buffer_wish *, void **);
int AHardwareBuffer_lock(void *, uint64_t usage, int fence, const void *area, void **at);
int AHardwareBuffer_unlock(void *, int *fence);
void AHardwareBuffer_release(void *);
int ANativeWindow_lock(struct window *, struct locked *, void *area);
int ANativeWindow_unlockAndPost(struct window *);

enum {
    COLOUR_BIT = 0x4000,
    FRAMEBUFFER = 0x8d40,
    DRAW_BINDING = 0x8ca6,
    SCISSOR_TEST = 0x0c11,
    TEXTURE_2D = 0x0de1,
    COLOUR_ATTACHMENT = 0x8ce0,
    RGBA = 0x1908,
    BYTES = 0x1401,
};

#define CHECK(holds, ...)                                 \
    do {                                                  \
        if (!(holds)) {                                   \
            printf("line %d: %s: ", __LINE__, #holds);    \
            printf(__VA_ARGS__);                          \
            printf(" (EGL error %#x)\n", eglGetError());  \
            fflush(NULL);                                 \
            _exit(1);                                     \
        }                                                 \
    } while (0)

// Set once by start_egl, before any other thread.
static EGLDisplay display;
static EGLConfig config;
static EGLContext context;

static void start_egl(void) {
    // What hwui asks for.
    static const int wanted[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_RED_SIZE, 8, EGL_GREEN_SIZE, 8,
                                 EGL_BLUE_SIZE, 8, EGL_ALPHA_SIZE, 8, EGL_DEPTH_SIZE, 0, 0x3027 /* caveat */,
                                 EGL_NONE,
                                 EGL_STENCIL_SIZE, 8, EGL_SURFACE_TYPE, EGL_WINDOW_BIT, EGL_NONE};
    static const int version[] = {0x3098, 3, EGL_NONE};
    int count = 0;
    display = eglGetDisplay(NULL);
    CHECK(display != NULL && eglInitialize(display, NULL, NULL), "libEGL did not take our driver");
    CHECK(eglChooseConfig(display, wanted, &config, 1, &count) && count == 1, "%d configs", count);
    context = eglCreateContext(display, config, NULL, version);
    CHECK(context != NULL, "no context");
}

// --- A receiver ---

enum { MOST_PIXELS = 1920 * 1080 };

struct seen {
    pthread_mutex_t lock;
    struct kd_window *window;
    struct kd_picture *shown;  // kept until the next one comes, as a screen does
    int number;                // which window this is; a part of its colour
    int pictures, wrong;
    int width, height;  // of the last
    int plain;
    uint32_t *pixels;
};

static uint32_t colour_of(int window, int picture) {
    return 0xff000000u | (uint32_t)(picture & 0xff) << 16 | (uint32_t)(picture >> 8 & 0xff) << 8 |
           (uint32_t)(40 + window * 60);
}

static const uint32_t mark = 0xff00ff00u;

// The whole picture has the colour of its number, but for the mark at its upper left corner.
static void look(void *receiver, struct kd_picture *picture) {
    struct seen *seen = receiver;
    pthread_mutex_lock(&seen->lock);
    const struct kd_buffer *buffer = picture->buffer;
    int good = kd_picture_read(buffer, picture->fence, seen->pixels);
    uint32_t colour = colour_of(seen->number, seen->pictures);
    for (int y = 0; good && y < buffer->height; y++)
        for (int x = 0; good && x < buffer->width; x++)
            good = seen->pixels[y * buffer->width + x] == (x < 4 && y < 2 ? mark : colour);
    if (!good && seen->wrong++ == 0)
        printf("window %d, picture %d of %d x %d: %#x and %#x, not %#x and %#x\n", seen->number,
               seen->pictures, buffer->width, buffer->height, seen->pixels[0],
               seen->pixels[buffer->width * 5 + 5], mark, colour);
    seen->pictures++;
    seen->width = buffer->width;
    seen->height = buffer->height;
    seen->plain = buffer->plain;
    struct kd_picture *before = seen->shown;
    seen->shown = picture;
    pthread_mutex_unlock(&seen->lock);
    if (before) kd_picture_release(before, -1);
}

static struct seen *open_window(int number, int width, int height) {
    struct seen *seen = calloc(1, sizeof *seen);
    seen->pixels = calloc(MOST_PIXELS, 4);
    seen->number = number;
    seen->window = kd_window_open(width, height, look, seen);
    CHECK(seen->window != NULL, "no window");
    return seen;
}

static void wait_until(struct seen *seen, int pictures) {
    for (int i = 0; i < 5000; i++) {
        pthread_mutex_lock(&seen->lock);
        int now = seen->pictures;
        pthread_mutex_unlock(&seen->lock);
        if (now >= pictures) break;
        usleep(1000);
    }
    CHECK(seen->pictures == pictures && seen->wrong == 0, "window %d: %d pictures, %d wrong", seen->number,
          seen->pictures, seen->wrong);
}

static void paint(uint32_t colour) {
    glClearColor((float)(colour & 0xff) / 255, (float)(colour >> 8 & 0xff) / 255,
                 (float)(colour >> 16 & 0xff) / 255, 1);
    glClear(COLOUR_BIT);
}

static void draw(int window, int picture, int height) {
    glDisable(SCISSOR_TEST);
    paint(colour_of(window, picture));
    glEnable(SCISSOR_TEST);
    glScissor(0, height - 2, 4, 2);  // GL counts from the bottom
    paint(mark);
}

// --- The checks ---

static void windows(int pictures) {
    static const int sizes[3][2] = {{320, 200}, {200, 320}, {97, 61}};  // two windows and a dialog
    struct seen *seen[3];
    EGLSurface surfaces[3];
    start_egl();
    for (int i = 0; i < 3; i++) {
        seen[i] = open_window(i, sizes[i][0], sizes[i][1]);
        surfaces[i] = eglCreateWindowSurface(display, config, kd_window_native(seen[i]->window), NULL);
        CHECK(surfaces[i] != NULL, "no surface for window %d", i);
    }
    for (int n = 0; n < pictures; n++)
        for (int i = 0; i < 3; i++) {
            CHECK(eglMakeCurrent(display, surfaces[i], surfaces[i], context), "picture %d", n);
            draw(i, n, sizes[i][1]);
            CHECK(eglSwapBuffers(display, surfaces[i]), "picture %d", n);
        }
    for (int i = 0; i < 3; i++) wait_until(seen[i], pictures);
    CHECK(glGetError() == 0, "GL has an error to tell");
    printf("%s: %d pictures in each of 3 windows\n", glGetString(0x1f01), pictures);
}

// The lowest free number says how many files are open, near enough to see a leak.
static int files(void) {
    int fd = dup(1);
    close(fd);
    return fd;
}

static void resize(int times) {
    start_egl();
    struct seen *seen = open_window(0, 300, 300);
    EGLSurface surface = eglCreateWindowSurface(display, config, kd_window_native(seen->window), NULL);
    eglMakeCurrent(display, surface, surface, context);
    int first = 0;
    for (int n = 0; n < times; n++) {
        int width = 100 + n * 7 % 400, height = 100 + n * 13 % 300, now_wide, now_high;
        kd_window_resize(seen->window, width, height);
        eglQuerySurface(display, surface, EGL_WIDTH, &now_wide);
        eglQuerySurface(display, surface, EGL_HEIGHT, &now_high);
        CHECK(now_wide == width && now_high == height, "%d x %d, not %d x %d",
              now_wide, now_high, width, height);
        draw(0, n, height);
        CHECK(eglSwapBuffers(display, surface), "picture %d", n);
        wait_until(seen, n + 1);
        CHECK(seen->width == width && seen->height == height, "%d x %d came", seen->width, seen->height);
        if (n == 20) first = files();
    }
    CHECK(files() <= first + 6, "%d files are open, and %d were after 20 sizes", files(), first);
    printf("%d sizes\n", times);
}

// Two surfaces off the screen keep their drawing while the other is drawn into (T14).
static void off_screen(void) {
    static const int size[] = {EGL_WIDTH, 16, EGL_HEIGHT, 16, EGL_NONE};
    start_egl();
    EGLSurface surfaces[2];
    for (int i = 0; i < 2; i++) {
        surfaces[i] = eglCreatePbufferSurface(display, config, size);
        CHECK(eglMakeCurrent(display, surfaces[i], surfaces[i], context), "surface %d", i);
        draw(i, 7, 16);
    }
    for (int i = 0; i < 2; i++) {
        uint32_t lowest, uppermost;
        eglMakeCurrent(display, surfaces[i], surfaces[i], context);
        glReadPixels(8, 0, 1, 1, RGBA, BYTES, &lowest);
        glReadPixels(0, 15, 1, 1, RGBA, BYTES, &uppermost);
        CHECK(lowest == colour_of(i, 7) && uppermost == mark, "surface %d: %#x and %#x",
              i, lowest, uppermost);
    }
    printf("kept\n");
}

// An app cannot tell that framebuffer 0 is an object.
static void framebuffer_0(void) {
    static const unsigned names[] = {0x1800, 0x1801, 0x1802};
    start_egl();
    struct seen *seen = open_window(0, 64, 64);
    EGLSurface surface = eglCreateWindowSurface(display, config, kd_window_native(seen->window), NULL);
    eglMakeCurrent(display, surface, surface, context);
    int bound = -1, type = 0, viewport[4];
    glGetIntegerv(DRAW_BINDING, &bound);
    CHECK(bound == 0, "%d is bound", bound);
    glGetIntegerv(0x0ba2, viewport);
    CHECK(viewport[2] == 64 && viewport[3] == 64, "the viewport is %d x %d", viewport[2], viewport[3]);
    glGetFramebufferAttachmentParameteriv(FRAMEBUFFER, 0x405, 0x8cd0, &type);
    CHECK(type == 0x8218, "its colours are %#x", type);
    unsigned object, texture;
    glGenFramebuffers(1, &object);
    glGenTextures(1, &texture);
    glBindFramebuffer(FRAMEBUFFER, object);
    glGetIntegerv(DRAW_BINDING, &bound);
    CHECK(bound == (int)object, "%d is bound, not %u", bound, object);
    glDeleteFramebuffers(1, &object);  // and so 0 is bound again
    glGetIntegerv(DRAW_BINDING, &bound);
    CHECK(bound == 0, "%d is bound", bound);
    glInvalidateFramebuffer(FRAMEBUFFER, 3, names);
    draw(0, 0, 64);
    CHECK(glGetError() == 0, "GL has an error to tell");
    eglSwapBuffers(display, surface);
    wait_until(seen, 1);
    printf("0\n");
}

// A buffer both sides use: the chip draws, the processor reads.
static void shared_buffer(void) {
    enum { READ_OFTEN = 3 };
    static const int size[] = {EGL_WIDTH, 1, EGL_HEIGHT, 1, EGL_NONE};
    start_egl();
    EGLSurface surface = eglCreatePbufferSurface(display, config, size);
    eglMakeCurrent(display, surface, surface, context);
    void *(*client_buffer)(const void *) =
        (void *(*)(const void *))eglGetProcAddress("eglGetNativeClientBufferANDROID");
    EGLImage (*create)(EGLDisplay, EGLContext, unsigned, void *, const int *) =
        (EGLImage(*)(EGLDisplay, EGLContext, unsigned, void *, const int *))
            eglGetProcAddress("eglCreateImageKHR");
    void (*to_texture)(unsigned, EGLImage) =
        (void (*)(unsigned, EGLImage))eglGetProcAddress("glEGLImageTargetTexture2DOES");
    CHECK(client_buffer && create && to_texture, "a function is missing");
    struct hardware_buffer_wish wish = {.width = 50, .height = 30, .layers = 1, .format = RGBA_8888,
                                        .usage = USED_AS_TEXTURE | USED_AS_TARGET | READ_OFTEN};
    void *buffer = NULL;
    CHECK(AHardwareBuffer_allocate(&wish, &buffer) == 0, "no buffer");
    EGLImage image = create(display, NULL, EGL_NATIVE_BUFFER_ANDROID, client_buffer(buffer), NULL);
    CHECK(image != NULL, "no image");
    unsigned texture, object;
    glGenTextures(1, &texture);
    glBindTexture(TEXTURE_2D, texture);
    to_texture(TEXTURE_2D, image);
    glGenFramebuffers(1, &object);
    glBindFramebuffer(FRAMEBUFFER, object);
    glFramebufferTexture2D(FRAMEBUFFER, COLOUR_ATTACHMENT, TEXTURE_2D, texture, 0);
    CHECK(glCheckFramebufferStatus(FRAMEBUFFER) == 0x8cd5, "cannot be drawn into");
    glDisable(SCISSOR_TEST);
    paint(colour_of(1, 5));
    glFinish();
    uint32_t *pixels = NULL;
    int problem = AHardwareBuffer_lock(buffer, READ_OFTEN, -1, NULL, (void **)&pixels);
    CHECK(problem == 0 && pixels, "%d", problem);
    CHECK(pixels[0] == colour_of(1, 5), "%#x", pixels[0]);
    AHardwareBuffer_unlock(buffer, NULL);
    AHardwareBuffer_release(buffer);
    printf("shared\n");
}

// What a canvas does: the processor draws, and gets memory that is made for it.
static void by_processor(int pictures) {
    struct seen *seen = open_window(2, 90, 40);
    struct window *window = kd_window_native(seen->window);
    window->perform(window, WINDOW_SET_USAGE, (uint64_t)0x33);
    for (int n = 0; n < pictures; n++) {
        struct locked locked;
        CHECK(ANativeWindow_lock(window, &locked, NULL) == 0, "picture %d", n);
        uint32_t *row = locked.bits;
        for (int y = 0; y < locked.height; y++, row += locked.stride)
            for (int x = 0; x < locked.width; x++) row[x] = x < 4 && y < 2 ? mark : colour_of(2, n);
        CHECK(ANativeWindow_unlockAndPost(window) == 0, "picture %d", n);
    }
    wait_until(seen, pictures);
    CHECK(seen->plain, "the chip's memory was used");
    printf("%d by the processor\n", pictures);
}

static struct kd_picture *kept[2];

static void keep(void *receiver, struct kd_picture *picture) {
    int *count = receiver;
    kept[(*count)++] = picture;
}

static volatile int swaps, swaps_before;

static void *close_soon(void *window) {
    usleep(300000);
    swaps_before = swaps;
    kd_window_close(window);
    return NULL;
}

static void give_back(void *receiver, struct kd_picture *picture) {
    (void)receiver;
    if (picture->fence >= 0) close(picture->fence);
    kd_picture_release(picture, -1);
}

// T103: whoever has an image has its buffer, too. Android gives its own away and trusts in that: it tells
// buffers apart by where they are, so nothing new may come to lie there.
static void image_keeps_buffer(void) {
    enum { READ_OFTEN = 3 };
    void *(*client_buffer)(const void *) =
        (void *(*)(const void *))eglGetProcAddress("eglGetNativeClientBufferANDROID");
    EGLImage (*create_image)(EGLDisplay, EGLContext, unsigned, void *, const int *) =
        (EGLImage (*)(EGLDisplay, EGLContext, unsigned, void *, const int *))
            eglGetProcAddress("eglCreateImageKHR");
    unsigned (*destroy_image)(EGLDisplay, EGLImage) =
        (unsigned (*)(EGLDisplay, EGLImage))eglGetProcAddress("eglDestroyImageKHR");
    struct hardware_buffer_wish wish = {.width = 64, .height = 64, .layers = 1, .format = RGBA_8888,
                                        .usage = USED_AS_TEXTURE | USED_AS_TARGET | READ_OFTEN};
    void *first, *next[20];
    start_egl();
    CHECK(AHardwareBuffer_allocate(&wish, &first) == 0, "no buffer");
    EGLImage image = create_image(display, NULL, EGL_NATIVE_BUFFER_ANDROID, client_buffer(first), NULL);
    CHECK(image != NULL, "no image");
    AHardwareBuffer_release(first);
    for (int i = 0; i < 20; i++) {
        CHECK(AHardwareBuffer_allocate(&wish, &next[i]) == 0, "no buffer");
        CHECK(next[i] != first, "buffer %d has the place of one that is still in use", i);
    }
    CHECK(destroy_image(display, image), "the image stays");
    CHECK(!destroy_image(display, image), "an image went twice");
    for (int i = 0; i < 20; i++) AHardwareBuffer_release(next[i]);
    printf("kept\n");
}

// A window goes while its pictures are on their way, as when an app changes screens. The reader holds its
// lock until its thread has ended, and that thread may want the same lock.
static void close_while_showing(int times) {
    for (int n = 0; n < times; n++) {
        struct kd_window *opened = kd_window_open(64, 64, give_back, NULL);
        struct window *window = kd_window_native(opened);
        window->perform(window, WINDOW_SET_USAGE, (uint64_t)0x33);
        for (int picture = 0; picture < 3; picture++) {
            struct locked locked;
            CHECK(ANativeWindow_lock(window, &locked, NULL) == 0, "window %d", n);
            CHECK(ANativeWindow_unlockAndPost(window) == 0, "window %d", n);
        }
        usleep((unsigned)(n % 50));
        kd_window_close(opened);
    }
    printf("%d closed\n", times);
}

// Whoever waits for a buffer must not wait for ever when the window goes.
static void close_while_waiting(void) {
    int count = 0;
    long thread;
    start_egl();
    struct kd_window *window = kd_window_open(64, 64, keep, &count);
    EGLSurface surface = eglCreateWindowSurface(display, config, kd_window_native(window), NULL);
    eglMakeCurrent(display, surface, surface, context);
    pthread_create(&thread, NULL, close_soon, window);
    while (eglSwapBuffers(display, surface) && swaps < 100) swaps++;
    // One for each picture that `keep` holds (SHOWN_AT_MOST in native_window.c), and one that waits.
    // While it closes, the reader gives all of them back, and a few more swaps may find a buffer.
    CHECK(swaps_before < 6 && swaps < 12, "%d swaps, then %d", swaps_before, swaps);
    pthread_join(thread, NULL);
    paint(mark);  // still harmless
    CHECK(!eglSwapBuffers(display, surface), "a window that is gone took a picture");
    eglMakeCurrent(display, NULL, NULL, NULL);
    eglDestroySurface(display, surface);
    eglDestroyContext(display, context);
    printf("ended after %d\n", swaps);
}

static void extensions(void) {
    start_egl();
    int format = 0;
    eglGetConfigAttrib(display, config, EGL_NATIVE_VISUAL_ID, &format);
    printf("%d\n%s\n", format, eglQueryString(display, EGL_EXTENSIONS));
}

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    __android_log_set_logger(__android_log_stderr_logger);
    const char *what = argc > 1 ? argv[1] : "";
    int count = argc > 2 ? atoi(argv[2]) : 0;
    if (strcmp(what, "windows") == 0) windows(count);
    else if (strcmp(what, "resize") == 0) resize(count);
    else if (strcmp(what, "off-screen") == 0) off_screen();
    else if (strcmp(what, "framebuffer-0") == 0) framebuffer_0();
    else if (strcmp(what, "shared-buffer") == 0) shared_buffer();
    else if (strcmp(what, "image") == 0) image_keeps_buffer();
    else if (strcmp(what, "by-processor") == 0) by_processor(count);
    else if (strcmp(what, "close") == 0) close_while_waiting();
    else if (strcmp(what, "close-early") == 0) close_while_showing(count);
    else if (strcmp(what, "extensions") == 0) extensions();
    else return 2;
    fflush(NULL);
    // Without a way back through Android's own ends, which stop threads that are not ours.
    _exit(0);
}
