// The app's side of the encoders and the muxer: the desktop's libkd_media.so through the bridge, and the
// native methods of org.kitedroid.media.Encoder, Muxer and Recorder (docs/media.md, M5.6). Android's side:
// Bionic only, no glibc.
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "graphics.h"
#include "jni.h"

// The functions of the desktop's library, found once. The bridge makes each callable from any Android thread.
struct desktop {
    int (*chip)(const char *);
    int (*encoders)(char *, int);
    void *(*enc_open)(const char *, const int64_t *, char *, int);
    void (*enc_close)(void *);
    int (*enc_start)(void *);
    int (*enc_send)(void *, const void *, int, int64_t, int);
    int (*enc_rgba)(void *, const void *, int, int, int, int64_t);
    int (*enc_surface)(void *, const int64_t *, int64_t);
    int (*enc_get)(void *, int64_t *, void *, int);
    int (*enc_extra)(void *, void *, int);
    void *(*mux_open)(int, int, char *, int);
    void (*mux_close)(void *);
    int (*mux_track)(void *, const char *, const int64_t *, const void *, int, char *, int);
    int (*mux_start)(void *, char *, int);
    int (*mux_write)(void *, int, const void *, int, int64_t, int);
    int (*mux_stop)(void *, char *, int);
};

static struct desktop desktop;
static int looked;
static char problem[256];

// One encoder as Android's side sees it: the desktop's encoder, the window behind its input surface, and
// the memory of its buffers.
struct enc {
    void *enc;
    struct kd_window *window;
    int width, height;
    int audio;
    int started;
    int64_t start_ns;
    void *in[8];
    size_t in_cap[8];
    void *out[8];
    size_t out_cap[8];
};

struct mux {
    void *mux;
    int rotation;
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

static int64_t now_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000000LL + now.tv_nsec;
}

static int find(void) {
    if (looked) return looked > 0;
    looked = -1;
    desktop.chip = kd_bridge_find("libkd_media.so", "kd_media_encode_chip");
    desktop.encoders = kd_bridge_find("libkd_media.so", "kd_media_encoders");
    desktop.enc_open = kd_bridge_find("libkd_media.so", "kd_media_enc_open");
    desktop.enc_close = kd_bridge_find("libkd_media.so", "kd_media_enc_close");
    desktop.enc_start = kd_bridge_find("libkd_media.so", "kd_media_enc_start");
    desktop.enc_send = kd_bridge_find("libkd_media.so", "kd_media_enc_send");
    desktop.enc_rgba = kd_bridge_find("libkd_media.so", "kd_media_enc_rgba");
    desktop.enc_surface = kd_bridge_find("libkd_media.so", "kd_media_enc_surface");
    desktop.enc_get = kd_bridge_find("libkd_media.so", "kd_media_enc_get");
    desktop.enc_extra = kd_bridge_find("libkd_media.so", "kd_media_enc_extra");
    desktop.mux_open = kd_bridge_find("libkd_media.so", "kd_media_mux_open");
    desktop.mux_close = kd_bridge_find("libkd_media.so", "kd_media_mux_close");
    desktop.mux_track = kd_bridge_find("libkd_media.so", "kd_media_mux_track");
    desktop.mux_start = kd_bridge_find("libkd_media.so", "kd_media_mux_start");
    desktop.mux_write = kd_bridge_find("libkd_media.so", "kd_media_mux_write");
    desktop.mux_stop = kd_bridge_find("libkd_media.so", "kd_media_mux_stop");
    if (!desktop.chip || !desktop.encoders || !desktop.enc_open || !desktop.enc_close ||
        !desktop.enc_start || !desktop.enc_send || !desktop.enc_rgba || !desktop.enc_surface ||
        !desktop.enc_get ||
        !desktop.enc_extra || !desktop.mux_open || !desktop.mux_close || !desktop.mux_track ||
        !desktop.mux_start || !desktop.mux_write || !desktop.mux_stop) {
        snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
        return 0;
    }
    looked = 1;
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

// Waits for the drawing to finish, then closes the fence.
static void wait_fence(int fence) {
    enum { POLLIN = 1 };
    if (fence < 0) return;
    struct pollfd file = {.fd = fence, .events = POLLIN};
    while (poll(&file, 1, -1) < 0) {
    }
    close(fence);
}

// A picture drawn into the encoder's input surface: encoded on the chip, without a copy.
static void show(void *receiver, struct kd_picture *picture) {
    struct enc *e = receiver;
    int fence = picture->fence;
    picture->fence = -1;
    wait_fence(fence);
    int64_t pts = (now_ns() - e->start_ns) / 1000;
    if (picture->buffer->plain) {
        // A Canvas drew in plain memory: the processor turns it into NV12 for the encoder.
        const uint8_t *rgba = kd_buffer_map(picture->buffer);
        if (rgba) {
            desktop.enc_rgba(e->enc, rgba, picture->buffer->width, picture->buffer->height,
                             picture->buffer->stride * 4, pts);
        }
    } else {
        int64_t b[12];
        describe(picture->buffer, b);
        desktop.enc_surface(e->enc, b, pts);
    }
    kd_picture_release(picture, -1);
}

// The window behind an app's Surface: Android's own libandroid.so makes one from the Surface's number.
static struct {
    int state;  // 0: not tried, 1: ready, -1: missing
    void *(*to_surface)(kd_jni env, struct window *window);
} android;

static int android_find(void) {
    if (android.state) return android.state > 0;
    android.state = -1;
    void *library = dlopen("libandroid.so", RTLD_NOW);
    if (!library) return 0;
    android.to_surface = dlsym(library, "ANativeWindow_toSurface");
    if (!android.to_surface) return 0;
    android.state = 1;
    return 1;
}

// ---- org.kitedroid.media.Encoder ----

KD_EXPORT jstring Java_org_kitedroid_media_Encoder_nativeProblem(kd_jni env, jclass self) {
    (void)self;
    if (!find() && problem[0] == 0) snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
    return KD_JNI(env, JNI_NEW_STRING_UTF, jstring, const char *)(env, problem);
}

KD_EXPORT jlong Java_org_kitedroid_media_Encoder_nativeOpen(kd_jni env, jclass self, jstring mime,
                                                             jlongArray opts) {
    const char *text;
    char why[256];
    int64_t o[7] = {0};
    (void)self;
    if (!find()) return 0;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    if (!text) return 0;
    if (opts) {
        KD_JNI(env, JNI_GET_LONG_ARRAY_REGION, void, jlongArray, jsize, jsize, jlong *)(env, opts, 0, 7, o);
    }
    why[0] = 0;
    void *enc = desktop.enc_open(text, o, why, sizeof why);
    int audio = strncmp(text, "audio/", 6) == 0;
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    if (!enc) {
        snprintf(problem, sizeof problem, "%s", why[0] ? why : "no encoder");
        return 0;
    }
    struct enc *e = calloc(1, sizeof *e);
    if (!e) {
        desktop.enc_close(enc);
        return 0;
    }
    e->enc = enc;
    e->width = (int)o[0];
    e->height = (int)o[1];
    e->audio = audio;
    return (jlong)(intptr_t)e;
}

KD_EXPORT void Java_org_kitedroid_media_Encoder_nativeClose(kd_jni env, jclass self, jlong handle) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (!e) return;
    if (e->window) kd_window_close(e->window);
    desktop.enc_close(e->enc);
    for (int i = 0; i < 8; i++) free(e->in[i]);
    for (int i = 0; i < 8; i++) free(e->out[i]);
    free(e);
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeStart(kd_jni env, jclass self, jlong handle) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (!e) return -1;
    e->start_ns = now_ns();
    e->started = 1;
    return desktop.enc_start(e->enc);
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeSend(kd_jni env, jclass self, jlong handle,
                                                            jobject data, jint offset, jint size, jlong pts,
                                                            jint end) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e) return -5;
    char *at = data ? KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, data) : NULL;
    return desktop.enc_send(e->enc, at ? at + offset : NULL, size, pts, end);
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeGet(kd_jni env, jclass self, jlong handle,
                                                           jobject info, jint index, jint room_size) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e || index < 0 || index >= 8) return -5;
    void *at = room(&e->out[index], &e->out_cap[index], (size_t)(room_size > 0 ? room_size : 1));
    if (!at) return -12;
    int64_t v[8] = {0};
    int n = desktop.enc_get(e->enc, v, at, room_size);
    if (info) {
        int64_t *into = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, info);
        if (into) {
            for (int i = 0; i < 8; i++) into[i] = v[i];
        }
    }
    return n;
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeExtra(kd_jni env, jclass self, jlong handle,
                                                             jobject out) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e || !out) return 0;
    void *at = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out);
    jlong cap = KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jlong, jobject)(env, out);
    if (!at) return 0;
    return desktop.enc_extra(e->enc, at, (int)cap);
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeSurface(kd_jni env, jclass self, jlong handle,
                                                               jobject b, jlong pts) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e || !b) return -5;
    int64_t *v = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, b);
    if (!v) return -5;
    return desktop.enc_surface(e->enc, v, pts);
}

KD_EXPORT jobject Java_org_kitedroid_media_Encoder_nativeInputSurface(kd_jni env, jclass self, jlong handle,
                                                                      jint width, jint height) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e || e->audio || !android_find()) return NULL;
    if (!e->window) {
        e->window = kd_window_open(width, height, show, e);
        if (!e->window) return NULL;
    }
    return android.to_surface(env, kd_window_native(e->window));
}

KD_EXPORT jobject Java_org_kitedroid_media_Encoder_nativeInput(kd_jni env, jclass self, jlong handle,
                                                                jint index, jint size) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e || index < 0 || index >= 8) return NULL;
    void *at = room(&e->in[index], &e->in_cap[index], (size_t)(size > 0 ? size : 1));
    return view(env, at, (size_t)size);
}

KD_EXPORT jobject Java_org_kitedroid_media_Encoder_nativeOutput(kd_jni env, jclass self, jlong handle,
                                                                 jint index, jint size) {
    struct enc *e = (struct enc *)(intptr_t)handle;
    (void)self;
    if (!e || index < 0 || index >= 8) return NULL;
    if ((size_t)size > e->out_cap[index]) return NULL;
    return view(env, e->out[index], (size_t)size);
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeChip(kd_jni env, jclass self, jstring mime) {
    (void)self;
    if (!find() || !mime) return 0;
    const char *text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    if (!text) return 0;
    int r = desktop.chip(text);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    return r;
}

KD_EXPORT jint Java_org_kitedroid_media_Encoder_nativeEncoders(kd_jni env, jclass self, jobject out) {
    (void)self;
    if (!find() || !out) return 0;
    void *at = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, out);
    jlong cap = KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jlong, jobject)(env, out);
    if (!at) return 0;
    return desktop.encoders(at, (int)cap);
}

// ---- org.kitedroid.media.Muxer ----

KD_EXPORT jstring Java_org_kitedroid_media_Muxer_nativeMuxProblem(kd_jni env, jclass self) {
    (void)self;
    if (!find() && problem[0] == 0) snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
    return KD_JNI(env, JNI_NEW_STRING_UTF, jstring, const char *)(env, problem);
}

KD_EXPORT jlong Java_org_kitedroid_media_Muxer_nativeMuxOpen(kd_jni env, jclass self, jint fd, jint format) {
    (void)env;
    (void)self;
    if (!find()) return 0;
    char why[256] = {0};
    void *mux = desktop.mux_open(fd, format, why, sizeof why);
    if (!mux) {
        snprintf(problem, sizeof problem, "%s", why[0] ? why : "no muxer");
        return 0;
    }
    struct mux *m = calloc(1, sizeof *m);
    if (!m) {
        desktop.mux_close(mux);
        return 0;
    }
    m->mux = mux;
    return (jlong)(intptr_t)m;
}

KD_EXPORT void Java_org_kitedroid_media_Muxer_nativeMuxClose(kd_jni env, jclass self, jlong handle) {
    struct mux *m = (struct mux *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (!m) return;
    desktop.mux_close(m->mux);
    free(m);
}

KD_EXPORT jint Java_org_kitedroid_media_Muxer_nativeMuxTrack(kd_jni env, jclass self, jlong handle,
                                                              jstring mime, jlongArray opts, jbyteArray extra,
                                                              jint extra_size) {
    struct mux *m = (struct mux *)(intptr_t)handle;
    (void)self;
    if (!m || !mime) return -1;
    const char *text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, mime, 0);
    if (!text) return -1;
    int64_t o[4] = {0};
    if (opts) {
        KD_JNI(env, JNI_GET_LONG_ARRAY_REGION, void, jlongArray, jsize, jsize, jlong *)(env, opts, 0, 4, o);
    }
    o[2] = m->rotation;
    char *bytes = NULL;
    if (extra && extra_size > 0) {
        bytes = malloc((size_t)extra_size);
        if (bytes) {
            KD_JNI(env, JNI_GET_BYTE_ARRAY_REGION, void, jbyteArray, jsize, jsize, jbyte *)(env, extra, 0,
                                                                                           extra_size,
                                                                                           (jbyte *)bytes);
        }
    }
    char why[256] = {0};
    int t = desktop.mux_track(m->mux, text, o, bytes, bytes ? extra_size : 0, why, sizeof why);
    free(bytes);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, mime, text);
    if (t < 0) snprintf(problem, sizeof problem, "%s", why[0] ? why : "no track");
    return t;
}

KD_EXPORT void Java_org_kitedroid_media_Muxer_nativeMuxRotate(kd_jni env, jclass self, jlong handle,
                                                               jint degrees) {
    struct mux *m = (struct mux *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (m) m->rotation = degrees;
}

KD_EXPORT jint Java_org_kitedroid_media_Muxer_nativeMuxStart(kd_jni env, jclass self, jlong handle) {
    struct mux *m = (struct mux *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (!m) return -1;
    char why[256] = {0};
    int r = desktop.mux_start(m->mux, why, sizeof why);
    if (r != 0) snprintf(problem, sizeof problem, "%s", why[0] ? why : "the muxer would not start");
    return r;
}

KD_EXPORT jint Java_org_kitedroid_media_Muxer_nativeMuxWrite(kd_jni env, jclass self, jlong handle,
                                                               jint track, jobject data, jint offset,
                                                               jint size, jlong pts, jint flags) {
    struct mux *m = (struct mux *)(intptr_t)handle;
    (void)self;
    if (!m || !data) return -1;
    char *at = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, data);
    if (!at) return -1;
    return desktop.mux_write(m->mux, track, at + offset, size, pts, flags & 1);
}

KD_EXPORT jint Java_org_kitedroid_media_Muxer_nativeMuxStop(kd_jni env, jclass self, jlong handle) {
    struct mux *m = (struct mux *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (!m) return -1;
    char why[256] = {0};
    int r = desktop.mux_stop(m->mux, why, sizeof why);
    if (r != 0) snprintf(problem, sizeof problem, "%s", why[0] ? why : "the muxer would not stop");
    return r;
}

// ---- org.kitedroid.media.Recorder ----

KD_EXPORT jint Java_org_kitedroid_media_Recorder_nativeRecDupFd(kd_jni env, jclass self, jint fd) {
    (void)env;
    (void)self;
    return fd >= 0 ? dup(fd) : -1;
}

KD_EXPORT void Java_org_kitedroid_media_Recorder_nativeRecCloseFd(kd_jni env, jclass self, jint fd) {
    (void)env;
    (void)self;
    if (fd >= 0) close(fd);
}
