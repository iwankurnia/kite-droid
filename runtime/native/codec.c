// The app's side of the decoders: the desktop's libkd_media.so through the bridge, and the native methods of
// org.kitedroid.media.Codec (docs/media.md). Android's side: Bionic only, no glibc.
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "graphics.h"
#include "jni.h"

// The functions of the desktop's library, found once. The bridge makes each callable from any Android thread.
struct desktop {
    int (*chip)(const char *);
    int (*profiles)(const char *, int *, int);
    int (*limits)(const char *, int64_t *);
    int (*codecs)(char *, int);
    void *(*open)(const char *, const int64_t *, char *, int);
    void (*close)(void *);
    int (*start)(void *);
    int (*flush)(void *);
    int (*send)(void *, const void *, int, int64_t, int);
    void *(*get)(void *, int64_t *);
    void (*free_frame)(void *, void *);
    int (*sound)(void *, void *, void *, int);
    int (*copy)(void *, void *, void *, int, int, int);
    int (*show)(void *, void *, const int64_t *);
    int64_t (*shown)(void *, int);
};

static struct desktop desktop;
static int looked;
static char problem[256];

static int find(void) {
    if (looked) return looked > 0;
    looked = -1;
    desktop.chip = kd_bridge_find("libkd_media.so", "kd_media_chip");
    desktop.profiles = kd_bridge_find("libkd_media.so", "kd_media_profiles");
    desktop.limits = kd_bridge_find("libkd_media.so", "kd_media_limits");
    desktop.codecs = kd_bridge_find("libkd_media.so", "kd_media_codecs");
    desktop.open = kd_bridge_find("libkd_media.so", "kd_media_open");
    desktop.close = kd_bridge_find("libkd_media.so", "kd_media_close");
    desktop.start = kd_bridge_find("libkd_media.so", "kd_media_start");
    desktop.flush = kd_bridge_find("libkd_media.so", "kd_media_flush");
    desktop.send = kd_bridge_find("libkd_media.so", "kd_media_send");
    desktop.get = kd_bridge_find("libkd_media.so", "kd_media_get");
    desktop.free_frame = kd_bridge_find("libkd_media.so", "kd_media_free_frame");
    desktop.sound = kd_bridge_find("libkd_media.so", "kd_media_sound");
    desktop.copy = kd_bridge_find("libkd_media.so", "kd_media_copy");
    desktop.show = kd_bridge_find("libkd_media.so", "kd_media_show");
    desktop.shown = kd_bridge_find("libkd_media.so", "kd_media_shown");
    if (!desktop.chip || !desktop.profiles || !desktop.limits || !desktop.codecs || !desktop.open ||
        !desktop.close || !desktop.start || !desktop.flush || !desktop.send || !desktop.get ||
        !desktop.free_frame || !desktop.sound || !desktop.copy || !desktop.show || !desktop.shown) {
        snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
        return 0;
    }
    looked = 1;
    return 1;
}

KD_EXPORT const char *kd_codec_problem(void) { return problem; }

// The window behind an app's Surface: Android's own libandroid.so makes one from the Surface's number.
static struct {
    int state;  // 0: not tried, 1: ready, -1: missing
    struct window *(*from_surface)(kd_jni env, void *surface);
    int (*set_geometry)(struct window *, int, int, int);
    void (*release)(struct window *);
} android;

static int android_find(void) {
    if (android.state) return android.state > 0;
    android.state = -1;
    void *library = dlopen("libandroid.so", RTLD_NOW);
    if (!library) return 0;
    android.from_surface = dlsym(library, "ANativeWindow_fromSurface");
    android.set_geometry = dlsym(library, "ANativeWindow_setBuffersGeometry");
    android.release = dlsym(library, "ANativeWindow_release");
    if (!android.from_surface || !android.set_geometry || !android.release) return 0;
    android.state = 1;
    return 1;
}

// The buffer's memory as the desktop's side describes it: id, file, size, size, pitch, kind, modifier.
static void describe(const struct kd_buffer *buffer, int64_t *b) {
    b[0] = buffer->id[0];
    b[1] = buffer->id[1];
    b[2] = buffer->fd;
    b[3] = buffer->width;
    b[4] = buffer->height;
    b[5] = (int64_t)buffer->stride * 4;
    b[6] = buffer->fourcc;
    b[7] = buffer->size[0];
    b[8] = buffer->size[1];
    b[9] = buffer->modifier[0];
    b[10] = buffer->modifier[1];
    b[11] = buffer->plain;
}

#define MAGIC 0x6b646266  // "kdbf", buffers.c's mark of a buffer of ours

// The native methods of org.kitedroid.media.Codec. A decoder is a long: its pointer.

KD_EXPORT jlong Java_org_kitedroid_media_Codec_nativeOpen(kd_jni env, jclass self, jstring mime,
                                                          jobject extra, jint extra_size, jint width,
                                                          jint height, jint chip, jint pcm) {
    const char *text;
    char why[256];
    int64_t opts[6];
    void *dec;
    (void)self;
    if (!find()) return 0;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    if (!text) return 0;
    opts[0] = extra ? (int64_t)(intptr_t)
                              KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, extra)
                    : 0;
    opts[1] = extra_size;
    opts[2] = width;
    opts[3] = height;
    opts[4] = chip;
    opts[5] = pcm;
    why[0] = 0;
    dec = desktop.open(text, opts, why, sizeof why);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    if (!dec) snprintf(problem, sizeof problem, "%s", why[0] ? why : "no decoder");
    return (jlong)(intptr_t)dec;
}

KD_EXPORT void Java_org_kitedroid_media_Codec_nativeClose(kd_jni env, jclass self, jlong dec) {
    (void)env;
    (void)self;
    if (dec) desktop.close((void *)(intptr_t)dec);
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeStart(kd_jni env, jclass self, jlong dec) {
    (void)env;
    (void)self;
    return dec ? desktop.start((void *)(intptr_t)dec) : -1;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeFlush(kd_jni env, jclass self, jlong dec) {
    (void)env;
    (void)self;
    return dec ? desktop.flush((void *)(intptr_t)dec) : -1;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeSend(kd_jni env, jclass self, jlong dec, jobject data,
                                                          jint size, jlong pts, jint end) {
    void *at;
    (void)self;
    if (!dec) return -5;
    if (end && size <= 0) return desktop.send((void *)(intptr_t)dec, NULL, 0, pts, 1);
    at = data ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, data) : NULL;
    if (!at) return -5;
    return desktop.send((void *)(intptr_t)dec, at, size, pts, end);
}

KD_EXPORT jlong Java_org_kitedroid_media_Codec_nativeGet(kd_jni env, jclass self, jlong dec, jobject info) {
    int64_t *into;
    (void)self;
    if (!dec) return 0;
    into = info ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, info) : NULL;
    if (!into) return 0;
    return (jlong)(intptr_t)desktop.get((void *)(intptr_t)dec, into);
}

KD_EXPORT void Java_org_kitedroid_media_Codec_nativeFree(kd_jni env, jclass self, jlong dec, jlong frame) {
    (void)env;
    (void)self;
    if (dec && frame) desktop.free_frame((void *)(intptr_t)dec, (void *)(intptr_t)frame);
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeSound(kd_jni env, jclass self, jlong dec, jlong frame,
                                                           jobject out) {
    void *at;
    (void)self;
    if (!dec || !frame) return 0;
    at = out ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out) : NULL;
    if (!at) return 0;
    return desktop.sound((void *)(intptr_t)dec, (void *)(intptr_t)frame, at,
                         (int)KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jint, jobject)(env, out));
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeCopy(kd_jni env, jclass self, jlong dec, jlong frame,
                                                          jobject out, jint width, jint height, jint kind) {
    void *at;
    (void)self;
    if (!dec || !frame) return -1;
    at = out ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out) : NULL;
    if (!at) return -1;
    return desktop.copy((void *)(intptr_t)dec, (void *)(intptr_t)frame, at, width, height, kind);
}

// The picture into the app's Surface: a buffer of the window's queue, the desktop's side writes it (on the
// chip where the frame is on the chip), and it is handed back to the window.
KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeShow(kd_jni env, jclass self, jlong dec, jlong frame,
                                                          jobject surface, jint width, jint height) {
    struct window *window;
    struct window_buffer *buffer = NULL;
    int fence = -1;
    int r = -1;
    (void)self;
    if (!dec || !frame || !surface || !find() || !android_find()) return -1;
    window = android.from_surface(env, surface);
    if (!window) return -2;
    android.set_geometry(window, width, height, 1);
    if (window->dequeue(window, &buffer, &fence) == 0 && buffer != NULL) {
        struct kd_buffer *ours = (struct kd_buffer *)buffer->handle;
        if (ours != NULL && ours->magic == MAGIC) {
            int64_t b[12];
            describe(ours, b);
            r = desktop.show((void *)(intptr_t)dec, (void *)(intptr_t)frame, b);
        }
        if (window->queue(window, buffer, fence) != 0) r = -3;
    }
    android.release(window);
    return r;
}

KD_EXPORT jlong Java_org_kitedroid_media_Codec_nativeShown(kd_jni env, jclass self, jlong dec, jint chip) {
    (void)env;
    (void)self;
    return dec ? desktop.shown((void *)(intptr_t)dec, chip) : 0;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeChip(kd_jni env, jclass self, jstring mime) {
    const char *text;
    int r;
    (void)self;
    if (!find()) return 0;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    if (!text) return 0;
    r = desktop.chip(text);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    return r;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeProfiles(kd_jni env, jclass self, jstring mime,
                                                              jobject out) {
    const char *text;
    int *into;
    int r;
    (void)self;
    if (!find()) return 0;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    into = out ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out) : NULL;
    if (!text || !into) {
        if (text) KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
        return 0;
    }
    r = desktop.profiles(text, into,
                         (int)KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jint, jobject)(env, out) / 4);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    return r;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeLimits(kd_jni env, jclass self, jstring mime,
                                                            jobject out) {
    const char *text;
    int64_t *into;
    int r;
    (void)self;
    if (!find()) return 0;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    into = out ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out) : NULL;
    if (!text || !into) {
        if (text) KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
        return 0;
    }
    r = desktop.limits(text, into);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    return r;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeCodecs(kd_jni env, jclass self, jobject out) {
    char *into;
    int room;
    (void)self;
    if (!find()) return 0;
    into = out ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out) : NULL;
    if (!into) return 0;
    room = (int)KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jint, jobject)(env, out);
    return desktop.codecs(into, room);
}
