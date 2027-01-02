// The app's side of the cameras: the desktop's libkd_media.so through the bridge, and the native methods of
// org.kitedroid.camera.Pictures (docs/camera.md). Android's side: Bionic only, no glibc.
//
// The camera's own thread draws; kd's `ask` alone may be called from others. A target belongs to one thread
// at a time, which Java sees to.
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "graphics.h"
#include "jni.h"

// The functions of the desktop's library, found once. The bridge makes each callable from any Android thread.
static struct {
    void *(*connect)(int);
    void (*close)(void *);
    int (*ask)(void *, int, int, int, int, int, int);
    int (*next)(void *, int64_t *);
    int (*draw)(void *, const int *, const int64_t *);
    int (*copy)(void *, const int *, void *, int, int, int);
    int64_t (*drawn)(void *, int);
    void (*free)(void *);
} desktop;

static struct {
    struct window *(*from_surface)(kd_jni, jobject);
    int (*set_geometry)(struct window *, int, int, int);
    void (*release)(struct window *);
} android;

enum { KIND_RGB = 1, KIND_YUV, KIND_BYTES };
enum { WINDOW_FORMAT = 2, WINDOW_CONSUMER_USAGE = 10 };

// A surface that pictures go to.
struct target {
    struct window *window;
    int kind, width, height, format;
};

// Called once, before any other, by the class's static block.
KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeFind(kd_jni env, jclass self) {
    (void)env;
    (void)self;
    static const struct {
        const char *name;
        void *into;
    } wanted[] = {
        {"kd_camera_connect", &desktop.connect}, {"kd_camera_close", &desktop.close},
        {"kd_camera_ask", &desktop.ask},         {"kd_camera_next", &desktop.next},
        {"kd_camera_draw", &desktop.draw},       {"kd_camera_copy", &desktop.copy},
        {"kd_camera_drawn", &desktop.drawn},     {"kd_camera_free", &desktop.free},
    };
    for (size_t i = 0; i < sizeof wanted / sizeof *wanted; i++) {
        void *function = kd_bridge_find("libkd_media.so", wanted[i].name);
        if (function == NULL) {
            kd_warn("no cameras: %s", kd_bridge_problem());
            return -1;
        }
        memcpy(wanted[i].into, &function, sizeof function);
    }
    void *library = dlopen("libandroid.so", RTLD_NOW);
    if (library == NULL) return -1;
    android.from_surface = dlsym(library, "ANativeWindow_fromSurface");
    android.set_geometry = dlsym(library, "ANativeWindow_setBuffersGeometry");
    android.release = dlsym(library, "ANativeWindow_release");
    return android.from_surface && android.set_geometry && android.release ? 0 : -1;
}

static void *direct(kd_jni env, jobject buffer, int64_t count) {
    if (buffer == NULL) return NULL;
    // In the buffer's own elements: a LongBuffer's are of eight bytes.
    jlong room = KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jlong, jobject)(env, buffer);
    return room < count ? NULL : KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, buffer);
}

KD_EXPORT jlong Java_org_kitedroid_camera_Pictures_nativeConnect(kd_jni env, jclass self, jint file) {
    (void)env;
    (void)self;
    return (jlong)(intptr_t)desktop.connect(file);
}

KD_EXPORT void Java_org_kitedroid_camera_Pictures_nativeClose(kd_jni env, jclass self, jlong connection) {
    (void)env;
    (void)self;
    desktop.close((void *)(intptr_t)connection);
}

KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeAsk(kd_jni env, jclass self, jlong connection,
                                                            jint what, jint stream, jint camera, jint width,
                                                            jint height, jint rate) {
    (void)env;
    (void)self;
    return desktop.ask((void *)(intptr_t)connection, what, stream, camera, width, height, rate);
}

KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeNext(kd_jni env, jclass self, jlong connection,
                                                             jobject into) {
    (void)self;
    int64_t *words = direct(env, into, 106);
    return words ? desktop.next((void *)(intptr_t)connection, words) : -1;
}

KD_EXPORT void Java_org_kitedroid_camera_Pictures_nativeFree(kd_jni env, jclass self, jlong picture) {
    (void)env;
    (void)self;
    desktop.free((void *)(intptr_t)picture);
}

KD_EXPORT jlong Java_org_kitedroid_camera_Pictures_nativeDrawn(kd_jni env, jclass self, jlong connection,
                                                               jint chip) {
    (void)env;
    (void)self;
    return desktop.drawn((void *)(intptr_t)connection, chip);
}

KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeCopy(kd_jni env, jclass self, jlong picture,
                                                             jobject how, jobject into, jint width,
                                                             jint height, jint kind) {
    (void)self;
    int64_t line = kind ? (int64_t)width * 4 : (width + 1) & ~1;
    int64_t high = kind ? height : (int64_t)((height + 1) & ~1) * 3 / 2;
    const int *part = direct(env, how, 6);
    void *at = direct(env, into, line * high);
    if (!part || !at || width < 1 || height < 1) return -2;
    return desktop.copy((void *)(intptr_t)picture, part, at, width, height, kind);
}

// The surface, connected for pictures of this size; 0 where it is in use or gone.
KD_EXPORT jlong Java_org_kitedroid_camera_Pictures_nativeTarget(kd_jni env, jclass self, jobject surface,
                                                                jint kind, jint width, jint height) {
    (void)self;
    struct window *window = surface ? android.from_surface(env, surface) : NULL;
    if (window == NULL) return 0;
    struct target *t = window->perform(window, WINDOW_API_CONNECT, 4) == 0 ? calloc(1, sizeof *t) : NULL;
    if (t == NULL) {
        android.release(window);
        return 0;
    }
    // A reader of pictures for the chip alone takes only what it has asked for; our chip's are RGB all the
    // same.
    int asked = 0;
    window->query(window, WINDOW_FORMAT, &asked);
    *t = (struct target){window, kind, width, height,
                         kind == KIND_YUV                    ? YUV_420_888
                         : asked == IMPLEMENTATION_DEFINED ? IMPLEMENTATION_DEFINED
                                                             : RGBA_8888};
    // YUV and bytes are for the processor alone; what the chip draws into it must be able to reach.
    uint64_t usage = kind == KIND_RGB ? USED_BY_PROCESSOR | USED_AS_TEXTURE | USED_AS_TARGET
        : USED_BY_PROCESSOR;
    window->perform(window, WINDOW_SET_USAGE, usage);
    // T85: with a limit the queue waits instead of throwing away what the app has not seen. A short one: an
    // app that holds on to its pictures loses the next, and the camera goes on for the others.
    window->perform(window, WINDOW_SET_DEQUEUE_TIMEOUT, kind == KIND_BYTES ? 1000000000L : 40000000L);
    return (jlong)(intptr_t)t;
}

KD_EXPORT void Java_org_kitedroid_camera_Pictures_nativeLeave(kd_jni env, jclass self, jlong handle) {
    struct target *t = (struct target *)(intptr_t)handle;
    (void)env;
    (void)self;
    t->window->perform(t->window, WINDOW_API_DISCONNECT, 4);
    android.release(t->window);
    free(t);
}

// What the surface's other end does with pictures (AHardwareBuffer's usage bits).
KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeUsage(kd_jni env, jclass self, jlong handle) {
    struct target *t = (struct target *)(intptr_t)handle;
    int usage = 0;
    (void)env;
    (void)self;
    return t->window->query(t->window, WINDOW_CONSUMER_USAGE, &usage) == 0 ? usage : 0;
}

static struct window_buffer *begin(struct target *t, int width, int height, int format) {
    struct window_buffer *buffer = NULL;
    int fence = -1;
    android.set_geometry(t->window, width, height, format);
    if (t->window->dequeue(t->window, &buffer, &fence) != 0 || buffer == NULL) return NULL;
    // The chip is told what it may overwrite by itself; the processor is not.
    kd_fence_wait(fence);
    return buffer;
}

static int finish(struct target *t, struct window_buffer *buffer, int64_t ns, int problem) {
    if (problem) {
        t->window->cancel(t->window, buffer, -1);
        return problem;
    }
    t->window->perform(t->window, WINDOW_SET_TIME, ns);
    return t->window->queue(t->window, buffer, -1) == 0 ? 0 : -4;
}

// Draws the picture into the target. 0 if done; -3: no room, the app still holds all it was given.
KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeShow(kd_jni env, jclass self, jlong handle,
                                                             jlong picture, jobject how, jlong ns) {
    struct target *t = (struct target *)(intptr_t)handle;
    (void)self;
    const int *part = direct(env, how, 6);
    if (!part) return -2;
    struct window_buffer *buffer = begin(t, t->width, t->height, t->format);
    if (!buffer) return -3;
    struct kd_buffer *ours = kd_buffer_of(buffer->handle);
    int problem = -5;
    if (ours) {
        int64_t b[12];
        kd_buffer_describe(ours, b);
        problem = desktop.draw((void *)(intptr_t)picture, part, b);
    }
    return finish(t, buffer, ns, problem);
}

// A photo's bytes into a reader's buffer of `room` bytes, the count at its end as Android's camera leaves it
// (CameraBlob: a kind, then the size).
KD_EXPORT jint Java_org_kitedroid_camera_Pictures_nativeBytes(kd_jni env, jclass self, jlong handle,
                                                              jbyteArray bytes, jint count, jint room,
                                                              jlong ns) {
    struct target *t = (struct target *)(intptr_t)handle;
    (void)self;
    if (count < 1 || room < count + 8) return -2;
    struct window_buffer *buffer = begin(t, room, 1, BLOB);
    if (!buffer) return -3;
    struct kd_buffer *ours = kd_buffer_of(buffer->handle);
    uint8_t *at = ours && ours->width >= room ? kd_buffer_map(ours) : NULL;
    if (at) {
        KD_JNI(env, JNI_GET_BYTE_ARRAY_REGION, void, jbyteArray, jsize, jsize, void *)
        (env, bytes, 0, count, at);
        int32_t end[2] = {0x00ff, count};
        memcpy(at + ours->width - sizeof end, end, sizeof end);
    }
    return finish(t, buffer, ns, at ? 0 : -5);
}
