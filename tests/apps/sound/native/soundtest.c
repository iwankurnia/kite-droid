/* The sound test app's native side: a 440 Hz tone through AAudio and through OpenSL ES (docs/sound.md).
 * The headers of the NDK are not here: the few types and functions used are declared by hand.
 */
#include "bionic.h"
#include "jni.h"

#include <stdint.h>

extern float sinf(float value);
extern void *malloc(size_t size);

// ---- AAudio ----

typedef int32_t aaudio_result_t;
typedef struct AAudioStream AAudioStream;
typedef struct AAudioStreamBuilder AAudioStreamBuilder;
typedef int32_t (*data_callback_t)(AAudioStream *stream, void *user, void *data, int32_t frames);

extern aaudio_result_t AAudio_createStreamBuilder(AAudioStreamBuilder **builder);
extern aaudio_result_t AAudioStreamBuilder_delete(AAudioStreamBuilder *builder);
extern void AAudioStreamBuilder_setSampleRate(AAudioStreamBuilder *builder, int32_t rate);
extern void AAudioStreamBuilder_setChannelCount(AAudioStreamBuilder *builder, int32_t count);
extern void AAudioStreamBuilder_setFormat(AAudioStreamBuilder *builder, int32_t format);
extern void AAudioStreamBuilder_setDataCallback(AAudioStreamBuilder *builder, data_callback_t callback,
                                                void *user);
extern aaudio_result_t AAudioStreamBuilder_openStream(AAudioStreamBuilder *builder, AAudioStream **out);
extern aaudio_result_t AAudioStream_requestStart(AAudioStream *stream);
extern aaudio_result_t AAudioStream_requestStop(AAudioStream *stream);
extern aaudio_result_t AAudioStream_close(AAudioStream *stream);
extern int32_t AAudioStream_getState(AAudioStream *stream);
extern aaudio_result_t AAudioStream_waitForStateChange(AAudioStream *stream, int32_t input,
                                                       int32_t *next, int64_t timeout);
extern int64_t AAudioStream_getFramesWritten(AAudioStream *stream);

enum {
    AAUDIO_OK = 0,
    AAUDIO_FORMAT_PCM_I16 = 1,
    AAUDIO_STREAM_STATE_STARTED = 4,
    AAUDIO_STREAM_STATE_STOPPED = 10,
    AAUDIO_CALLBACK_RESULT_CONTINUE = 0,
    AAUDIO_CALLBACK_RESULT_STOP = 1,
};

struct tone {
    int32_t rate;
    int32_t hz;
    int64_t frame;
    int64_t frames;
};

static int32_t fill(struct tone *t, int16_t *out, int32_t frames) {
    int32_t i;
    for (i = 0; i < frames; i++) {
        float value = sinf(6.28318530718f * (float)t->hz * (float)t->frame / (float)t->rate);
        int16_t sample = (int16_t)(12000.0f * value);
        out[i * 2] = sample;
        out[i * 2 + 1] = sample;
        t->frame++;
    }
    return t->frame >= t->frames ? AAUDIO_CALLBACK_RESULT_STOP : AAUDIO_CALLBACK_RESULT_CONTINUE;
}

static int32_t aaudio_fill(AAudioStream *stream, void *user, void *data, int32_t frames) {
    (void)stream;
    return fill(user, data, frames);
}

extern void AAudioStreamBuilder_setDirection(AAudioStreamBuilder *builder, int32_t direction);
extern int32_t AAudioStream_read(AAudioStream *stream, void *data, int32_t frames, int64_t timeout);

KD_EXPORT jint Java_org_kitedroid_sound_Native_aaudioRecord(kd_jni env, jclass self, jobject into) {
    static int16_t heard[48000];  // one recording at a time
    AAudioStreamBuilder *builder = 0;
    AAudioStream *stream = 0;
    int32_t got = 0;
    (void)self;
    AAudio_createStreamBuilder(&builder);
    AAudioStreamBuilder_setDirection(builder, 1);
    AAudioStreamBuilder_setSampleRate(builder, 48000);
    AAudioStreamBuilder_setChannelCount(builder, 1);
    AAudioStreamBuilder_setFormat(builder, AAUDIO_FORMAT_PCM_I16);
    if (AAudioStreamBuilder_openStream(builder, &stream) != AAUDIO_OK) return -1;
    AAudioStreamBuilder_delete(builder);
    AAudioStream_requestStart(stream);
    // The microphone is opened after the recording starts.
    AAudioStream_read(stream, heard, 24000, 1000000000);
    while (got < 48000) {
        int32_t took = AAudioStream_read(stream, heard + got, 48000 - got, 1000000000);
        if (took <= 0) break;
        got += took;
    }
    AAudioStream_requestStop(stream);
    AAudioStream_close(stream);
    KD_JNI(env, JNI_SET_SHORT_ARRAY_REGION, void, jobject, jsize, jsize, const jshort *)
    (env, into, 0, got, heard);
    return got;
}

KD_EXPORT jint Java_org_kitedroid_sound_Native_aaudioTone(kd_jni env, jclass self, jint rate, jint hz,
                                                         jint seconds) {
    AAudioStreamBuilder *builder = 0;
    AAudioStream *stream = 0;
    struct tone tone;
    int32_t state = 0;
    (void)env;
    (void)self;
    if (AAudio_createStreamBuilder(&builder) != AAUDIO_OK) return -1;
    tone.rate = rate;
    tone.hz = hz;
    tone.frame = 0;
    tone.frames = (int64_t)rate * seconds;
    AAudioStreamBuilder_setSampleRate(builder, rate);
    AAudioStreamBuilder_setChannelCount(builder, 2);
    AAudioStreamBuilder_setFormat(builder, AAUDIO_FORMAT_PCM_I16);
    AAudioStreamBuilder_setDataCallback(builder, aaudio_fill, &tone);
    if (AAudioStreamBuilder_openStream(builder, &stream) != AAUDIO_OK) {
        AAudioStreamBuilder_delete(builder);
        return -2;
    }
    AAudioStreamBuilder_delete(builder);
    if (AAudioStream_requestStart(stream) != AAUDIO_OK) {
        AAudioStream_close(stream);
        return -3;
    }
    AAudioStream_waitForStateChange(stream, AAUDIO_STREAM_STATE_STARTED, &state,
                                    (int64_t)(seconds + 5) * 1000000000ll);
    AAudioStream_requestStop(stream);
    {
        int64_t written = AAudioStream_getFramesWritten(stream);
        AAudioStream_close(stream);
        return (jint)written;
    }
}

// ---- OpenSL ES ----

typedef uint32_t SLuint32;
typedef int32_t SLint32;
typedef uint8_t SLboolean;
typedef int32_t SLresult;

struct SLObjectItf_;
typedef const struct SLObjectItf_ * const *SLObjectItf;
struct SLEngineItf_;
typedef const struct SLEngineItf_ * const *SLEngineItf;
struct SLPlayItf_;
typedef const struct SLPlayItf_ * const *SLPlayItf;
struct SLAndroidSimpleBufferQueueItf_;
typedef const struct SLAndroidSimpleBufferQueueItf_ * const *SLAndroidSimpleBufferQueueItf;

struct SLObjectItf_ {
    SLresult (*Realize)(SLObjectItf self, SLboolean async);
    SLresult (*Resume)(SLObjectItf self, SLboolean async);
    SLresult (*GetState)(SLObjectItf self, SLuint32 *state);
    SLresult (*GetInterface)(SLObjectItf self, const void *iid, void *interface);
    SLresult (*Destroy)(SLObjectItf self);
};

struct SLEngineItf_ {
    SLresult (*CreateLEDDevice)(SLEngineItf self, SLObjectItf *device, SLuint32 id, SLuint32 count,
                                const void *ids, const SLboolean *required);
    SLresult (*CreateVibraDevice)(SLEngineItf self, SLObjectItf *device, SLuint32 id, SLuint32 count,
                                  const void *ids, const SLboolean *required);
    SLresult (*CreateAudioPlayer)(SLEngineItf self, SLObjectItf *player, void *source, void *sink,
                                  SLuint32 count, const void *ids, const SLboolean *required);
    SLresult (*CreateAudioRecorder)(SLEngineItf self, SLObjectItf *recorder, void *source, void *sink,
                                    SLuint32 count, const void *ids, const SLboolean *required);
    SLresult (*CreateMidiPlayer)(SLEngineItf self, SLObjectItf *player, void *source, void *sink,
                                 SLuint32 count, const void *ids, const SLboolean *required);
    SLresult (*CreateListener)(SLEngineItf self, SLObjectItf *listener, SLuint32 count, const void *ids,
                               const SLboolean *required);
    SLresult (*Create3DGroup)(SLEngineItf self, SLObjectItf *group, SLuint32 count, const void *ids,
                              const SLboolean *required);
    SLresult (*CreateOutputMix)(SLEngineItf self, SLObjectItf *mix, SLuint32 count, const void *ids,
                                const SLboolean *required);
    SLresult (*CreateMetadataExtractor)(SLEngineItf self, SLObjectItf *extractor, SLuint32 count,
                                        const void *ids, const SLboolean *required);
    SLresult (*CreateExtensionObject)(SLEngineItf self, SLObjectItf *object, void *id, SLuint32 count,
                                      const void *ids, const SLboolean *required);
    SLresult (*QueryNumSupportedInterfaces)(SLEngineItf self, SLuint32 *count);
    SLresult (*QuerySupportedInterfaces)(SLEngineItf self, SLuint32 index, void **iid);
    SLresult (*QueryNumSupportedExtensions)(SLEngineItf self, SLuint32 *count);
    SLresult (*QuerySupportedExtension)(SLEngineItf self, SLuint32 index, char *name, SLint32 *size);
    SLresult (*IsExtensionSupported)(SLEngineItf self, const char *name, SLboolean *supported);
};

struct SLPlayItf_ {
    SLresult (*SetPlayState)(SLPlayItf self, SLuint32 state);
    SLresult (*GetPlayState)(SLPlayItf self, SLuint32 *state);
    SLresult (*GetDuration)(SLPlayItf self, SLuint32 *duration);
    SLresult (*GetPosition)(SLPlayItf self, SLuint32 *position);
    SLresult (*RegisterCallback)(SLPlayItf self, void (*callback)(void *, void *), void *context);
    SLresult (*SetCallbackEventsMask)(SLPlayItf self, SLuint32 events);
    SLresult (*GetCallbackEventsMask)(SLPlayItf self, SLuint32 *events);
    SLresult (*SetMarkerPosition)(SLPlayItf self, SLuint32 position);
    SLresult (*ClearMarkerPosition)(SLPlayItf self);
    SLresult (*GetMarkerPosition)(SLPlayItf self, SLuint32 *position);
    SLresult (*SetPositionUpdatePeriod)(SLPlayItf self, SLuint32 period);
    SLresult (*GetPositionUpdatePeriod)(SLPlayItf self, SLuint32 *period);
};

struct SLAndroidSimpleBufferQueueItf_ {
    SLresult (*Enqueue)(SLAndroidSimpleBufferQueueItf self, const void *buffer, SLuint32 size);
    SLresult (*Clear)(SLAndroidSimpleBufferQueueItf self);
    SLresult (*GetState)(SLAndroidSimpleBufferQueueItf self, void *state);
    SLresult (*RegisterCallback)(SLAndroidSimpleBufferQueueItf self, void (*callback)(void *, void *),
                                 void *context);
};

extern SLresult slCreateEngine(SLObjectItf *engine, SLuint32 options, const void *option_list,
                               SLuint32 count, const void *ids, const SLboolean *required);
extern const void *const SL_IID_ENGINE;
extern const void *const SL_IID_PLAY;
extern const void *const SL_IID_ANDROIDSIMPLEBUFFERQUEUE;

typedef struct {
    SLuint32 locatorType;
    SLuint32 numBuffers;
} locator_queue;

typedef struct {
    SLuint32 formatType;
    SLuint32 numChannels;
    SLuint32 samplesPerSec;
    SLuint32 bitsPerSample;
    SLuint32 containerSize;
    SLuint32 channelMask;
    SLuint32 endianness;
} format_pcm;

typedef struct {
    void *pLocator;
    void *pFormat;
} data_source;

typedef struct {
    void *pLocator;
    void *pFormat;
} data_sink;

typedef struct {
    SLuint32 locatorType;
    void *outputMix;
} locator_mix;

enum {
    SL_RESULT_SUCCESS = 0,
    SL_BOOLEAN_FALSE = 0,
    SL_BOOLEAN_TRUE = 1,
    SL_PLAYSTATE_STOPPED = 1,
    SL_PLAYSTATE_PLAYING = 3,
    SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE = 0x800007BD,
    SL_DATALOCATOR_OUTPUTMIX = 0,
    SL_DATAFORMAT_PCM = 2,
    SL_BYTEORDER_LITTLEENDIAN = 2,
    SL_SPEAKER_FRONT_LEFT = 0x1,
    SL_SPEAKER_FRONT_RIGHT = 0x2,
};

struct opensl_tone {
    int16_t *buffers[2];
    SLuint32 frames;
    SLuint32 bytes;
    int32_t rate;
    int32_t hz;
    int64_t played;
    int64_t total;
    int32_t next;
    SLAndroidSimpleBufferQueueItf queue;
};

static void opensl_filled(void *itf, void *context) {
    struct opensl_tone *t = context;
    (void)itf;
    if (t->played >= t->total) return;
    t->played += t->frames;
    (*t->queue)->Enqueue(t->queue, t->buffers[t->next], t->bytes);
    t->next = 1 - t->next;
}

KD_EXPORT jint Java_org_kitedroid_sound_Native_openslTone(kd_jni env, jclass self, jint rate, jint hz,
                                                         jint seconds) {
    SLObjectItf engine = 0, mix = 0, player = 0;
    SLEngineItf engine_itf = 0;
    SLPlayItf play = 0;
    SLAndroidSimpleBufferQueueItf queue = 0;
    struct opensl_tone tone;
    locator_queue locator;
    format_pcm format;
    locator_mix mix_locator;
    data_source source;
    data_sink sink;
    int32_t i;
    (void)env;
    (void)self;
    if (slCreateEngine(&engine, 0, 0, 0, 0, 0) != SL_RESULT_SUCCESS) return -1;
    if ((*engine)->Realize(engine, SL_BOOLEAN_FALSE) != SL_RESULT_SUCCESS) return -2;
    if ((*engine)->GetInterface(engine, SL_IID_ENGINE, &engine_itf) != SL_RESULT_SUCCESS) return -3;
    if ((*engine_itf)->CreateOutputMix(engine_itf, &mix, 0, 0, 0) != SL_RESULT_SUCCESS) return -4;
    if ((*mix)->Realize(mix, SL_BOOLEAN_FALSE) != SL_RESULT_SUCCESS) return -5;
    tone.frames = (SLuint32)(rate / 10);
    tone.bytes = tone.frames * 4;
    tone.rate = rate;
    tone.hz = hz;
    tone.played = 0;
    tone.total = (int64_t)rate * seconds;
    tone.next = 0;
    for (i = 0; i < 2; i++) {
        SLuint32 f;
        tone.buffers[i] = malloc(tone.bytes);
        for (f = 0; f < tone.frames; f++) {
            int64_t at = (int64_t)i * tone.frames + f;
            float value = sinf(6.28318530718f * (float)hz * (float)at / (float)rate);
            int16_t sample = (int16_t)(12000.0f * value);
            tone.buffers[i][f * 2] = sample;
            tone.buffers[i][f * 2 + 1] = sample;
        }
    }
    locator.locatorType = SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE;
    locator.numBuffers = 2;
    format.formatType = SL_DATAFORMAT_PCM;
    format.numChannels = 2;
    format.samplesPerSec = (SLuint32)rate * 1000;
    format.bitsPerSample = 16;
    format.containerSize = 16;
    format.channelMask = SL_SPEAKER_FRONT_LEFT | SL_SPEAKER_FRONT_RIGHT;
    format.endianness = SL_BYTEORDER_LITTLEENDIAN;
    source.pLocator = &locator;
    source.pFormat = &format;
    mix_locator.locatorType = SL_DATALOCATOR_OUTPUTMIX;
    mix_locator.outputMix = (void *)mix;
    sink.pLocator = &mix_locator;
    sink.pFormat = 0;
    if ((*engine_itf)->CreateAudioPlayer(engine_itf, &player, &source, &sink, 0, 0, 0) != SL_RESULT_SUCCESS) {
        return -6;
    }
    if ((*player)->Realize(player, SL_BOOLEAN_FALSE) != SL_RESULT_SUCCESS) return -7;
    if ((*player)->GetInterface(player, SL_IID_PLAY, &play) != SL_RESULT_SUCCESS) return -8;
    if ((*player)->GetInterface(player, SL_IID_ANDROIDSIMPLEBUFFERQUEUE, &queue) != SL_RESULT_SUCCESS) {
        return -9;
    }
    tone.queue = queue;
    (*queue)->RegisterCallback(queue, opensl_filled, &tone);
    (*play)->SetPlayState(play, SL_PLAYSTATE_PLAYING);
    (*queue)->Enqueue(queue, tone.buffers[0], tone.bytes);
    (*queue)->Enqueue(queue, tone.buffers[1], tone.bytes);
    tone.played = 0;
    {
        struct timespec wait = {seconds + 1, 0};
        nanosleep(&wait, 0);
    }
    (*play)->SetPlayState(play, SL_PLAYSTATE_STOPPED);
    (*player)->Destroy(player);
    (*mix)->Destroy(mix);
    (*engine)->Destroy(engine);
    return (jint)tone.played;
}
