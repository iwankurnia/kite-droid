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

// One decoder as Android's side sees it: the desktop's decoder, and the memory of its buffers. Android frees
// the ByteBuffer it is handed when a buffer is queued or released (NioUtils.freeDirectBuffer closes the
// buffer's memory), so the memory is ours, made here, and the ByteBuffer is only a view of it.
struct codec {
    void *dec;
    void *in[8];
    size_t in_cap[8];
    void *out[24];
    size_t out_cap[24];
    struct window *window;  // the one it is connected to
};

static void *room(void **at, size_t *cap, size_t size) {
    if (size <= *cap) return *at;
    void *grown = realloc(*at, size);
    if (!grown) return NULL;
    *at = grown;
    *cap = size;
    return grown;
}

static jobject view(kd_jni env, void *at, size_t size) {
    if (!at) return NULL;
    return KD_JNI(env, JNI_NEW_DIRECT_BUFFER, jobject, void *, jlong)(env, at, (jlong)size);
}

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

KD_EXPORT jstring Java_org_kitedroid_media_Codec_nativeProblem(kd_jni env, jclass self) {
    (void)self;
    if (!find() && problem[0] == 0) snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
    return KD_JNI(env, JNI_NEW_STRING_UTF, jstring, const char *)(env, problem);
}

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
    if (!dec) {
        snprintf(problem, sizeof problem, "%s", why[0] ? why : "no decoder");
        return 0;
    }
    struct codec *c = calloc(1, sizeof *c);
    if (!c) {
        desktop.close(dec);
        return 0;
    }
    c->dec = dec;
    return (jlong)(intptr_t)c;
}

// A window takes pictures only from whoever is connected to it, and nobody else can connect until we go.
static void leave(struct codec *c) {
    if (!c->window) return;
    c->window->perform(c->window, WINDOW_API_DISCONNECT, API_MEDIA);
    android.release(c->window);
    c->window = NULL;
}

KD_EXPORT void Java_org_kitedroid_media_Codec_nativeLeave(kd_jni env, jclass self, jlong handle) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (c) leave(c);
}

KD_EXPORT void Java_org_kitedroid_media_Codec_nativeClose(kd_jni env, jclass self, jlong handle) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (!c) return;
    leave(c);
    desktop.close(c->dec);
    for (int i = 0; i < 8; i++) free(c->in[i]);
    for (int i = 0; i < 24; i++) free(c->out[i]);
    free(c);
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeStart(kd_jni env, jclass self, jlong handle) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)env;
    (void)self;
    return c ? desktop.start(c->dec) : -1;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeFlush(kd_jni env, jclass self, jlong handle) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)env;
    (void)self;
    return c ? desktop.flush(c->dec) : -1;
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeSend(kd_jni env, jclass self, jlong handle, jobject data,
                                                          jint size, jlong pts, jint end) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    void *at;
    (void)self;
    if (!c) return -5;
    if (end && size <= 0) return desktop.send(c->dec, NULL, 0, pts, 1);
    at = data ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, data) : NULL;
    if (!at) return -5;
    return desktop.send(c->dec, at, size, pts, end);
}

KD_EXPORT jlong Java_org_kitedroid_media_Codec_nativeGet(kd_jni env, jclass self, jlong handle,
                                                          jobject info) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    int64_t *into;
    (void)self;
    if (!c) return 0;
    into = info ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, info) : NULL;
    if (!into) return 0;
    return (jlong)(intptr_t)desktop.get(c->dec, into);
}

KD_EXPORT void Java_org_kitedroid_media_Codec_nativeFree(kd_jni env, jclass self, jlong handle, jlong frame) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)env;
    (void)self;
    // Also where the decoder has gone already: a picture that waited for its time.
    if (frame && find()) desktop.free_frame(c ? c->dec : NULL, (void *)(intptr_t)frame);
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeSound(kd_jni env, jclass self, jlong handle, jlong frame,
                                                           jint index, jint size) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    void *at;
    (void)env;
    (void)self;
    if (!c || !frame || index < 0 || index >= 24 || size <= 0) return 0;
    at = room(&c->out[index], &c->out_cap[index], (size_t)size);
    if (!at) return 0;
    return desktop.sound(c->dec, (void *)(intptr_t)frame, at, size);
}

KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeCopy(kd_jni env, jclass self, jlong handle, jlong frame,
                                                          jint index, jint width, jint height, jint kind) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    void *at;
    size_t size;
    (void)env;
    (void)self;
    if (!c || !frame || index < 0 || index >= 24) return -1;
    size = kind == 1 ? (size_t)width * (size_t)height * 4
                     : (((size_t)width + 1) & ~(size_t)1) * (((size_t)height + 1) & ~(size_t)1) * 3 / 2;
    at = room(&c->out[index], &c->out_cap[index], size ? size : 1);
    if (!at) return -1;
    return desktop.copy(c->dec, (void *)(intptr_t)frame, at, width, height, kind);
}

// A view of the codec's own memory for one input or output buffer. Android may free the view; the memory
// stays until the codec is closed.
KD_EXPORT jobject Java_org_kitedroid_media_Codec_nativeInput(kd_jni env, jclass self, jlong handle,
                                                              jint index, jint size) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)self;
    if (!c || index < 0 || index >= 8 || size <= 0) return NULL;
    return view(env, room(&c->in[index], &c->in_cap[index], (size_t)size), (size_t)size);
}

KD_EXPORT jobject Java_org_kitedroid_media_Codec_nativeOutput(kd_jni env, jclass self, jlong handle,
                                                               jint index, jint size) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)self;
    if (!c || index < 0 || index >= 24 || size <= 0) return NULL;
    return view(env, room(&c->out[index], &c->out_cap[index], (size_t)size), (size_t)size);
}

// The bytes the app wrote into an input buffer, copied out of the codec's memory before Android frees the
// view (Android frees it before calling native_queueInputBuffer).
KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeTake(kd_jni env, jclass self, jlong handle, jint index,
                                                          jint offset, jobject out, jint size) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    char *at;
    (void)self;
    if (!c || index < 0 || index >= 8 || size <= 0) return 0;
    if ((size_t)offset + (size_t)size > c->in_cap[index]) return 0;
    at = out ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out) : NULL;
    if (!at) return 0;
    memcpy(at, (char *)c->in[index] + offset, (size_t)size);
    return size;
}

// The picture into the app's Surface: a buffer of the window's queue, the desktop's side writes it (on the
// chip where the frame is on the chip), and it is handed back to the window.
KD_EXPORT jint Java_org_kitedroid_media_Codec_nativeShow(kd_jni env, jclass self, jlong handle, jlong frame,
                                                          jobject surface, jint width, jint height) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    struct window *window;
    struct window_buffer *buffer = NULL;
    int fence = -1;
    int r = -1;
    (void)self;
    if (!c || !frame || !surface || !find() || !android_find()) return -1;
    window = android.from_surface(env, surface);
    if (!window) return -2;
    if (window == c->window) {
        android.release(window);
    } else {
        leave(c);
        kd_window_connect_media(window);
        c->window = window;
    }
    android.set_geometry(window, width, height, 1);
    if (window->dequeue(window, &buffer, &fence) == 0 && buffer != NULL) {
        struct kd_buffer *ours = (struct kd_buffer *)buffer->handle;
        if (ours != NULL && ours->magic == MAGIC) {
            int64_t b[12];
            kd_buffer_describe(ours, b);
            r = desktop.show(c->dec, (void *)(intptr_t)frame, b);
        }
        if (window->queue(window, buffer, fence) != 0) r = -3;
    }
    return r;
}

KD_EXPORT jlong Java_org_kitedroid_media_Codec_nativeShown(kd_jni env, jclass self, jlong handle, jint chip) {
    struct codec *c = (struct codec *)(intptr_t)handle;
    (void)env;
    (void)self;
    return c ? desktop.shown(c->dec, chip) : 0;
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
