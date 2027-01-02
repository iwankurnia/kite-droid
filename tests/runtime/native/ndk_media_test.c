// Android's native media interfaces inside Android: AMediaFormat, AMediaExtractor, AMediaCodec and
// AImageReader (tests/runtime/test_ndk_media.py). docs/media.md says how it works.
#include "ndk.h"
#include "program.h"

void __android_log_stderr_logger(const void *message);
void __android_log_set_logger(void (*logger)(const void *message));

// AImageReader and AImage are Android's own (ndk_image.c hands them on); the types are opaque here.
typedef struct AImageReader AImageReader;
typedef struct AImage AImage;
typedef struct AHardwareBuffer AHardwareBuffer;
media_status_t AImageReader_newWithUsage(int32_t width, int32_t height, int32_t format, uint64_t usage,
                                         int32_t maxImages, AImageReader **reader);
media_status_t AImageReader_getWindow(AImageReader *reader, ANativeWindow **window);
media_status_t AImageReader_acquireNextImage(AImageReader *reader, AImage **image);
void AImageReader_delete(AImageReader *reader);
void AImage_delete(AImage *image);
media_status_t AImage_getPlaneData(const AImage *image, int plane, uint8_t **data, int *length);
media_status_t AImage_getPlaneRowStride(const AImage *image, int plane, int *stride);
media_status_t AImage_getHardwareBuffer(const AImage *image, AHardwareBuffer **buffer);

#define check(true_thing, ...)                          \
    do {                                                \
        if (!(true_thing)) {                            \
            dprintf(1, "line %d: ", __LINE__);          \
            dprintf(1, __VA_ARGS__);                    \
            dprintf(1, "\n");                           \
            abort();                                    \
        }                                               \
    } while (0)

enum { W = 160, H = 120, FRAMES = 12, BARS = 8, BAR_W = 16, BAR_Y = 50 };

static AMediaExtractor *open_film(const char *path) {
    AMediaExtractor *ex = AMediaExtractor_new();
    check(ex != NULL, "no extractor");
    check(AMediaExtractor_setDataSource(ex, path) == AMEDIA_OK, "cannot open %s", path);
    return ex;
}

static int find_track(AMediaExtractor *ex, const char *prefix, AMediaFormat **out) {
    size_t count = AMediaExtractor_getTrackCount(ex);
    for (size_t i = 0; i < count; i++) {
        AMediaFormat *format = AMediaExtractor_getTrackFormat(ex, i);
        check(format != NULL, "no format for track %zu", i);
        const char *mime = NULL;
        if (AMediaFormat_getString(format, "mime", &mime) && mime &&
            strncmp(mime, prefix, strlen(prefix)) == 0) {
            *out = format;
            return (int)i;
        }
        AMediaFormat_delete(format);
    }
    return -1;
}

static int picture_number(const uint8_t *pixels, int stride, int bytes) {
    int number = 0;
    for (int i = 0; i < BARS; i++) {
        int x = i * BAR_W + BAR_W / 2;
        const uint8_t *p = pixels + BAR_Y * stride + x * bytes;
        int sum = bytes == 1 ? p[0] : (p[0] + p[1] + p[2]) / 3;
        if (sum > 128) number |= 1 << i;
    }
    return number;
}

static void check_numbers(const int *numbers, int count) {
    check(count == FRAMES, "%d pictures, wanted %d", count, FRAMES);
    for (int i = 0; i < count; i++) check(numbers[i] == i, "picture %d is number %d", i, numbers[i]);
}

// Decodes the film's video track to memory (NV12) and checks every picture's number.
static void memory(const char *path) {
    AMediaExtractor *ex = open_film(path);
    check(AMediaExtractor_getTrackCount(ex) == 2, "tracks %zu", AMediaExtractor_getTrackCount(ex));
    AMediaFormat *file = AMediaExtractor_getFileFormat(ex);
    check(file != NULL, "no file format");
    const char *file_mime = NULL;
    check(AMediaFormat_getString(file, "mime", &file_mime) && strcmp(file_mime, "video/mp4") == 0,
          "file mime %s", file_mime ? file_mime : "(null)");
    AMediaFormat_delete(file);
    AMediaFormat *track = NULL;
    int index = find_track(ex, "video/", &track);
    check(index >= 0, "no video track");
    check(AMediaExtractor_selectTrack(ex, (size_t)index) == AMEDIA_OK, "select track");
    const char *mime = NULL;
    check(AMediaFormat_getString(track, "mime", &mime) && mime, "no mime");
    char mime_copy[64];
    snprintf(mime_copy, sizeof mime_copy, "%s", mime);
    AMediaCodec *codec = AMediaCodec_createDecoderByType(mime_copy);
    check(codec != NULL, "no decoder for %s", mime_copy);
    char *name = NULL;
    check(AMediaCodec_getName(codec, &name) == AMEDIA_OK && name, "no name");
    printf("name %s\n", name);
    AMediaCodec_releaseName(codec, name);
    check(AMediaCodec_configure(codec, track, NULL, NULL, 0) == AMEDIA_OK, "configure");
    AMediaFormat_delete(track);
    check(AMediaCodec_start(codec) == AMEDIA_OK, "start");
    int input_done = 0, output_done = 0, count = 0, format_seen = 0, width = 0, height = 0;
    int numbers[FRAMES];
    for (int rounds = 0; rounds < 10000 && !output_done; rounds++) {
        if (!input_done) {
            ssize_t in = AMediaCodec_dequeueInputBuffer(codec, 10000);
            if (in >= 0) {
                size_t cap = 0;
                uint8_t *buffer = AMediaCodec_getInputBuffer(codec, (size_t)in, &cap);
                check(buffer != NULL, "no input buffer");
                if (AMediaExtractor_advance(ex)) {
                    size_t size = AMediaExtractor_getSampleSize(ex);
                    check(size <= cap, "sample %zu > %zu", size, cap);
                    ssize_t read = AMediaExtractor_readSampleData(ex, buffer, cap);
                    check(read == (ssize_t)size, "read %zd of %zu", read, size);
                    int64_t time = AMediaExtractor_getSampleTime(ex);
                    check(AMediaCodec_queueInputBuffer(codec, (size_t)in, 0, size, (uint64_t)time, 0) ==
                              AMEDIA_OK,
                          "queue input");
                } else {
                    check(AMediaCodec_queueInputBuffer(codec, (size_t)in, 0, 0, 0,
                                                       AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) == AMEDIA_OK,
                          "queue end");
                    input_done = 1;
                }
            }
        }
        for (;;) {
            AMediaCodecBufferInfo info;
            ssize_t out = AMediaCodec_dequeueOutputBuffer(codec, &info, 0);
            if (out == AMEDIACODEC_INFO_TRY_AGAIN_LATER) break;
            if (out == AMEDIACODEC_INFO_OUTPUT_BUFFERS_CHANGED) continue;
            if (out == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED) {
                AMediaFormat *format = AMediaCodec_getOutputFormat(codec);
                check(format != NULL, "no output format");
                check(AMediaFormat_getInt32(format, "width", &width), "no width");
                check(AMediaFormat_getInt32(format, "height", &height), "no height");
                AMediaFormat_delete(format);
                format_seen = 1;
                continue;
            }
            check(out >= 0, "dequeue output %zd", out);
            if (info.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) {
                AMediaCodec_releaseOutputBuffer(codec, (size_t)out, false);
                output_done = 1;
                break;
            }
            size_t size = 0;
            uint8_t *pixels = AMediaCodec_getOutputBuffer(codec, (size_t)out, &size);
            check(pixels != NULL, "no output buffer");
            check(width == W && height == H, "size %d x %d", width, height);
            check(size >= (size_t)W * H, "output %zu bytes", size);
            if (count < FRAMES) numbers[count] = picture_number(pixels, width, 1);
            count++;
            AMediaCodec_releaseOutputBuffer(codec, (size_t)out, false);
        }
    }
    check(format_seen, "no output format");
    check(output_done, "no end of stream");
    check_numbers(numbers, count);
    // Stop and start again: the codec is still configured.
    check(AMediaCodec_stop(codec) == AMEDIA_OK, "stop");
    check(AMediaCodec_start(codec) == AMEDIA_OK, "start again");
    check(AMediaCodec_stop(codec) == AMEDIA_OK, "stop again");
    AMediaCodec_delete(codec);
    // A freed handle is an error, not a crash.
    check(AMediaCodec_flush(codec) == AMEDIA_ERROR_INVALID_OBJECT, "freed codec did not say invalid");
    AMediaExtractor_delete(ex);
    printf("memory %d\n", count);
}

#define LATER 100000000  // ns

static int64_t now_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

// Decodes the film's video track to a window made by AImageReader, and reads the pictures back from it.
static void surface(const char *path) {
    AImageReader *reader = NULL;
    media_status_t r = AImageReader_newWithUsage(W, H, 1, USED_BY_PROCESSOR, 4, &reader);
    check(r == AMEDIA_OK && reader != NULL, "AImageReader_newWithUsage: %d", r);
    ANativeWindow *window = NULL;
    check(AImageReader_getWindow(reader, &window) == AMEDIA_OK && window != NULL, "no window");
    AMediaExtractor *ex = open_film(path);
    AMediaFormat *track = NULL;
    int index = find_track(ex, "video/", &track);
    check(index >= 0, "no video track");
    check(AMediaExtractor_selectTrack(ex, (size_t)index) == AMEDIA_OK, "select track");
    const char *mime = NULL;
    check(AMediaFormat_getString(track, "mime", &mime) && mime, "no mime");
    char mime_copy[64];
    snprintf(mime_copy, sizeof mime_copy, "%s", mime);
    AMediaCodec *codec = AMediaCodec_createDecoderByType(mime_copy);
    check(codec != NULL, "no decoder for %s", mime_copy);
    check(AMediaCodec_configure(codec, track, window, NULL, 0) == AMEDIA_OK, "configure");
    AMediaFormat_delete(track);
    check(AMediaCodec_start(codec) == AMEDIA_OK, "start");
    int input_done = 0, output_done = 0, count = 0;
    int numbers[FRAMES];
    for (int rounds = 0; rounds < 10000 && !output_done; rounds++) {
        if (!input_done) {
            ssize_t in = AMediaCodec_dequeueInputBuffer(codec, 10000);
            if (in >= 0) {
                size_t cap = 0;
                uint8_t *buffer = AMediaCodec_getInputBuffer(codec, (size_t)in, &cap);
                check(buffer != NULL, "no input buffer");
                if (AMediaExtractor_advance(ex)) {
                    size_t size = AMediaExtractor_getSampleSize(ex);
                    ssize_t read = AMediaExtractor_readSampleData(ex, buffer, cap);
                    check(read == (ssize_t)size, "read %zd of %zu", read, size);
                    int64_t time = AMediaExtractor_getSampleTime(ex);
                    check(AMediaCodec_queueInputBuffer(codec, (size_t)in, 0, size, (uint64_t)time, 0) ==
                              AMEDIA_OK,
                          "queue input");
                } else {
                    check(AMediaCodec_queueInputBuffer(codec, (size_t)in, 0, 0, 0,
                                                       AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) == AMEDIA_OK,
                          "queue end");
                    input_done = 1;
                }
            }
        }
        for (;;) {
            AMediaCodecBufferInfo info;
            ssize_t out = AMediaCodec_dequeueOutputBuffer(codec, &info, 0);
            if (out == AMEDIACODEC_INFO_TRY_AGAIN_LATER) break;
            if (out == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED ||
                out == AMEDIACODEC_INFO_OUTPUT_BUFFERS_CHANGED)
                continue;
            check(out >= 0, "dequeue output %zd", out);
            if (info.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) {
                AMediaCodec_releaseOutputBuffer(codec, (size_t)out, false);
                output_done = 1;
                break;
            }
            AImage *image = NULL;
            if (count % 4 == 3) {
                // With a time it is shown then, and not before (VLC gives pictures half a second early).
                int64_t due = now_ns() + LATER, seen;
                check(AMediaCodec_releaseOutputBufferAtTime(codec, (size_t)out, due) == AMEDIA_OK,
                      "release at a time");
                while ((r = AImageReader_acquireNextImage(reader, &image)) != AMEDIA_OK &&
                       now_ns() < due + LATER)
                    usleep(1000);
                seen = now_ns();
                check(seen >= due && seen < due + LATER, "shown %lld ms after its time",
                      (long long)(seen - due) / 1000000);
            } else {
                check(AMediaCodec_releaseOutputBuffer(codec, (size_t)out, true) == AMEDIA_OK,
                      "release render");
                r = AImageReader_acquireNextImage(reader, &image);
            }
            check(r == AMEDIA_OK && image != NULL, "acquire image: %d", r);
            AHardwareBuffer *buffer = NULL;
            check(AImage_getHardwareBuffer(image, &buffer) == AMEDIA_OK && buffer != NULL,
                  "no hardware buffer");
            uint8_t *pixels = NULL;
            int length = 0, stride = 0;
            check(AImage_getPlaneData(image, 0, &pixels, &length) == AMEDIA_OK && pixels != NULL,
                  "no plane data");
            check(AImage_getPlaneRowStride(image, 0, &stride) == AMEDIA_OK && stride >= W * 4,
                  "stride %d", stride);
            if (count < FRAMES) numbers[count] = picture_number(pixels, stride, 4);
            count++;
            AImage_delete(image);
        }
    }
    check(output_done, "no end of stream");
    check_numbers(numbers, count);
    AMediaCodec_delete(codec);
    AMediaExtractor_delete(ex);
    AImageReader_delete(reader);
    printf("surface %d\n", count);
}

// Asynchronous callbacks: the decoder calls us on a thread of its own.
struct async_state {
    AMediaExtractor *ex;
    int input_done, done, frames, format_seen, errors, other_thread;
    int width, height;
    int numbers[FRAMES];
    long main_thread;
};

static void on_input(AMediaCodec *codec, void *user, int32_t index) {
    struct async_state *s = user;
    if (s->input_done) return;
    size_t cap = 0;
    uint8_t *buffer = AMediaCodec_getInputBuffer(codec, (size_t)index, &cap);
    if (!buffer) {
        s->errors++;
        return;
    }
    if (AMediaExtractor_advance(s->ex)) {
        size_t size = AMediaExtractor_getSampleSize(s->ex);
        ssize_t read = AMediaExtractor_readSampleData(s->ex, buffer, cap);
        if (read != (ssize_t)size) {
            s->errors++;
            return;
        }
        int64_t time = AMediaExtractor_getSampleTime(s->ex);
        if (AMediaCodec_queueInputBuffer(codec, (size_t)index, 0, size, (uint64_t)time, 0) != AMEDIA_OK)
            s->errors++;
    } else {
        if (AMediaCodec_queueInputBuffer(codec, (size_t)index, 0, 0, 0,
                                         AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) != AMEDIA_OK)
            s->errors++;
        s->input_done = 1;
    }
}

static void on_output(AMediaCodec *codec, void *user, int32_t index, AMediaCodecBufferInfo *info) {
    struct async_state *s = user;
    if (pthread_self() != s->main_thread) s->other_thread = 1;
    if (info->flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) {
        AMediaCodec_releaseOutputBuffer(codec, (size_t)index, false);
        s->done = 1;
        return;
    }
    size_t size = 0;
    uint8_t *pixels = AMediaCodec_getOutputBuffer(codec, (size_t)index, &size);
    if (!pixels || s->width != W || s->height != H) {
        s->errors++;
        return;
    }
    if (s->frames < FRAMES) s->numbers[s->frames] = picture_number(pixels, s->width, 1);
    s->frames++;
    AMediaCodec_releaseOutputBuffer(codec, (size_t)index, false);
}

static void on_format(AMediaCodec *codec, void *user, AMediaFormat *format) {
    (void)codec;
    struct async_state *s = user;
    if (pthread_self() != s->main_thread) s->other_thread = 1;
    AMediaFormat_getInt32(format, "width", &s->width);
    AMediaFormat_getInt32(format, "height", &s->height);
    s->format_seen = 1;
    AMediaFormat_delete(format);
}

static void on_error(AMediaCodec *codec, void *user, media_status_t error, const char *detail) {
    (void)codec;
    (void)error;
    (void)detail;
    struct async_state *s = user;
    s->errors++;
}

static void asynchronous(const char *path) {
    AMediaExtractor *ex = open_film(path);
    AMediaFormat *track = NULL;
    int index = find_track(ex, "video/", &track);
    check(index >= 0, "no video track");
    check(AMediaExtractor_selectTrack(ex, (size_t)index) == AMEDIA_OK, "select track");
    const char *mime = NULL;
    check(AMediaFormat_getString(track, "mime", &mime) && mime, "no mime");
    char mime_copy[64];
    snprintf(mime_copy, sizeof mime_copy, "%s", mime);
    AMediaCodec *codec = AMediaCodec_createDecoderByType(mime_copy);
    check(codec != NULL, "no decoder for %s", mime_copy);
    check(AMediaCodec_configure(codec, track, NULL, NULL, 0) == AMEDIA_OK, "configure");
    AMediaFormat_delete(track);
    struct async_state state;
    memset(&state, 0, sizeof state);
    state.ex = ex;
    state.main_thread = pthread_self();
    AMediaCodecOnAsyncNotifyCallback callback = {on_input, on_output, on_format, on_error};
    check(AMediaCodec_setAsyncNotifyCallback(codec, callback, &state) == AMEDIA_OK, "set callback");
    check(AMediaCodec_start(codec) == AMEDIA_OK, "start");
    for (int i = 0; i < 500 && !state.done; i++) usleep(10000);
    check(state.done, "no end of stream: %d frames, %d errors", state.frames, state.errors);
    check(state.errors == 0, "%d errors", state.errors);
    check(state.format_seen, "no format callback");
    check(state.other_thread, "callbacks came on the caller's thread");
    check_numbers(state.numbers, state.frames);
    AMediaCodec_delete(codec);
    AMediaExtractor_delete(ex);
    printf("async %d\n", state.frames);
}

// Decodes the film's sound track to memory and checks it is the 440 Hz tone.
static void audio(const char *path) {
    AMediaExtractor *ex = open_film(path);
    AMediaFormat *track = NULL;
    int index = find_track(ex, "audio/", &track);
    check(index >= 0, "no audio track");
    check(AMediaExtractor_selectTrack(ex, (size_t)index) == AMEDIA_OK, "select track");
    const char *mime = NULL;
    check(AMediaFormat_getString(track, "mime", &mime) && mime, "no mime");
    char mime_copy[64];
    snprintf(mime_copy, sizeof mime_copy, "%s", mime);
    AMediaCodec *codec = AMediaCodec_createDecoderByType(mime_copy);
    check(codec != NULL, "no decoder for %s", mime_copy);
    check(AMediaCodec_configure(codec, track, NULL, NULL, 0) == AMEDIA_OK, "configure");
    AMediaFormat_delete(track);
    check(AMediaCodec_start(codec) == AMEDIA_OK, "start");
    int input_done = 0, output_done = 0, rate = 0, channels = 0;
    long long bytes = 0, squares = 0, samples = 0;
    for (int rounds = 0; rounds < 10000 && !output_done; rounds++) {
        if (!input_done) {
            ssize_t in = AMediaCodec_dequeueInputBuffer(codec, 10000);
            if (in >= 0) {
                size_t cap = 0;
                uint8_t *buffer = AMediaCodec_getInputBuffer(codec, (size_t)in, &cap);
                check(buffer != NULL, "no input buffer");
                if (AMediaExtractor_advance(ex)) {
                    size_t size = AMediaExtractor_getSampleSize(ex);
                    ssize_t read = AMediaExtractor_readSampleData(ex, buffer, cap);
                    check(read == (ssize_t)size, "read %zd of %zu", read, size);
                    int64_t time = AMediaExtractor_getSampleTime(ex);
                    check(AMediaCodec_queueInputBuffer(codec, (size_t)in, 0, size, (uint64_t)time, 0) ==
                              AMEDIA_OK,
                          "queue input");
                } else {
                    check(AMediaCodec_queueInputBuffer(codec, (size_t)in, 0, 0, 0,
                                                       AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) == AMEDIA_OK,
                          "queue end");
                    input_done = 1;
                }
            }
        }
        for (;;) {
            AMediaCodecBufferInfo info;
            ssize_t out = AMediaCodec_dequeueOutputBuffer(codec, &info, 0);
            if (out == AMEDIACODEC_INFO_TRY_AGAIN_LATER) break;
            if (out == AMEDIACODEC_INFO_OUTPUT_BUFFERS_CHANGED) continue;
            if (out == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED) {
                AMediaFormat *format = AMediaCodec_getOutputFormat(codec);
                check(format != NULL, "no output format");
                check(AMediaFormat_getInt32(format, "sample-rate", &rate), "no rate");
                check(AMediaFormat_getInt32(format, "channel-count", &channels), "no channels");
                AMediaFormat_delete(format);
                continue;
            }
            check(out >= 0, "dequeue output %zd", out);
            if (info.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) {
                AMediaCodec_releaseOutputBuffer(codec, (size_t)out, false);
                output_done = 1;
                break;
            }
            size_t size = 0;
            uint8_t *pcm = AMediaCodec_getOutputBuffer(codec, (size_t)out, &size);
            check(pcm != NULL, "no output buffer");
            bytes += (long long)size;
            for (size_t i = 0; i + 1 < size; i += 2) {
                int16_t v = (int16_t)(pcm[i] | pcm[i + 1] << 8);
                squares += (long long)v * v;
                samples++;
            }
            AMediaCodec_releaseOutputBuffer(codec, (size_t)out, false);
        }
    }
    check(output_done, "no end of stream");
    check(rate == 44100 && channels == 2, "rate %d channels %d", rate, channels);
    check(samples > 0 && bytes > 0, "no sound");
    long long rms = 0;
    if (samples > 0) {
        long long mean = squares / samples;
        while ((rms + 1) * (rms + 1) <= mean) rms++;
    }
    check(rms > 1000, "rms %lld", rms);
    AMediaCodec_delete(codec);
    AMediaExtractor_delete(ex);
    printf("audio %lld %d %d %lld\n", bytes, rate, channels, rms);
}

static void format_checks(void) {
    AMediaFormat *format = AMediaFormat_new();
    check(format != NULL, "no format");
    AMediaFormat_setInt32(format, "width", 160);
    AMediaFormat_setInt64(format, "durationUs", 1234567890123LL);
    AMediaFormat_setFloat(format, "frame-rate", 10.5f);
    AMediaFormat_setDouble(format, "double", 2.5);
    AMediaFormat_setString(format, "mime", "video/avc");
    const uint8_t csd[4] = {1, 2, 3, 4};
    AMediaFormat_setBuffer(format, "csd-0", csd, 4);
    AMediaFormat_setRect(format, "crop", 0, 0, 159, 119);
    AMediaFormat_setSize(format, "size", 42);
    int32_t i32 = 0, left = 0, top = 0, right = 0, bottom = 0;
    int64_t i64 = 0;
    float fl = 0;
    double d = 0;
    const char *text = NULL;
    void *data = NULL;
    size_t size = 0, sz = 0;
    check(AMediaFormat_getInt32(format, "width", &i32) && i32 == 160, "int32");
    check(AMediaFormat_getInt64(format, "durationUs", &i64) && i64 == 1234567890123LL, "int64");
    check(AMediaFormat_getFloat(format, "frame-rate", &fl) && fl == 10.5f, "float");
    check(AMediaFormat_getDouble(format, "double", &d) && d == 2.5, "double");
    check(AMediaFormat_getString(format, "mime", &text) && strcmp(text, "video/avc") == 0, "string");
    check(AMediaFormat_getBuffer(format, "csd-0", &data, &size) && size == 4 &&
              memcmp(data, csd, 4) == 0,
          "buffer");
    check(AMediaFormat_getRect(format, "crop", &left, &top, &right, &bottom) && right == 159 &&
              bottom == 119,
          "rect");
    check(AMediaFormat_getSize(format, "size", &sz) && sz == 42, "size");
    check(!AMediaFormat_getInt32(format, "mime", &i32), "wrong kind gave a value");
    AMediaFormat *copy = AMediaFormat_copy(format);
    check(copy != NULL, "copy");
    check(AMediaFormat_getInt32(copy, "width", &i32) && i32 == 160, "copy width");
    AMediaFormat_setInt32(copy, "width", 320);
    check(AMediaFormat_getInt32(format, "width", &i32) && i32 == 160, "copy shares");
    char *printed = AMediaFormat_toString(format);
    check(printed != NULL && strstr(printed, "width=160") && strstr(printed, "mime=video/avc"),
          "toString: %s", printed ? printed : "(null)");
    free(printed);
    AMediaFormat_delete(copy);
    AMediaFormat_delete(format);
    check(!AMediaFormat_getInt32(format, "width", &i32), "freed format gave a value");
    AMediaFormat *wrong = (AMediaFormat *)(uintptr_t)0x12345678;
    check(!AMediaFormat_getInt32(wrong, "width", &i32), "wrong handle gave a value");
    AMediaExtractor *bad = (AMediaExtractor *)(uintptr_t)0x12345678;
    check(AMediaExtractor_setDataSource(bad, "/none") == AMEDIA_ERROR_INVALID_OBJECT, "bad extractor");
    printf("format ok\n");
}

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    __android_log_set_logger(__android_log_stderr_logger);
    const char *what = argc > 1 ? argv[1] : "";
    const char *path = argc > 2 ? argv[2] : "";
    if (strcmp(what, "memory") == 0) memory(path);
    else if (strcmp(what, "surface") == 0) surface(path);
    else if (strcmp(what, "async") == 0) asynchronous(path);
    else if (strcmp(what, "audio") == 0) audio(path);
    else if (strcmp(what, "format") == 0) format_checks();
    else return 2;
    fflush(NULL);
    _exit(0);
}
