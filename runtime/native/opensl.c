/* OpenSL ES for apps in C and C++ (docs/sound.md): Android's libOpenSLES.so, answered by the desktop's
 * PipeWire. Many older games play their sound this way.
 *
 * The library is named libOpenSLES.so inside (its soname), so the app's own native code finds it before
 * Android's own, which would look for a sound service that is not there. A player's buffers are written to
 * the same streams AudioTrack uses (runtime/native/sound.c), on a thread of ours.
 */
#include <stdint.h>

#include "bionic.h"
#include "sound.h"

#define EXPORT KD_EXPORT

typedef uint32_t SLuint32;
typedef int32_t SLint32;
typedef uint8_t SLboolean;
typedef uint8_t SLuint8;
typedef int32_t SLresult;
typedef int16_t SLmillibel;
typedef uint32_t SLmillisecond;
typedef uint32_t SLpermille;

enum {
    SL_RESULT_SUCCESS = 0,
    SL_RESULT_PRECONDITIONS_VIOLATED = 1,
    SL_RESULT_PARAMETER_INVALID = 2,
    SL_RESULT_MEMORY_FAILURE = 3,
    SL_RESULT_RESOURCE_ERROR = 4,
    SL_RESULT_BUFFER_INSUFFICIENT = 7,
    SL_RESULT_INTERNAL_ERROR = 10,
    SL_RESULT_FEATURE_UNSUPPORTED = 12,
    SL_RESULT_CONTENT_UNSUPPORTED = 13,
};

enum {
    SL_BOOLEAN_FALSE = 0,
    SL_BOOLEAN_TRUE = 1,
    SL_OBJECT_STATE_UNREALIZED = 1,
    SL_OBJECT_STATE_REALIZED = 2,
    SL_OBJECT_STATE_SUSPENDED = 3,
    SL_PLAYSTATE_STOPPED = 1,
    SL_PLAYSTATE_PAUSED = 2,
    SL_PLAYSTATE_PLAYING = 3,
    SL_DATALOCATOR_OUTPUTMIX = 0,
    SL_DATALOCATOR_BUFFERQUEUE = 3,
    SL_DATALOCATOR_ANDROIDSIMPLEBUFFERQUEUE = 0x800007BD,
    SL_DATAFORMAT_PCM = 2,
    SL_BYTEORDER_LITTLEENDIAN = 2,
    SL_MILLIBEL_MIN = -32768,
    SL_PLAYEVENT_HEADATEND = 1,
    SL_PLAYEVENT_HEADATMARKER = 2,
    SL_PLAYEVENT_HEADATNEWPOS = 8,
    SL_PLAYEVENT_HEADMOVING = 16,
    SL_PLAYEVENT_HEADSTALLED = 32,
};

typedef struct {
    SLuint32 locatorType;
    SLuint32 numBuffers;
} SLDataLocator_AndroidSimpleBufferQueue;

typedef struct {
    SLuint32 locatorType;
    SLuint32 numBuffers;
} SLDataLocator_BufferQueue;

typedef struct {
    SLuint32 locatorType;
    void *outputMix;
} SLDataLocator_OutputMix;

typedef struct {
    SLuint32 formatType;
    SLuint32 numChannels;
    SLuint32 samplesPerSec;
    SLuint32 bitsPerSample;
    SLuint32 containerSize;
    SLuint32 channelMask;
    SLuint32 endianness;
} SLDataFormat_PCM;

typedef struct {
    void *pLocator;
    void *pFormat;
} SLDataSource;

typedef struct {
    void *pLocator;
    void *pFormat;
} SLDataSink;

typedef struct {
    SLuint32 count;
    SLuint32 index;
} SLAndroidSimpleBufferQueueState;

typedef struct {
    SLuint32 count;
    SLuint32 index;
} SLBufferQueueState;

struct SLInterfaceID_ {
    SLuint32 time_low;
    uint16_t time_mid;
    uint16_t time_hi;
    uint8_t clock[2];
    uint8_t node[6];
};

static const struct SLInterfaceID_ iid_3dcommit = {0x1, 0, 0, {0}, {1}};
static const struct SLInterfaceID_ iid_3ddoppler = {0x2, 0, 0, {0}, {2}};
static const struct SLInterfaceID_ iid_3dgrouping = {0x3, 0, 0, {0}, {3}};
static const struct SLInterfaceID_ iid_3dlocation = {0x4, 0, 0, {0}, {4}};
static const struct SLInterfaceID_ iid_3dmacroscopic = {0x5, 0, 0, {0}, {5}};
static const struct SLInterfaceID_ iid_3dsource = {0x6, 0, 0, {0}, {6}};
static const struct SLInterfaceID_ iid_aec = {0x7, 0, 0, {0}, {7}};
static const struct SLInterfaceID_ iid_agc = {0x8, 0, 0, {0}, {8}};
static const struct SLInterfaceID_ iid_bqs = {0x9, 0, 0, {0}, {9}};
static const struct SLInterfaceID_ iid_config = {0xa, 0, 0, {0}, {10}};
static const struct SLInterfaceID_ iid_effect = {0xb, 0, 0, {0}, {11}};
static const struct SLInterfaceID_ iid_effectcaps = {0xc, 0, 0, {0}, {12}};
static const struct SLInterfaceID_ iid_effectsend = {0xd, 0, 0, {0}, {13}};
static const struct SLInterfaceID_ iid_ns = {0xe, 0, 0, {0}, {14}};
static const struct SLInterfaceID_ iid_asbq = {0xf, 0, 0, {0}, {15}};
static const struct SLInterfaceID_ iid_decodercaps = {0x10, 0, 0, {0}, {16}};
static const struct SLInterfaceID_ iid_encoder = {0x11, 0, 0, {0}, {17}};
static const struct SLInterfaceID_ iid_encodercaps = {0x12, 0, 0, {0}, {18}};
static const struct SLInterfaceID_ iid_audiocaps = {0x13, 0, 0, {0}, {19}};
static const struct SLInterfaceID_ iid_bassboost = {0x14, 0, 0, {0}, {20}};
static const struct SLInterfaceID_ iid_bufferqueue = {0x15, 0, 0, {0}, {21}};
static const struct SLInterfaceID_ iid_devicevolume = {0x16, 0, 0, {0}, {22}};
static const struct SLInterfaceID_ iid_dynamic = {0x17, 0, 0, {0}, {23}};
static const struct SLInterfaceID_ iid_dynamicsource = {0x18, 0, 0, {0}, {24}};
static const struct SLInterfaceID_ iid_engine = {0x19, 0, 0, {0}, {25}};
static const struct SLInterfaceID_ iid_enginecaps = {0x1a, 0, 0, {0}, {26}};
static const struct SLInterfaceID_ iid_reverb = {0x1b, 0, 0, {0}, {27}};
static const struct SLInterfaceID_ iid_equalizer = {0x1c, 0, 0, {0}, {28}};
static const struct SLInterfaceID_ iid_led = {0x1d, 0, 0, {0}, {29}};
static const struct SLInterfaceID_ iid_metadata = {0x1e, 0, 0, {0}, {30}};
static const struct SLInterfaceID_ iid_metadatatraversal = {0x1f, 0, 0, {0}, {31}};
static const struct SLInterfaceID_ iid_midimessage = {0x20, 0, 0, {0}, {32}};
static const struct SLInterfaceID_ iid_midimutesolo = {0x21, 0, 0, {0}, {33}};
static const struct SLInterfaceID_ iid_miditempo = {0x22, 0, 0, {0}, {34}};
static const struct SLInterfaceID_ iid_miditime = {0x23, 0, 0, {0}, {35}};
static const struct SLInterfaceID_ iid_mutesolo = {0x24, 0, 0, {0}, {36}};
static const struct SLInterfaceID_ iid_null = {0x25, 0, 0, {0}, {37}};
static const struct SLInterfaceID_ iid_object = {0x26, 0, 0, {0}, {38}};
static const struct SLInterfaceID_ iid_outputmix = {0x27, 0, 0, {0}, {39}};
static const struct SLInterfaceID_ iid_pitch = {0x28, 0, 0, {0}, {40}};
static const struct SLInterfaceID_ iid_play = {0x29, 0, 0, {0}, {41}};
static const struct SLInterfaceID_ iid_playbackrate = {0x2a, 0, 0, {0}, {42}};
static const struct SLInterfaceID_ iid_prefetch = {0x2b, 0, 0, {0}, {43}};
static const struct SLInterfaceID_ iid_presetreverb = {0x2c, 0, 0, {0}, {44}};
static const struct SLInterfaceID_ iid_ratepitch = {0x2d, 0, 0, {0}, {45}};
static const struct SLInterfaceID_ iid_record = {0x2e, 0, 0, {0}, {46}};
static const struct SLInterfaceID_ iid_seek = {0x2f, 0, 0, {0}, {47}};
static const struct SLInterfaceID_ iid_threadsync = {0x30, 0, 0, {0}, {48}};
static const struct SLInterfaceID_ iid_vibra = {0x31, 0, 0, {0}, {49}};
static const struct SLInterfaceID_ iid_virtualizer = {0x32, 0, 0, {0}, {50}};
static const struct SLInterfaceID_ iid_visualization = {0x33, 0, 0, {0}, {51}};
static const struct SLInterfaceID_ iid_volume = {0x34, 0, 0, {0}, {52}};

#define IID(name, value) EXPORT const struct SLInterfaceID_ *const SL_IID_##name = &iid_##value
IID(3DCOMMIT, 3dcommit);
IID(3DDOPPLER, 3ddoppler);
IID(3DGROUPING, 3dgrouping);
IID(3DLOCATION, 3dlocation);
IID(3DMACROSCOPIC, 3dmacroscopic);
IID(3DSOURCE, 3dsource);
IID(ANDROIDACOUSTICECHOCANCELLATION, aec);
IID(ANDROIDAUTOMATICGAINCONTROL, agc);
IID(ANDROIDBUFFERQUEUESOURCE, bqs);
IID(ANDROIDCONFIGURATION, config);
IID(ANDROIDEFFECT, effect);
IID(ANDROIDEFFECTCAPABILITIES, effectcaps);
IID(ANDROIDEFFECTSEND, effectsend);
IID(ANDROIDNOISESUPPRESSION, ns);
IID(ANDROIDSIMPLEBUFFERQUEUE, asbq);
IID(AUDIODECODERCAPABILITIES, decodercaps);
IID(AUDIOENCODER, encoder);
IID(AUDIOENCODERCAPABILITIES, encodercaps);
IID(AUDIOIODEVICECAPABILITIES, audiocaps);
IID(BASSBOOST, bassboost);
IID(BUFFERQUEUE, bufferqueue);
IID(DEVICEVOLUME, devicevolume);
IID(DYNAMICINTERFACEMANAGEMENT, dynamic);
IID(DYNAMICSOURCE, dynamicsource);
IID(EFFECTSEND, effectsend);
IID(ENGINE, engine);
IID(ENGINECAPABILITIES, enginecaps);
IID(ENVIRONMENTALREVERB, reverb);
IID(EQUALIZER, equalizer);
IID(LED, led);
IID(METADATAEXTRACTION, metadata);
IID(METADATATRAVERSAL, metadatatraversal);
IID(MIDIMESSAGE, midimessage);
IID(MIDIMUTESOLO, midimutesolo);
IID(MIDITEMPO, miditempo);
IID(MIDITIME, miditime);
IID(MUTESOLO, mutesolo);
IID(NULL, null);
IID(OBJECT, object);
IID(OUTPUTMIX, outputmix);
IID(PITCH, pitch);
IID(PLAY, play);
IID(PLAYBACKRATE, playbackrate);
IID(PREFETCHSTATUS, prefetch);
IID(PRESETREVERB, presetreverb);
IID(RATEPITCH, ratepitch);
IID(RECORD, record);
IID(SEEK, seek);
IID(THREADSYNC, threadsync);
IID(VIBRA, vibra);
IID(VIRTUALIZER, virtualizer);
IID(VISUALIZATION, visualization);
IID(VOLUME, volume);

typedef const struct SLObjectItf_ *SLObjectItf;
typedef const struct SLEngineItf_ *SLEngineItf;
typedef const struct SLPlayItf_ *SLPlayItf;
typedef const struct SLBufferQueueItf_ *SLBufferQueueItf;
typedef const struct SLAndroidSimpleBufferQueueItf_ *SLAndroidSimpleBufferQueueItf;
typedef const struct SLVolumeItf_ *SLVolumeItf;
typedef const struct SLOutputMixItf_ *SLOutputMixItf;
typedef const struct SLAndroidConfigurationItf_ *SLAndroidConfigurationItf;
typedef const struct SLMuteSoloItf_ *SLMuteSoloItf;
typedef const struct SLPlaybackRateItf_ *SLPlaybackRateItf;
typedef const struct SLSeekItf_ *SLSeekItf;
typedef const struct SLPrefetchStatusItf_ *SLPrefetchStatusItf;
typedef const struct SLEffectSendItf_ *SLEffectSendItf;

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
    SLresult (*CreateAudioPlayer)(SLEngineItf self, SLObjectItf *player, SLDataSource *source,
                                  SLDataSink *sink, SLuint32 count, const void *ids,
                                  const SLboolean *required);
    SLresult (*CreateAudioRecorder)(SLEngineItf self, SLObjectItf *recorder, SLDataSource *source,
                                    SLDataSink *sink, SLuint32 count, const void *ids,
                                    const SLboolean *required);
    SLresult (*CreateMidiPlayer)(SLEngineItf self, SLObjectItf *player, SLDataSource *source,
                                 SLDataSink *sink, SLuint32 count, const void *ids,
                                 const SLboolean *required);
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
    SLresult (*GetDuration)(SLPlayItf self, SLmillisecond *duration);
    SLresult (*GetPosition)(SLPlayItf self, SLmillisecond *position);
    SLresult (*RegisterCallback)(SLPlayItf self, void (*callback)(void *, void *), void *context);
    SLresult (*SetCallbackEventsMask)(SLPlayItf self, SLuint32 events);
    SLresult (*GetCallbackEventsMask)(SLPlayItf self, SLuint32 *events);
    SLresult (*SetMarkerPosition)(SLPlayItf self, SLmillisecond position);
    SLresult (*ClearMarkerPosition)(SLPlayItf self);
    SLresult (*GetMarkerPosition)(SLPlayItf self, SLmillisecond *position);
    SLresult (*SetPositionUpdatePeriod)(SLPlayItf self, SLmillisecond period);
    SLresult (*GetPositionUpdatePeriod)(SLPlayItf self, SLmillisecond *period);
};

struct SLBufferQueueItf_ {
    SLresult (*Enqueue)(SLBufferQueueItf self, const void *buffer, SLuint32 size);
    SLresult (*Clear)(SLBufferQueueItf self);
    SLresult (*GetState)(SLBufferQueueItf self, SLBufferQueueState *state);
    SLresult (*RegisterCallback)(SLBufferQueueItf self, void (*callback)(void *, void *), void *context);
};

struct SLAndroidSimpleBufferQueueItf_ {
    SLresult (*Enqueue)(SLAndroidSimpleBufferQueueItf self, const void *buffer, SLuint32 size);
    SLresult (*Clear)(SLAndroidSimpleBufferQueueItf self);
    SLresult (*GetState)(SLAndroidSimpleBufferQueueItf self, SLAndroidSimpleBufferQueueState *state);
    SLresult (*RegisterCallback)(SLAndroidSimpleBufferQueueItf self, void (*callback)(void *, void *),
                                 void *context);
};

struct SLVolumeItf_ {
    SLresult (*SetVolumeLevel)(SLVolumeItf self, SLmillibel level);
    SLresult (*GetVolumeLevel)(SLVolumeItf self, SLmillibel *level);
    SLresult (*GetMaxVolumeLevel)(SLVolumeItf self, SLmillibel *level);
    SLresult (*SetMute)(SLVolumeItf self, SLboolean mute);
    SLresult (*GetMute)(SLVolumeItf self, SLboolean *mute);
    SLresult (*EnableStereoPosition)(SLVolumeItf self, SLboolean enable);
    SLresult (*IsEnabledStereoPosition)(SLVolumeItf self, SLboolean *enable);
    SLresult (*SetStereoPosition)(SLVolumeItf self, SLpermille position);
    SLresult (*GetStereoPosition)(SLVolumeItf self, SLpermille *position);
};

struct SLOutputMixItf_ {
    SLresult (*GetDestinationOutputDeviceIDs)(SLOutputMixItf self, SLint32 *count, SLuint32 *ids);
    SLresult (*RegisterDeviceChangeCallback)(SLOutputMixItf self, void (*callback)(void *, void *),
                                             void *context);
    SLresult (*ReRoute)(SLOutputMixItf self, SLint32 count, SLuint32 *ids);
};

struct SLAndroidConfigurationItf_ {
    SLresult (*SetConfiguration)(SLAndroidConfigurationItf self, const char *key, const void *value,
                                 SLuint32 size);
    SLresult (*GetConfiguration)(SLAndroidConfigurationItf self, const char *key, SLuint32 *size,
                                 void *value);
    SLresult (*AcquireJavaProxy)(SLAndroidConfigurationItf self, SLuint32 type);
    SLresult (*ReleaseJavaProxy)(SLAndroidConfigurationItf self, SLuint32 type);
    SLresult (*GetNativeInterface)(SLAndroidConfigurationItf self, void **interface);
    SLresult (*GetAudioStreamType)(SLAndroidConfigurationItf self, SLuint32 *type);
    SLresult (*SetAudioStreamType)(SLAndroidConfigurationItf self, SLuint32 type);
};

struct SLMuteSoloItf_ {
    SLresult (*SetChannelMute)(SLMuteSoloItf self, SLuint8 channel, SLboolean mute);
    SLresult (*GetChannelMute)(SLMuteSoloItf self, SLuint8 channel, SLboolean *mute);
    SLresult (*SetChannelSolo)(SLMuteSoloItf self, SLuint8 channel, SLboolean solo);
    SLresult (*GetChannelSolo)(SLMuteSoloItf self, SLuint8 channel, SLboolean *solo);
    SLresult (*GetNumChannels)(SLMuteSoloItf self, SLuint8 *channels);
};

struct SLPlaybackRateItf_ {
    SLresult (*SetRate)(SLPlaybackRateItf self, SLpermille rate);
    SLresult (*GetRate)(SLPlaybackRateItf self, SLpermille *rate);
    SLresult (*SetRateRange)(SLPlaybackRateItf self, SLpermille min, SLpermille max);
    SLresult (*SetAudioMode)(SLPlaybackRateItf self, SLuint32 mode);
    SLresult (*GetAudioMode)(SLPlaybackRateItf self, SLuint32 *mode);
};

struct SLSeekItf_ {
    SLresult (*SetPosition)(SLSeekItf self, SLmillisecond position, SLboolean seek);
    SLresult (*SetLoop)(SLSeekItf self, SLboolean loop, SLmillisecond start, SLmillisecond end);
    SLresult (*GetLoop)(SLSeekItf self, SLboolean *loop, SLmillisecond *start, SLmillisecond *end);
    SLresult (*GetPosition)(SLSeekItf self, SLmillisecond *position);
};

struct SLPrefetchStatusItf_ {
    SLresult (*GetPrefetchStatus)(SLPrefetchStatusItf self, SLuint32 *status);
    SLresult (*GetFillLevel)(SLPrefetchStatusItf self, SLuint32 *level);
    SLresult (*RegisterCallback)(SLPrefetchStatusItf self, void (*callback)(void *, void *),
                                 void *context);
    SLresult (*SetCallbackEventsMask)(SLPrefetchStatusItf self, SLuint32 events);
    SLresult (*GetCallbackEventsMask)(SLPrefetchStatusItf self, SLuint32 *events);
    SLresult (*SetFillUpdatePeriod)(SLPrefetchStatusItf self, SLuint32 period);
};

struct SLEffectSendItf_ {
    SLresult (*EnableEffectSend)(SLEffectSendItf self, const void *effect, SLboolean enable,
                                 SLmillibel level);
    SLresult (*IsEnabled)(SLEffectSendItf self, const void *effect, SLboolean *enabled,
                          SLmillibel *level);
};

static const struct SLPlayItf_ play_vtable;
static const struct SLAndroidSimpleBufferQueueItf_ queue_vtable;
static const struct SLVolumeItf_ volume_vtable;
static const struct SLAndroidConfigurationItf_ config_vtable;
static const struct SLMuteSoloItf_ mutesolo_vtable;
static const struct SLPlaybackRateItf_ rate_vtable;
static const struct SLSeekItf_ seek_vtable;
static const struct SLPrefetchStatusItf_ prefetch_vtable;
static const struct SLEffectSendItf_ effectsend_vtable;
static const struct SLOutputMixItf_ mix_itf_vtable;
static const struct SLObjectItf_ mix_vtable;
static const struct SLObjectItf_ player_vtable;

#define MAX_ENTRIES 64

struct entry {
    const void *data;
    SLuint32 size;
};

struct engine;
struct mix;
struct player;

struct engine_itf {
    const struct SLEngineItf_ *vtable;
    struct engine *engine;
};

struct engine {
    const struct SLObjectItf_ *vtable;
    SLuint32 state;
    struct engine_itf itf;
};

struct mix_itf {
    const struct SLOutputMixItf_ *vtable;
    struct mix *mix;
};

struct mix {
    const struct SLObjectItf_ *vtable;
    SLuint32 state;
    struct mix_itf itf;
};

struct play_itf {
    const struct SLPlayItf_ *vtable;
    struct player *player;
};

struct queue_itf {
    const struct SLAndroidSimpleBufferQueueItf_ *vtable;
    struct player *player;
};

struct volume_itf {
    const struct SLVolumeItf_ *vtable;
    struct player *player;
};

struct config_itf {
    const struct SLAndroidConfigurationItf_ *vtable;
    struct player *player;
};

struct mutesolo_itf {
    const struct SLMuteSoloItf_ *vtable;
    struct player *player;
};

struct rate_itf {
    const struct SLPlaybackRateItf_ *vtable;
    struct player *player;
};

struct seek_itf {
    const struct SLSeekItf_ *vtable;
    struct player *player;
};

struct prefetch_itf {
    const struct SLPrefetchStatusItf_ *vtable;
    struct player *player;
};

struct effectsend_itf {
    const struct SLEffectSendItf_ *vtable;
    struct player *player;
};

struct player {
    const struct SLObjectItf_ *vtable;
    SLuint32 state;
    struct play_itf play;
    struct queue_itf queue;
    struct volume_itf volume;
    struct config_itf config;
    struct mutesolo_itf mutesolo;
    struct rate_itf rate;
    struct seek_itf seek;
    struct prefetch_itf prefetch;
    struct effectsend_itf effectsend;
    pthread_mutex_t lock;
    pthread_cond_t changed;
    void *sound;
    int32_t rate_hz;
    int32_t channels;
    int32_t bytes;
    SLuint32 play_state;
    int32_t running;
    int32_t thread_started;
    long thread;
    struct entry entries[MAX_ENTRIES];
    int32_t head;
    int32_t tail;
    int32_t count;
    SLuint32 index;
    void (*queue_callback)(void *, void *);
    void *queue_context;
    void (*play_callback)(void *, void *);
    void *play_context;
    SLuint32 play_events;
    SLmillibel volume_level;
    SLboolean mute;
    int64_t frames_written;
    SLuint32 stream_type;
    SLuint32 position_period;
    SLuint32 marker;
};

static int32_t wait_connection(void) {
    int waited = 0;
    while (kd_audio_connection_fd() < 0 && waited < 3000) {
        usleep(5000);
        waited += 5;
    }
    return kd_audio_connection_fd();
}

// ---- the player's thread: takes queued buffers and writes them to the stream ----

static void *player_thread(void *argument) {
    struct player *p = argument;
    for (;;) {
        struct entry e;
        long wrote;
        pthread_mutex_lock(&p->lock);
        while (p->running && (p->count == 0 || p->play_state != SL_PLAYSTATE_PLAYING)) {
            pthread_cond_wait(&p->changed, &p->lock);
        }
        if (!p->running) {
            pthread_mutex_unlock(&p->lock);
            break;
        }
        e = p->entries[p->head];
        p->head = (p->head + 1) % MAX_ENTRIES;
        p->count--;
        pthread_mutex_unlock(&p->lock);
        wrote = kd_audio_write(p->sound, e.data, (long)(e.size / (SLuint32)p->bytes), 1);
        if (wrote > 0) p->frames_written += wrote;
        pthread_mutex_lock(&p->lock);
        p->index++;
        pthread_mutex_unlock(&p->lock);
        if (p->queue_callback) p->queue_callback(&p->queue, p->queue_context);
    }
    return NULL;
}

static void start_thread(struct player *p) {
    if (p->thread_started) return;
    p->running = 1;
    if (pthread_create(&p->thread, NULL, player_thread, p) == 0) {
        p->thread_started = 1;
    } else {
        p->running = 0;
    }
}

static void stop_thread(struct player *p) {
    if (!p->thread_started) return;
    pthread_mutex_lock(&p->lock);
    p->running = 0;
    pthread_cond_broadcast(&p->changed);
    pthread_mutex_unlock(&p->lock);
    if (p->sound) kd_audio_pause(p->sound);
    pthread_join(p->thread, NULL);
    p->thread_started = 0;
}

// ---- the output mix interface ----

static SLresult mix_get_devices(SLOutputMixItf self, SLint32 *count, SLuint32 *ids) {
    (void)self;
    (void)ids;
    if (!count) return SL_RESULT_PARAMETER_INVALID;
    *count = 0;
    return SL_RESULT_SUCCESS;
}

static SLresult mix_register_callback(SLOutputMixItf self, void (*callback)(void *, void *),
                                      void *context) {
    (void)self;
    (void)callback;
    (void)context;
    return SL_RESULT_SUCCESS;
}

static SLresult mix_reroute(SLOutputMixItf self, SLint32 count, SLuint32 *ids) {
    (void)self;
    (void)count;
    (void)ids;
    return SL_RESULT_SUCCESS;
}

static const struct SLOutputMixItf_ mix_itf_vtable = {
    mix_get_devices, mix_register_callback, mix_reroute,
};

// ---- the object interface, shared by the engine, the mix and the player ----

static SLresult object_realize(SLObjectItf self, SLboolean async) {
    struct engine *e = (struct engine *)self;
    (void)async;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    e->state = SL_OBJECT_STATE_REALIZED;
    return SL_RESULT_SUCCESS;
}

static SLresult object_resume(SLObjectItf self, SLboolean async) {
    (void)self;
    (void)async;
    return SL_RESULT_SUCCESS;
}

static SLresult object_get_state(SLObjectItf self, SLuint32 *state) {
    struct engine *e = (struct engine *)self;
    if (!self || !state) return SL_RESULT_PARAMETER_INVALID;
    *state = e->state;
    return SL_RESULT_SUCCESS;
}

static SLresult object_destroy(SLObjectItf self);

// ---- the engine ----

static SLresult engine_create_output_mix(SLEngineItf self, SLObjectItf *out, SLuint32 count,
                                         const void *ids, const SLboolean *required) {
    struct mix *m;
    (void)self;
    (void)count;
    (void)ids;
    (void)required;
    if (!out) return SL_RESULT_PARAMETER_INVALID;
    m = calloc(1, sizeof *m);
    if (!m) return SL_RESULT_MEMORY_FAILURE;
    m->vtable = &mix_vtable;
    m->state = SL_OBJECT_STATE_UNREALIZED;
    m->itf.vtable = &mix_itf_vtable;
    m->itf.mix = m;
    *out = (SLObjectItf)m;
    return SL_RESULT_SUCCESS;
}

static SLresult engine_create_audio_player(SLEngineItf self, SLObjectItf *out, SLDataSource *source,
                                           SLDataSink *sink, SLuint32 count, const void *ids,
                                           const SLboolean *required) {
    struct player *p;
    SLDataFormat_PCM *format;
    SLDataLocator_AndroidSimpleBufferQueue *queue;
    int32_t rate, channels, bits, format_code;
    char why[256];
    (void)self;
    (void)count;
    (void)ids;
    (void)required;
    if (!out || !source || !source->pFormat) return SL_RESULT_PARAMETER_INVALID;
    format = source->pFormat;
    if (format->formatType != SL_DATAFORMAT_PCM) return SL_RESULT_CONTENT_UNSUPPORTED;
    rate = (int32_t)(format->samplesPerSec / 1000);
    channels = (int32_t)format->numChannels;
    bits = (int32_t)format->bitsPerSample;
    if (rate <= 0 || channels <= 0) return SL_RESULT_PARAMETER_INVALID;
    format_code = bits == 8 ? 3 : bits == 32 ? 22 : 2;
    p = calloc(1, sizeof *p);
    if (!p) return SL_RESULT_MEMORY_FAILURE;
    p->vtable = &player_vtable;
    p->state = SL_OBJECT_STATE_UNREALIZED;
    p->play.vtable = &play_vtable;
    p->play.player = p;
    p->queue.vtable = &queue_vtable;
    p->queue.player = p;
    p->volume.vtable = &volume_vtable;
    p->volume.player = p;
    p->config.vtable = &config_vtable;
    p->config.player = p;
    p->mutesolo.vtable = &mutesolo_vtable;
    p->mutesolo.player = p;
    p->rate.vtable = &rate_vtable;
    p->rate.player = p;
    p->seek.vtable = &seek_vtable;
    p->seek.player = p;
    p->prefetch.vtable = &prefetch_vtable;
    p->prefetch.player = p;
    p->effectsend.vtable = &effectsend_vtable;
    p->effectsend.player = p;
    p->rate_hz = rate;
    p->channels = channels;
    p->bytes = channels * (bits == 8 ? 1 : bits == 32 ? 4 : 2);
    p->play_state = SL_PLAYSTATE_STOPPED;
    p->volume_level = 0;
    p->marker = 0xffffffff;
    queue = source->pLocator;
    (void)queue;
    (void)sink;
    why[0] = 0;
    if (wait_connection() < 0) {
        free(p);
        return SL_RESULT_RESOURCE_ERROR;
    }
    p->sound = kd_audio_open(kd_audio_connection_fd(), kd_audio_name(), kd_audio_icon(), rate, channels,
                             format_code, rate / 10 > 0 ? rate / 10 : 1024, why, sizeof why);
    if (!p->sound) {
        free(p);
        return SL_RESULT_RESOURCE_ERROR;
    }
    *out = (SLObjectItf)p;
    return SL_RESULT_SUCCESS;
}

static SLresult not_supported() { return SL_RESULT_FEATURE_UNSUPPORTED; }

static const struct SLEngineItf_ engine_vtable = {
    not_supported, not_supported, engine_create_audio_player, not_supported, not_supported,
    not_supported, not_supported, engine_create_output_mix,  not_supported, not_supported,
    not_supported, not_supported, not_supported,             not_supported, not_supported,
};

// ---- the play interface ----

static SLresult play_set_state(SLPlayItf self, SLuint32 state) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    if (state != SL_PLAYSTATE_STOPPED && state != SL_PLAYSTATE_PAUSED && state != SL_PLAYSTATE_PLAYING) {
        return SL_RESULT_PARAMETER_INVALID;
    }
    pthread_mutex_lock(&p->lock);
    p->play_state = state;
    pthread_mutex_unlock(&p->lock);
    if (state == SL_PLAYSTATE_PLAYING) {
        kd_audio_start(p->sound);
        start_thread(p);
        pthread_mutex_lock(&p->lock);
        pthread_cond_broadcast(&p->changed);
        pthread_mutex_unlock(&p->lock);
    } else if (state == SL_PLAYSTATE_PAUSED) {
        kd_audio_pause(p->sound);
    } else {
        kd_audio_pause(p->sound);
        kd_audio_stop(p->sound);
    }
    return SL_RESULT_SUCCESS;
}

static SLresult play_get_state(SLPlayItf self, SLuint32 *state) {
    struct player *p;
    if (!self || !state) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    *state = p->play_state;
    return SL_RESULT_SUCCESS;
}

static SLresult play_get_duration(SLPlayItf self, SLmillisecond *duration) {
    (void)self;
    if (!duration) return SL_RESULT_PARAMETER_INVALID;
    *duration = 0xffffffff;
    return SL_RESULT_SUCCESS;
}

static SLresult play_get_position(SLPlayItf self, SLmillisecond *position) {
    struct player *p;
    long heard;
    if (!self || !position) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    heard = p->sound ? kd_audio_heard(p->sound) : 0;
    *position = (SLmillisecond)(heard * 1000 / p->rate_hz);
    return SL_RESULT_SUCCESS;
}

static SLresult play_register_callback(SLPlayItf self, void (*callback)(void *, void *),
                                       void *context) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    p->play_callback = callback;
    p->play_context = context;
    return SL_RESULT_SUCCESS;
}

static SLresult play_set_events(SLPlayItf self, SLuint32 events) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    p->play_events = events;
    return SL_RESULT_SUCCESS;
}

static SLresult play_get_events(SLPlayItf self, SLuint32 *events) {
    struct player *p;
    if (!self || !events) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    *events = p->play_events;
    return SL_RESULT_SUCCESS;
}

static SLresult play_set_marker(SLPlayItf self, SLmillisecond position) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    p->marker = position;
    return SL_RESULT_SUCCESS;
}

static SLresult play_clear_marker(SLPlayItf self) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    p->marker = 0xffffffff;
    return SL_RESULT_SUCCESS;
}

static SLresult play_get_marker(SLPlayItf self, SLmillisecond *position) {
    struct player *p;
    if (!self || !position) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    *position = p->marker;
    return SL_RESULT_SUCCESS;
}

static SLresult play_set_period(SLPlayItf self, SLmillisecond period) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    p->position_period = period;
    return SL_RESULT_SUCCESS;
}

static SLresult play_get_period(SLPlayItf self, SLmillisecond *period) {
    struct player *p;
    if (!self || !period) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct play_itf *)self)->player;
    *period = p->position_period;
    return SL_RESULT_SUCCESS;
}

static const struct SLPlayItf_ play_vtable = {
    play_set_state, play_get_state, play_get_duration, play_get_position,
    play_register_callback, play_set_events, play_get_events, play_set_marker,
    play_clear_marker, play_get_marker, play_set_period, play_get_period,
};

// ---- the buffer queue interface ----

static SLresult queue_enqueue(SLAndroidSimpleBufferQueueItf self, const void *buffer, SLuint32 size) {
    struct player *p;
    if (!self || !buffer || size == 0) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct queue_itf *)self)->player;
    pthread_mutex_lock(&p->lock);
    if (p->count >= MAX_ENTRIES) {
        pthread_mutex_unlock(&p->lock);
        return SL_RESULT_BUFFER_INSUFFICIENT;
    }
    p->entries[p->tail].data = buffer;
    p->entries[p->tail].size = size;
    p->tail = (p->tail + 1) % MAX_ENTRIES;
    p->count++;
    pthread_cond_broadcast(&p->changed);
    pthread_mutex_unlock(&p->lock);
    return SL_RESULT_SUCCESS;
}

static SLresult queue_clear(SLAndroidSimpleBufferQueueItf self) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct queue_itf *)self)->player;
    pthread_mutex_lock(&p->lock);
    p->head = p->tail = p->count = 0;
    pthread_mutex_unlock(&p->lock);
    return SL_RESULT_SUCCESS;
}

static SLresult queue_get_state(SLAndroidSimpleBufferQueueItf self,
                                SLAndroidSimpleBufferQueueState *state) {
    struct player *p;
    if (!self || !state) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct queue_itf *)self)->player;
    pthread_mutex_lock(&p->lock);
    state->count = (SLuint32)p->count;
    state->index = p->index;
    pthread_mutex_unlock(&p->lock);
    return SL_RESULT_SUCCESS;
}

static SLresult queue_register_callback(SLAndroidSimpleBufferQueueItf self,
                                        void (*callback)(void *, void *), void *context) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct queue_itf *)self)->player;
    p->queue_callback = callback;
    p->queue_context = context;
    return SL_RESULT_SUCCESS;
}

static const struct SLAndroidSimpleBufferQueueItf_ queue_vtable = {
    queue_enqueue, queue_clear, queue_get_state, queue_register_callback,
};

// ---- the volume interface ----

extern float expf(float value);

static void apply_volume(struct player *p) {
    float gain = p->mute ? 0.0f : expf((float)p->volume_level * 0.00115129257875f);
    if (p->sound) kd_audio_volume(p->sound, gain, gain);
}

static SLresult volume_set_level(SLVolumeItf self, SLmillibel level) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct volume_itf *)self)->player;
    p->volume_level = level;
    apply_volume(p);
    return SL_RESULT_SUCCESS;
}

static SLresult volume_get_level(SLVolumeItf self, SLmillibel *level) {
    struct player *p;
    if (!self || !level) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct volume_itf *)self)->player;
    *level = p->volume_level;
    return SL_RESULT_SUCCESS;
}

static SLresult volume_get_max(SLVolumeItf self, SLmillibel *level) {
    (void)self;
    if (!level) return SL_RESULT_PARAMETER_INVALID;
    *level = 0;
    return SL_RESULT_SUCCESS;
}

static SLresult volume_set_mute(SLVolumeItf self, SLboolean mute) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct volume_itf *)self)->player;
    p->mute = mute ? SL_BOOLEAN_TRUE : SL_BOOLEAN_FALSE;
    apply_volume(p);
    return SL_RESULT_SUCCESS;
}

static SLresult volume_get_mute(SLVolumeItf self, SLboolean *mute) {
    struct player *p;
    if (!self || !mute) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct volume_itf *)self)->player;
    *mute = p->mute;
    return SL_RESULT_SUCCESS;
}

static SLresult volume_enable_stereo(SLVolumeItf self, SLboolean enable) {
    (void)self;
    (void)enable;
    return SL_RESULT_SUCCESS;
}

static SLresult volume_is_stereo(SLVolumeItf self, SLboolean *enable) {
    (void)self;
    if (!enable) return SL_RESULT_PARAMETER_INVALID;
    *enable = SL_BOOLEAN_FALSE;
    return SL_RESULT_SUCCESS;
}

static SLresult volume_set_position(SLVolumeItf self, SLpermille position) {
    (void)self;
    (void)position;
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static SLresult volume_get_position(SLVolumeItf self, SLpermille *position) {
    (void)self;
    if (!position) return SL_RESULT_PARAMETER_INVALID;
    *position = 0;
    return SL_RESULT_SUCCESS;
}

static const struct SLVolumeItf_ volume_vtable = {
    volume_set_level, volume_get_level, volume_get_max, volume_set_mute, volume_get_mute,
    volume_enable_stereo, volume_is_stereo, volume_set_position, volume_get_position,
};

// ---- the Android configuration interface ----

static SLresult config_set(SLAndroidConfigurationItf self, const char *key, const void *value,
                           SLuint32 size) {
    struct player *p;
    (void)value;
    (void)size;
    if (!self || !key) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct config_itf *)self)->player;
    if (strcmp(key, "androidStreamType") == 0 && value && size >= sizeof(SLuint32)) {
        p->stream_type = *(const SLuint32 *)value;
    }
    return SL_RESULT_SUCCESS;
}

static SLresult config_get(SLAndroidConfigurationItf self, const char *key, SLuint32 *size,
                           void *value) {
    struct player *p;
    if (!self || !key || !size) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct config_itf *)self)->player;
    if (strcmp(key, "androidStreamType") == 0) {
        if (*size < sizeof(SLuint32)) return SL_RESULT_BUFFER_INSUFFICIENT;
        if (value) *(SLuint32 *)value = p->stream_type;
        *size = sizeof(SLuint32);
        return SL_RESULT_SUCCESS;
    }
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static SLresult config_proxy(SLAndroidConfigurationItf self, SLuint32 type) {
    (void)self;
    (void)type;
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static SLresult config_native(SLAndroidConfigurationItf self, void **interface) {
    (void)self;
    if (!interface) return SL_RESULT_PARAMETER_INVALID;
    *interface = NULL;
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static SLresult config_get_stream_type(SLAndroidConfigurationItf self, SLuint32 *type) {
    struct player *p;
    if (!self || !type) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct config_itf *)self)->player;
    *type = p->stream_type;
    return SL_RESULT_SUCCESS;
}

static SLresult config_set_stream_type(SLAndroidConfigurationItf self, SLuint32 type) {
    struct player *p;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct config_itf *)self)->player;
    p->stream_type = type;
    return SL_RESULT_SUCCESS;
}

static const struct SLAndroidConfigurationItf_ config_vtable = {
    config_set, config_get, config_proxy, config_proxy, config_native,
    config_get_stream_type, config_set_stream_type,
};

// ---- the interfaces that do nothing yet ----

static SLresult mutesolo_set_mute(SLMuteSoloItf self, SLuint8 channel, SLboolean mute) {
    (void)self;
    (void)channel;
    (void)mute;
    return SL_RESULT_SUCCESS;
}

static SLresult mutesolo_get_mute(SLMuteSoloItf self, SLuint8 channel, SLboolean *mute) {
    (void)self;
    (void)channel;
    if (!mute) return SL_RESULT_PARAMETER_INVALID;
    *mute = SL_BOOLEAN_FALSE;
    return SL_RESULT_SUCCESS;
}

static SLresult mutesolo_get_channels(SLMuteSoloItf self, SLuint8 *channels) {
    struct player *p;
    if (!self || !channels) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct mutesolo_itf *)self)->player;
    *channels = (SLuint8)p->channels;
    return SL_RESULT_SUCCESS;
}

static const struct SLMuteSoloItf_ mutesolo_vtable = {
    mutesolo_set_mute, mutesolo_get_mute, mutesolo_set_mute, mutesolo_get_mute, mutesolo_get_channels,
};

static SLresult rate_set(SLPlaybackRateItf self, SLpermille rate) {
    (void)self;
    (void)rate;
    return SL_RESULT_SUCCESS;
}

static SLresult rate_get(SLPlaybackRateItf self, SLpermille *rate) {
    (void)self;
    if (!rate) return SL_RESULT_PARAMETER_INVALID;
    *rate = 1000;
    return SL_RESULT_SUCCESS;
}

static SLresult rate_set_range(SLPlaybackRateItf self, SLpermille min, SLpermille max) {
    (void)self;
    (void)min;
    (void)max;
    return SL_RESULT_SUCCESS;
}

static SLresult rate_set_mode(SLPlaybackRateItf self, SLuint32 mode) {
    (void)self;
    (void)mode;
    return SL_RESULT_SUCCESS;
}

static SLresult rate_get_mode(SLPlaybackRateItf self, SLuint32 *mode) {
    (void)self;
    if (!mode) return SL_RESULT_PARAMETER_INVALID;
    *mode = 0;
    return SL_RESULT_SUCCESS;
}

static const struct SLPlaybackRateItf_ rate_vtable = {
    rate_set, rate_get, rate_set_range, rate_set_mode, rate_get_mode,
};

static SLresult seek_set(SLSeekItf self, SLmillisecond position, SLboolean seek) {
    (void)self;
    (void)position;
    (void)seek;
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static SLresult seek_loop(SLSeekItf self, SLboolean loop, SLmillisecond start, SLmillisecond end) {
    (void)self;
    (void)loop;
    (void)start;
    (void)end;
    return SL_RESULT_SUCCESS;
}

static SLresult seek_get_loop(SLSeekItf self, SLboolean *loop, SLmillisecond *start,
                              SLmillisecond *end) {
    (void)self;
    if (loop) *loop = SL_BOOLEAN_FALSE;
    if (start) *start = 0;
    if (end) *end = 0xffffffff;
    return SL_RESULT_SUCCESS;
}

static SLresult seek_get(SLSeekItf self, SLmillisecond *position) {
    struct player *p;
    long heard;
    if (!self || !position) return SL_RESULT_PARAMETER_INVALID;
    p = ((struct seek_itf *)self)->player;
    heard = p->sound ? kd_audio_heard(p->sound) : 0;
    *position = (SLmillisecond)(heard * 1000 / p->rate_hz);
    return SL_RESULT_SUCCESS;
}

static const struct SLSeekItf_ seek_vtable = {seek_set, seek_loop, seek_get_loop, seek_get};

static SLresult prefetch_get_status(SLPrefetchStatusItf self, SLuint32 *status) {
    (void)self;
    if (!status) return SL_RESULT_PARAMETER_INVALID;
    *status = 0;
    return SL_RESULT_SUCCESS;
}

static SLresult prefetch_get_level(SLPrefetchStatusItf self, SLuint32 *level) {
    (void)self;
    if (!level) return SL_RESULT_PARAMETER_INVALID;
    *level = 100;
    return SL_RESULT_SUCCESS;
}

static SLresult prefetch_register(SLPrefetchStatusItf self, void (*callback)(void *, void *),
                                  void *context) {
    (void)self;
    (void)callback;
    (void)context;
    return SL_RESULT_SUCCESS;
}

static SLresult prefetch_set_events(SLPrefetchStatusItf self, SLuint32 events) {
    (void)self;
    (void)events;
    return SL_RESULT_SUCCESS;
}

static SLresult prefetch_get_events(SLPrefetchStatusItf self, SLuint32 *events) {
    (void)self;
    if (!events) return SL_RESULT_PARAMETER_INVALID;
    *events = 0;
    return SL_RESULT_SUCCESS;
}

static SLresult prefetch_set_period(SLPrefetchStatusItf self, SLuint32 period) {
    (void)self;
    (void)period;
    return SL_RESULT_SUCCESS;
}

static const struct SLPrefetchStatusItf_ prefetch_vtable = {
    prefetch_get_status, prefetch_get_level, prefetch_register,
    prefetch_set_events, prefetch_get_events, prefetch_set_period,
};

static SLresult effectsend_enable(SLEffectSendItf self, const void *effect, SLboolean enable,
                                  SLmillibel level) {
    (void)self;
    (void)effect;
    (void)enable;
    (void)level;
    return SL_RESULT_SUCCESS;
}

static SLresult effectsend_is_enabled(SLEffectSendItf self, const void *effect, SLboolean *enabled,
                                      SLmillibel *level) {
    (void)self;
    (void)effect;
    if (enabled) *enabled = SL_BOOLEAN_FALSE;
    if (level) *level = SL_MILLIBEL_MIN;
    return SL_RESULT_SUCCESS;
}

static const struct SLEffectSendItf_ effectsend_vtable = {effectsend_enable, effectsend_is_enabled};

// ---- GetInterface and Destroy for each kind of object ----

static SLresult mix_get_interface(SLObjectItf self, const void *iid, void *interface) {
    struct mix *m = (struct mix *)self;
    if (!self || !iid || !interface) return SL_RESULT_PARAMETER_INVALID;
    if (iid == SL_IID_OUTPUTMIX) {
        *(SLOutputMixItf *)interface = (SLOutputMixItf)&m->itf;
        return SL_RESULT_SUCCESS;
    }
    if (iid == SL_IID_OBJECT) {
        *(SLObjectItf *)interface = self;
        return SL_RESULT_SUCCESS;
    }
    if (iid == SL_IID_NULL) {
        *(void **)interface = NULL;
        return SL_RESULT_SUCCESS;
    }
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static SLresult player_get_interface(SLObjectItf self, const void *iid, void *interface) {
    struct player *p = (struct player *)self;
    if (!self || !iid || !interface) return SL_RESULT_PARAMETER_INVALID;
    if (iid == SL_IID_PLAY) {
        *(SLPlayItf *)interface = (SLPlayItf)&p->play;
    } else if (iid == SL_IID_ANDROIDSIMPLEBUFFERQUEUE || iid == SL_IID_BUFFERQUEUE) {
        *(SLAndroidSimpleBufferQueueItf *)interface = (SLAndroidSimpleBufferQueueItf)&p->queue;
    } else if (iid == SL_IID_VOLUME) {
        *(SLVolumeItf *)interface = (SLVolumeItf)&p->volume;
    } else if (iid == SL_IID_ANDROIDCONFIGURATION) {
        *(SLAndroidConfigurationItf *)interface = (SLAndroidConfigurationItf)&p->config;
    } else if (iid == SL_IID_MUTESOLO) {
        *(SLMuteSoloItf *)interface = (SLMuteSoloItf)&p->mutesolo;
    } else if (iid == SL_IID_PLAYBACKRATE) {
        *(SLPlaybackRateItf *)interface = (SLPlaybackRateItf)&p->rate;
    } else if (iid == SL_IID_SEEK) {
        *(SLSeekItf *)interface = (SLSeekItf)&p->seek;
    } else if (iid == SL_IID_PREFETCHSTATUS) {
        *(SLPrefetchStatusItf *)interface = (SLPrefetchStatusItf)&p->prefetch;
    } else if (iid == SL_IID_EFFECTSEND || iid == SL_IID_ANDROIDEFFECTSEND) {
        *(SLEffectSendItf *)interface = (SLEffectSendItf)&p->effectsend;
    } else if (iid == SL_IID_OBJECT) {
        *(SLObjectItf *)interface = self;
    } else if (iid == SL_IID_NULL) {
        *(void **)interface = NULL;
    } else {
        return SL_RESULT_FEATURE_UNSUPPORTED;
    }
    return SL_RESULT_SUCCESS;
}

static SLresult engine_get_interface(SLObjectItf self, const void *iid, void *interface) {
    struct engine *e = (struct engine *)self;
    if (!self || !iid || !interface) return SL_RESULT_PARAMETER_INVALID;
    if (iid == SL_IID_ENGINE) {
        *(SLEngineItf *)interface = (SLEngineItf)&e->itf;
        return SL_RESULT_SUCCESS;
    }
    if (iid == SL_IID_OBJECT) {
        *(SLObjectItf *)interface = self;
        return SL_RESULT_SUCCESS;
    }
    if (iid == SL_IID_NULL) {
        *(void **)interface = NULL;
        return SL_RESULT_SUCCESS;
    }
    return SL_RESULT_FEATURE_UNSUPPORTED;
}

static const struct SLObjectItf_ mix_vtable = {
    object_realize, object_resume, object_get_state, mix_get_interface, object_destroy,
};

static const struct SLObjectItf_ player_vtable = {
    object_realize, object_resume, object_get_state, player_get_interface, object_destroy,
};

static const struct SLObjectItf_ engine_vtable_object = {
    object_realize, object_resume, object_get_state, engine_get_interface, object_destroy,
};

static SLresult object_destroy(SLObjectItf self) {
    struct engine *e = (struct engine *)self;
    if (!self) return SL_RESULT_PARAMETER_INVALID;
    // A player is the only object with a thread and a stream; its fields sit after the object's own.
    if (e->vtable == &player_vtable) {
        struct player *p = (struct player *)self;
        stop_thread(p);
        if (p->sound) {
            kd_audio_close(p->sound);
            p->sound = NULL;
        }
    }
    free((void *)self);
    return SL_RESULT_SUCCESS;
}

// ---- the engine's entry points ----

EXPORT SLresult slCreateEngine(SLObjectItf *out, SLuint32 options, const void *option_list,
                               SLuint32 count, const void *ids, const SLboolean *required) {
    struct engine *e;
    (void)options;
    (void)option_list;
    (void)count;
    (void)ids;
    (void)required;
    if (!out) return SL_RESULT_PARAMETER_INVALID;
    e = calloc(1, sizeof *e);
    if (!e) return SL_RESULT_MEMORY_FAILURE;
    e->vtable = &engine_vtable_object;
    e->state = SL_OBJECT_STATE_UNREALIZED;
    e->itf.vtable = &engine_vtable;
    e->itf.engine = e;
    *out = (SLObjectItf)e;
    return SL_RESULT_SUCCESS;
}

EXPORT SLresult slQueryNumSupportedEngineInterfaces(SLuint32 *count) {
    if (!count) return SL_RESULT_PARAMETER_INVALID;
    *count = 0;
    return SL_RESULT_SUCCESS;
}

EXPORT SLresult slQuerySupportedEngineInterfaces(SLuint32 index, void **iid) {
    (void)index;
    (void)iid;
    return SL_RESULT_PARAMETER_INVALID;
}
