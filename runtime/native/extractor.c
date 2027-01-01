// The app's side of the reader: the desktop's libkd_media.so through the bridge, and the native methods of
// org.kitedroid.media.Extractor (docs/media.md). Android's side: Bionic only, no glibc.
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "jni.h"

struct desktop {
    void *(*open)(int, const char *, int64_t, int64_t, int64_t, char *, int);
    void (*close)(void *);
    int (*info)(void *, int64_t *);
    int (*track)(void *, int, int64_t *, char *, int, void *, int);
    int (*pick)(void *, int, int);
    int (*seek)(void *, int64_t, int);
    int (*next)(void *, int64_t *);
    int (*data)(void *, void *, int);
    int (*tag)(void *, const char *, char *, int);
    int (*cover)(void *, void *, int);
    int (*format)(void *, char *, int);
};

static struct desktop desktop;
static int looked;
static char problem[256];

static int find(void) {
    if (looked) return looked > 0;
    looked = -1;
    desktop.open = kd_bridge_find("libkd_media.so", "kd_media_in_open");
    desktop.close = kd_bridge_find("libkd_media.so", "kd_media_in_close");
    desktop.info = kd_bridge_find("libkd_media.so", "kd_media_in_info");
    desktop.track = kd_bridge_find("libkd_media.so", "kd_media_in_track");
    desktop.pick = kd_bridge_find("libkd_media.so", "kd_media_in_pick");
    desktop.seek = kd_bridge_find("libkd_media.so", "kd_media_in_seek");
    desktop.next = kd_bridge_find("libkd_media.so", "kd_media_in_next");
    desktop.data = kd_bridge_find("libkd_media.so", "kd_media_in_data");
    desktop.tag = kd_bridge_find("libkd_media.so", "kd_media_in_tag");
    desktop.cover = kd_bridge_find("libkd_media.so", "kd_media_in_cover");
    desktop.format = kd_bridge_find("libkd_media.so", "kd_media_in_format");
    if (!desktop.open || !desktop.close || !desktop.info || !desktop.track || !desktop.pick ||
        !desktop.seek || !desktop.next || !desktop.data || !desktop.tag || !desktop.cover ||
        !desktop.format) {
        snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
        return 0;
    }
    looked = 1;
    return 1;
}

static void *address(kd_jni env, jobject buffer) {
    if (!buffer) return NULL;
    return KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, buffer);
}

KD_EXPORT jstring Java_org_kitedroid_media_Extractor_nativeProblem(kd_jni env, jclass self) {
    (void)self;
    if (!find() && problem[0] == 0) snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
    return KD_JNI(env, JNI_NEW_STRING_UTF, jstring, const char *)(env, problem);
}

// kind 0: a path; kind 1: an open file descriptor from offset, for length bytes. Returns the reader, or 0.
KD_EXPORT jlong Java_org_kitedroid_media_Extractor_nativeOpen(kd_jni env, jclass self, jint kind,
                                                               jstring path, jint fd, jlong offset,
                                                               jlong length) {
    const char *text = NULL;
    char why[256];
    void *reader;
    (void)self;
    if (!find()) return 0;
    if (path) text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, path, 0);
    why[0] = 0;
    reader = desktop.open(kind, text, fd, offset, length, why, sizeof why);
    if (text) KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, path, text);
    if (!reader) {
        snprintf(problem, sizeof problem, "%s", why[0] ? why : "cannot read it");
        return 0;
    }
    return (jlong)(intptr_t)reader;
}

KD_EXPORT void Java_org_kitedroid_media_Extractor_nativeClose(kd_jni env, jclass self, jlong handle) {
    (void)env;
    (void)self;
    if (handle) desktop.close((void *)(intptr_t)handle);
}

KD_EXPORT void Java_org_kitedroid_media_Extractor_nativeInfo(kd_jni env, jclass self, jlong handle,
                                                              jobject out) {
    int64_t *into = address(env, out);
    (void)self;
    if (!handle || !into) return;
    desktop.info((void *)(intptr_t)handle, into);
}

KD_EXPORT void Java_org_kitedroid_media_Extractor_nativeTrack(kd_jni env, jclass self, jlong handle, jint t,
                                                               jobject out, jobject mime, jobject extra) {
    int64_t *into = address(env, out);
    char *text = address(env, mime);
    void *data = address(env, extra);
    int room = extra ? (int)KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jlong, jobject)(env, extra) : 0;
    (void)self;
    if (!handle || !into || !text) return;
    desktop.track((void *)(intptr_t)handle, t, into, text, 64, data, room);
}

KD_EXPORT void Java_org_kitedroid_media_Extractor_nativePick(kd_jni env, jclass self, jlong handle, jint t,
                                                              jint on) {
    (void)env;
    (void)self;
    if (handle) desktop.pick((void *)(intptr_t)handle, t, on);
}

KD_EXPORT jint Java_org_kitedroid_media_Extractor_nativeSeek(kd_jni env, jclass self, jlong handle, jlong us,
                                                              jint mode) {
    (void)env;
    (void)self;
    return handle ? desktop.seek((void *)(intptr_t)handle, us, mode) : -1;
}

KD_EXPORT jint Java_org_kitedroid_media_Extractor_nativeNext(kd_jni env, jclass self, jlong handle,
                                                              jobject out) {
    int64_t *into = address(env, out);
    (void)self;
    if (!handle || !into) return 0;
    return desktop.next((void *)(intptr_t)handle, into);
}

KD_EXPORT jint Java_org_kitedroid_media_Extractor_nativeData(kd_jni env, jclass self, jlong handle,
                                                              jobject out, jint offset, jint size) {
    char *into = address(env, out);
    (void)self;
    if (!handle || !into || size <= 0) return 0;
    return desktop.data((void *)(intptr_t)handle, into + offset, size);
}

KD_EXPORT jint Java_org_kitedroid_media_Extractor_nativeTag(kd_jni env, jclass self, jlong handle,
                                                             jstring name, jobject out) {
    const char *text;
    char *into = address(env, out);
    int room = out ? (int)KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jlong, jobject)(env, out) : 0;
    int n;
    (void)self;
    if (!handle || !name) return -1;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, name, 0);
    if (!text) return -1;
    n = desktop.tag((void *)(intptr_t)handle, text, into, room);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, name, text);
    return n;
}

KD_EXPORT jint Java_org_kitedroid_media_Extractor_nativeCover(kd_jni env, jclass self, jlong handle,
                                                               jobject out, jint size) {
    void *into = address(env, out);
    (void)self;
    if (!handle) return 0;
    return desktop.cover((void *)(intptr_t)handle, into, size);
}

KD_EXPORT jint Java_org_kitedroid_media_Extractor_nativeFormat(kd_jni env, jclass self, jlong handle,
                                                                jobject out) {
    char *into = address(env, out);
    int room = out ? (int)KD_JNI(env, JNI_GET_DIRECT_BUFFER_CAPACITY, jlong, jobject)(env, out) : 0;
    (void)self;
    if (!handle || !into) return 0;
    return desktop.format((void *)(intptr_t)handle, into, room);
}
