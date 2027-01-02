// The app's side of sound: the desktop's libkd_sound.so through the bridge, and the native methods of
// org.kitedroid.media.Track (docs/sound.md). Android's side: Bionic only, no glibc.
#include "sound.h"

#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "jni.h"

// The functions of the desktop's library, found once. The bridge makes each callable from any Android thread.
struct desktop {
    void *(*open)(int, const char *, const char *, int, int, int, int, char *, size_t);
    long (*write)(void *, const void *, long, int);
    void (*start)(void *);
    void (*pause)(void *);
    void (*stop)(void *);
    void (*flush)(void *);
    void (*volume)(void *, float, float);
    long (*heard)(void *);
    long (*written)(void *);
    int (*gaps)(void *);
    void (*close)(void *);
    void *(*record)(int, int, int, int, int, int, char *, size_t);
    long (*read)(void *, void *, long, int);
};

static struct desktop desktop;
static int looked;
static char problem[256];

static int find(void) {
    if (looked) return looked > 0;
    looked = -1;
    desktop.open = kd_bridge_find("libkd_sound.so", "kd_sound_open");
    desktop.write = kd_bridge_find("libkd_sound.so", "kd_sound_write");
    desktop.start = kd_bridge_find("libkd_sound.so", "kd_sound_start");
    desktop.pause = kd_bridge_find("libkd_sound.so", "kd_sound_pause");
    desktop.stop = kd_bridge_find("libkd_sound.so", "kd_sound_stop");
    desktop.flush = kd_bridge_find("libkd_sound.so", "kd_sound_flush");
    desktop.volume = kd_bridge_find("libkd_sound.so", "kd_sound_volume");
    desktop.heard = kd_bridge_find("libkd_sound.so", "kd_sound_heard");
    desktop.written = kd_bridge_find("libkd_sound.so", "kd_sound_written");
    desktop.gaps = kd_bridge_find("libkd_sound.so", "kd_sound_gaps");
    desktop.close = kd_bridge_find("libkd_sound.so", "kd_sound_close");
    desktop.record = kd_bridge_find("libkd_sound.so", "kd_sound_record_open");
    desktop.read = kd_bridge_find("libkd_sound.so", "kd_sound_read");
    if (!desktop.open || !desktop.write || !desktop.start || !desktop.pause || !desktop.stop ||
        !desktop.flush || !desktop.volume || !desktop.heard || !desktop.written || !desktop.gaps ||
        !desktop.close || !desktop.record || !desktop.read) {
        snprintf(problem, sizeof problem, "%s", kd_bridge_problem());
        return 0;
    }
    looked = 1;
    return 1;
}

KD_EXPORT const char *kd_audio_problem(void) { return problem; }

// The connection the door gave the app, for the native libraries (AAudio, OpenSL ES) that cannot ask for it.
static int connection_fd = -1;
static char app_name[128] = "app";
static char app_icon[128] = "application-x-executable";

KD_EXPORT void kd_audio_connection(int fd) { connection_fd = fd; }
KD_EXPORT int kd_audio_connection_fd(void) { return connection_fd; }

KD_EXPORT void kd_audio_identity(const char *name, const char *icon) {
    snprintf(app_name, sizeof app_name, "%s", name && *name ? name : "app");
    snprintf(app_icon, sizeof app_icon, "%s", icon && *icon ? icon : "application-x-executable");
}

KD_EXPORT const char *kd_audio_name(void) { return app_name; }
KD_EXPORT const char *kd_audio_icon(void) { return app_icon; }

struct stream {
    void *sound;
    int bytes;
    int channels;
};

KD_EXPORT void *kd_audio_open(int connection, const char *name, const char *icon, int rate, int channels,
                              int format, int frames, char *why, size_t size) {
    struct stream *s;
    void *sound;
    if (!find()) {
        snprintf(why, size, "%s", problem[0] ? problem : "no sound library");
        return NULL;
    }
    sound = desktop.open(connection, name, icon, rate, channels, format, frames, why, size);
    if (!sound) return NULL;
    s = calloc(1, sizeof *s);
    if (!s) {
        desktop.close(sound);
        snprintf(why, size, "no memory");
        return NULL;
    }
    s->sound = sound;
    s->channels = channels;
    s->bytes = channels * (format == 4 || format == 22 ? 4 : format == 3 ? 1 : format == 21 ? 3 : 2);
    return s;
}

KD_EXPORT void *kd_audio_record_open(int connection, int rate, int channels, int format, int frames, int talk,
                                     char *why, size_t size) {
    struct stream *s;
    void *sound;
    if (!find()) {
        snprintf(why, size, "%s", problem[0] ? problem : "no sound library");
        return NULL;
    }
    sound = desktop.record(connection, rate, channels, format, frames, talk, why, size);
    if (!sound) return NULL;
    s = calloc(1, sizeof *s);
    if (!s) {
        desktop.close(sound);
        snprintf(why, size, "no memory");
        return NULL;
    }
    s->sound = sound;
    s->channels = channels;
    s->bytes = channels * (format == 4 || format == 22 ? 4 : format == 3 ? 1 : format == 21 ? 3 : 2);
    return s;
}

KD_EXPORT long kd_audio_read(void *stream, void *data, long frames, int wait) {
    return desktop.read(((struct stream *)stream)->sound, data, frames, wait);
}

KD_EXPORT long kd_audio_write(void *stream, const void *data, long frames, int wait) {
    struct stream *s = stream;
    return desktop.write(s->sound, data, frames, wait);
}

KD_EXPORT void kd_audio_start(void *stream) { desktop.start(((struct stream *)stream)->sound); }
KD_EXPORT void kd_audio_pause(void *stream) { desktop.pause(((struct stream *)stream)->sound); }
KD_EXPORT void kd_audio_stop(void *stream) { desktop.stop(((struct stream *)stream)->sound); }
KD_EXPORT void kd_audio_flush(void *stream) { desktop.flush(((struct stream *)stream)->sound); }
KD_EXPORT void kd_audio_volume(void *stream, float left, float right) {
    desktop.volume(((struct stream *)stream)->sound, left, right);
}
KD_EXPORT long kd_audio_heard(void *stream) { return desktop.heard(((struct stream *)stream)->sound); }
KD_EXPORT long kd_audio_written(void *stream) { return desktop.written(((struct stream *)stream)->sound); }
KD_EXPORT int kd_audio_gaps(void *stream) { return desktop.gaps(((struct stream *)stream)->sound); }

KD_EXPORT void kd_audio_close(void *stream) {
    struct stream *s = stream;
    if (!s) return;
    desktop.close(s->sound);
    free(s);
}

// The native methods of org.kitedroid.media.Track. A stream is a long: its pointer.

KD_EXPORT jlong Java_org_kitedroid_media_Track_nativeOpen(kd_jni env, jclass self, jint connection,
                                                    jstring name, jstring icon, jint rate, jint channels,
                                                    jint format, jint frames) {
    const char *text;
    const char *mark;
    char why[256];
    void *stream;
    (void)self;
    why[0] = 0;
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, name, 0);
    if (!text) return 0;
    mark = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, icon, 0);
    if (!mark) {
        KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, name, text);
        return 0;
    }
    stream = kd_audio_open(connection, text, mark, rate, channels, format, frames, why, sizeof why);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, icon, mark);
    KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, name, text);
    if (!stream) {
        snprintf(problem, sizeof problem, "%s", why[0] ? why : "no sound");
        return 0;
    }
    return (jlong)(intptr_t)stream;
}

KD_EXPORT jint Java_org_kitedroid_media_Track_nativeWrite(kd_jni env, jclass self, jlong stream,
                                                    jobject buffer, jint offset, jint frames,
                                                    jboolean wait) {
    struct stream *s = (struct stream *)(intptr_t)stream;
    void *data;
    (void)self;
    if (!s) return -1;
    data = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, buffer);
    if (!data) return -1;
    return (jint)desktop.write(s->sound, (const char *)data + offset, frames, wait);
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativeStart(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    if (stream) kd_audio_start((struct stream *)(intptr_t)stream);
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativePause(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    if (stream) kd_audio_pause((struct stream *)(intptr_t)stream);
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativeStop(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    if (stream) kd_audio_stop((struct stream *)(intptr_t)stream);
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativeFlush(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    if (stream) kd_audio_flush((struct stream *)(intptr_t)stream);
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativeVolume(kd_jni env, jclass self, jlong stream,
                                                     jfloat left, jfloat right) {
    (void)env;
    (void)self;
    if (stream) kd_audio_volume((struct stream *)(intptr_t)stream, left, right);
}

KD_EXPORT jlong Java_org_kitedroid_media_Track_nativeHeard(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    return stream ? kd_audio_heard((struct stream *)(intptr_t)stream) : 0;
}

KD_EXPORT jint Java_org_kitedroid_media_Track_nativeGaps(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    return stream ? kd_audio_gaps((struct stream *)(intptr_t)stream) : 0;
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativeClose(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    if (stream) kd_audio_close((struct stream *)(intptr_t)stream);
}

KD_EXPORT void Java_org_kitedroid_media_Track_nativeConnection(kd_jni env, jclass self, jint fd,
                                                         jstring name, jstring icon) {
    const char *text;
    const char *mark;
    (void)self;
    kd_audio_connection(fd);
    text = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, name, 0);
    mark = KD_JNI(env, JNI_GET_STRING_UTF_CHARS, const char *, jstring, jboolean *)(env, icon, 0);
    if (text && mark) kd_audio_identity(text, mark);
    if (mark) KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, icon, mark);
    if (text) KD_JNI(env, JNI_RELEASE_STRING_UTF_CHARS, void, jstring, const char *)(env, name, text);
}

// The native methods of org.kitedroid.media.Microphone: a recording, as a long, its pointer.

KD_EXPORT jlong Java_org_kitedroid_media_Microphone_nativeOpen(kd_jni env, jclass self, jint connection,
                                                              jint rate, jint channels, jint format,
                                                              jint frames, jboolean talk) {
    char why[256];
    void *stream;
    (void)env;
    (void)self;
    why[0] = 0;
    stream = kd_audio_record_open(connection, rate, channels, format, frames, talk, why, sizeof why);
    if (!stream) snprintf(problem, sizeof problem, "%s", why[0] ? why : "no microphone");
    return (jlong)(intptr_t)stream;
}

KD_EXPORT jint Java_org_kitedroid_media_Microphone_nativeRead(kd_jni env, jclass self, jlong stream,
                                                             jobject buffer, jint frames, jboolean wait) {
    void *data = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, buffer);
    (void)self;
    if (!stream || !data) return -1;
    return (jint)kd_audio_read((void *)(intptr_t)stream, data, frames, wait);
}

KD_EXPORT void Java_org_kitedroid_media_Microphone_nativeRun(kd_jni env, jclass self, jlong stream,
                                                            jboolean run) {
    (void)env;
    (void)self;
    if (!stream) return;
    if (run) {
        kd_audio_start((void *)(intptr_t)stream);
    } else {
        kd_audio_pause((void *)(intptr_t)stream);
    }
}

KD_EXPORT void Java_org_kitedroid_media_Microphone_nativeClose(kd_jni env, jclass self, jlong stream) {
    (void)env;
    (void)self;
    if (stream) kd_audio_close((void *)(intptr_t)stream);
}
