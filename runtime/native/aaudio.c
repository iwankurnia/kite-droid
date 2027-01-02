/* AAudio for apps in C and C++ (docs/sound.md): Android's libaaudio.so, answered by the desktop's PipeWire.
 *
 * The library is named libaaudio.so inside (its soname), so the app's own native code finds it before
 * Android's own, which would look for a sound service that is not there. Streams are the same streams
 * AudioTrack uses (runtime/native/sound.c). A data callback runs on a thread of ours, never on PipeWire's
 * real-time thread, and its sound goes through the ring buffer in bridge/sound.c.
 */
#include <stdint.h>

#include "bionic.h"
#include "sound.h"

#define EXPORT KD_EXPORT

typedef int32_t aaudio_result_t;
typedef int32_t aaudio_stream_state_t;
typedef int32_t aaudio_format_t;
typedef int32_t aaudio_direction_t;
typedef int32_t aaudio_performance_mode_t;
typedef int32_t aaudio_sharing_mode_t;
typedef int32_t aaudio_usage_t;
typedef int32_t aaudio_content_type_t;
typedef int32_t aaudio_input_preset_t;
typedef int32_t aaudio_allowed_capture_policy_t;
typedef int32_t aaudio_mmap_policy_t;
typedef int32_t aaudio_data_callback_result_t;

enum {
    AAUDIO_OK = 0,
    AAUDIO_ERROR_BASE = -900,
    AAUDIO_ERROR_DISCONNECTED = AAUDIO_ERROR_BASE,
    AAUDIO_ERROR_ILLEGAL_ARGUMENT = AAUDIO_ERROR_BASE + 1,
    AAUDIO_ERROR_INTERNAL = AAUDIO_ERROR_BASE + 3,
    AAUDIO_ERROR_INVALID_STATE = AAUDIO_ERROR_BASE + 4,
    AAUDIO_ERROR_INVALID_HANDLE = AAUDIO_ERROR_BASE + 7,
    AAUDIO_ERROR_NO_FREE_HANDLES = AAUDIO_ERROR_BASE + 8,
    AAUDIO_ERROR_NO_MEMORY = AAUDIO_ERROR_BASE + 9,
    AAUDIO_ERROR_NULL = AAUDIO_ERROR_BASE + 10,
    AAUDIO_ERROR_TIMEOUT = AAUDIO_ERROR_BASE + 11,
    AAUDIO_ERROR_WOULD_BLOCK = AAUDIO_ERROR_BASE + 12,
    AAUDIO_ERROR_INVALID_FORMAT = AAUDIO_ERROR_BASE + 13,
    AAUDIO_ERROR_OUT_OF_RANGE = AAUDIO_ERROR_BASE + 14,
    AAUDIO_ERROR_NO_SERVICE = AAUDIO_ERROR_BASE + 15,
    AAUDIO_ERROR_INVALID_RATE = AAUDIO_ERROR_BASE + 16,
};

enum {
    AAUDIO_UNSPECIFIED = 0,
    AAUDIO_STREAM_STATE_UNINITIALIZED = 0,
    AAUDIO_STREAM_STATE_UNKNOWN = 1,
    AAUDIO_STREAM_STATE_OPEN = 2,
    AAUDIO_STREAM_STATE_STARTING = 3,
    AAUDIO_STREAM_STATE_STARTED = 4,
    AAUDIO_STREAM_STATE_PAUSING = 5,
    AAUDIO_STREAM_STATE_PAUSED = 6,
    AAUDIO_STREAM_STATE_FLUSHING = 7,
    AAUDIO_STREAM_STATE_FLUSHED = 8,
    AAUDIO_STREAM_STATE_STOPPING = 9,
    AAUDIO_STREAM_STATE_STOPPED = 10,
    AAUDIO_STREAM_STATE_CLOSING = 11,
    AAUDIO_STREAM_STATE_CLOSED = 12,
    AAUDIO_STREAM_STATE_DISCONNECTED = 13,
};

enum {
    AAUDIO_FORMAT_INVALID = -1,
    AAUDIO_FORMAT_UNSPECIFIED = 0,
    AAUDIO_FORMAT_PCM_I16 = 1,
    AAUDIO_FORMAT_PCM_FLOAT = 2,
    AAUDIO_FORMAT_PCM_24 = 3,
    AAUDIO_FORMAT_PCM_32 = 4,
};

enum {
    AAUDIO_DIRECTION_OUTPUT = 0,
    AAUDIO_DIRECTION_INPUT = 1,
};

enum {
    AAUDIO_PERFORMANCE_MODE_NONE = 10,
    AAUDIO_PERFORMANCE_MODE_POWER_SAVING = 11,
    AAUDIO_PERFORMANCE_MODE_LOW_LATENCY = 12,
};

enum {
    AAUDIO_SHARING_MODE_EXCLUSIVE = 0,
    AAUDIO_SHARING_MODE_SHARED = 1,
};

enum {
    AAUDIO_CALLBACK_RESULT_CONTINUE = 0,
    AAUDIO_CALLBACK_RESULT_STOP = 1,
};

enum {
    AAUDIO_POLICY_NEVER = 1,
    AAUDIO_POLICY_AUTO = 2,
    AAUDIO_POLICY_ALWAYS = 3,
};

typedef struct {
    int64_t framePosition;
    int64_t timeNanoseconds;
} AAudioTimestamp;

typedef struct {
    float pitch;
    float speed;
    float skip;
    int32_t fallbackMode;
} AAudioStreamParameters;

typedef struct AAudioStream AAudioStream;
typedef struct AAudioStreamBuilder AAudioStreamBuilder;

typedef aaudio_data_callback_result_t (*data_callback_t)(AAudioStream *, void *, void *, int32_t);
typedef void (*error_callback_t)(AAudioStream *, void *, aaudio_result_t);
typedef void (*presentation_end_callback_t)(AAudioStream *, void *, int64_t);
typedef void (*routing_changed_callback_t)(AAudioStream *, void *);
typedef aaudio_data_callback_result_t (*partial_data_callback_t)(AAudioStream *, void *, void *,
                                                                 int32_t, int32_t);

struct AAudioStreamBuilder {
    int32_t device_id;
    int32_t direction;
    int32_t sample_rate;
    int32_t channel_count;
    int32_t channel_mask;
    int32_t channel_acn_mask;
    int32_t samples_per_frame;
    int32_t format;
    int32_t buffer_capacity;
    int32_t frames_per_callback;
    int32_t performance_mode;
    int32_t sharing_mode;
    int32_t usage;
    int32_t content_type;
    int32_t input_preset;
    int32_t session_id;
    int32_t allowed_capture_policy;
    int32_t privacy_sensitive;
    int32_t spatialized;
    int32_t spatialization_behavior;
    data_callback_t data_callback;
    void *user_data;
    error_callback_t error_callback;
    presentation_end_callback_t presentation_end_callback;
    routing_changed_callback_t routing_changed_callback;
    partial_data_callback_t partial_data_callback;
    char package_name[128];
};

struct AAudioStream {
    pthread_mutex_t lock;
    pthread_cond_t changed;
    int32_t state;
    int32_t direction;
    int32_t rate;
    int32_t channels;
    int32_t format;
    int32_t bytes;
    int32_t capacity;
    int32_t burst;
    int32_t frames_per_callback;
    int32_t performance_mode;
    int32_t sharing_mode;
    int32_t usage;
    int32_t content_type;
    int32_t input_preset;
    int32_t session_id;
    int32_t device_id;
    int32_t allowed_capture_policy;
    int32_t privacy_sensitive;
    int32_t spatialized;
    int32_t spatialization_behavior;
    int32_t buffer_size;
    int32_t xruns;
    int32_t closed;
    int32_t running;
    int32_t thread_started;
    long thread;
    void *sound;
    data_callback_t data_callback;
    void *user_data;
    error_callback_t error_callback;
    presentation_end_callback_t presentation_end_callback;
    routing_changed_callback_t routing_changed_callback;
    partial_data_callback_t partial_data_callback;
    int64_t frames_written;
    int64_t frames_read;
    char package_name[128];
};

static int64_t now_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000000ll + now.tv_nsec;
}

static int32_t bridge_format(int32_t format) {
    switch (format) {
        case AAUDIO_FORMAT_PCM_FLOAT:
            return 4;
        case AAUDIO_FORMAT_PCM_24:
            return 21;
        case AAUDIO_FORMAT_PCM_32:
            return 22;
        default:
            return 2;
    }
}

static int32_t bytes_of(int32_t channels, int32_t format) {
    int32_t each = format == AAUDIO_FORMAT_PCM_FLOAT || format == AAUDIO_FORMAT_PCM_32 ? 4
                   : format == AAUDIO_FORMAT_PCM_24                          ? 3
                                                                             : 2;
    return channels * each;
}

static void set_state(AAudioStream *s, int32_t state) {
    pthread_mutex_lock(&s->lock);
    s->state = state;
    pthread_cond_broadcast(&s->changed);
    pthread_mutex_unlock(&s->lock);
}

static int32_t get_state(AAudioStream *s) {
    int32_t state;
    pthread_mutex_lock(&s->lock);
    state = s->state;
    pthread_mutex_unlock(&s->lock);
    return state;
}

// The thread that calls the app's data callback and writes what it filled into the ring buffer.
static void *callback_thread(void *argument) {
    AAudioStream *s = argument;
    int32_t frames = s->frames_per_callback > 0 ? s->frames_per_callback : s->burst;
    uint8_t *buffer = calloc((size_t)frames, (size_t)s->bytes);
    if (!buffer) return NULL;
    while (s->running) {
        int32_t result;
        long wrote;
        memset(buffer, 0, (size_t)frames * (size_t)s->bytes);
        if (s->direction == AAUDIO_DIRECTION_INPUT) {
            wrote = kd_audio_read(s->sound, buffer, frames, 1);
            if (wrote < 0) break;
            if (!wrote) continue;
            s->frames_read += wrote;
            result = s->data_callback(s, s->user_data, buffer, (int32_t)wrote);
            if (result != AAUDIO_CALLBACK_RESULT_STOP) continue;
            kd_audio_pause(s->sound);
            set_state(s, AAUDIO_STREAM_STATE_STOPPED);
            break;
        }
        result = s->data_callback(s, s->user_data, buffer, frames);
        if (result == AAUDIO_CALLBACK_RESULT_STOP) {
            kd_audio_stop(s->sound);
            set_state(s, AAUDIO_STREAM_STATE_STOPPED);
            break;
        }
        wrote = kd_audio_write(s->sound, buffer, frames, 1);
        if (wrote < 0) break;
        s->frames_written += wrote;
    }
    free(buffer);
    return NULL;
}

static void start_thread(AAudioStream *s) {
    if (!s->data_callback || s->thread_started) return;
    s->running = 1;
    if (pthread_create(&s->thread, NULL, callback_thread, s) == 0) {
        s->thread_started = 1;
    } else {
        s->running = 0;
    }
}

static void stop_thread(AAudioStream *s) {
    if (!s->thread_started) return;
    s->running = 0;
    pthread_join(s->thread, NULL);
    s->thread_started = 0;
}

// ---- the builder ----

EXPORT aaudio_result_t AAudio_createStreamBuilder(AAudioStreamBuilder **builder) {
    AAudioStreamBuilder *b;
    if (!builder) return AAUDIO_ERROR_NULL;
    b = calloc(1, sizeof *b);
    if (!b) return AAUDIO_ERROR_NO_MEMORY;
    b->direction = AAUDIO_DIRECTION_OUTPUT;
    b->sample_rate = AAUDIO_UNSPECIFIED;
    b->channel_count = AAUDIO_UNSPECIFIED;
    b->format = AAUDIO_FORMAT_PCM_I16;
    b->performance_mode = AAUDIO_PERFORMANCE_MODE_NONE;
    b->sharing_mode = AAUDIO_SHARING_MODE_SHARED;
    b->usage = 1;
    b->content_type = 2;
    b->input_preset = 1;
    b->allowed_capture_policy = 1;
    *builder = b;
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStreamBuilder_delete(AAudioStreamBuilder *builder) {
    free(builder);
    return AAUDIO_OK;
}

EXPORT void AAudioStreamBuilder_setDeviceId(AAudioStreamBuilder *b, int32_t id) { b->device_id = id; }
EXPORT void AAudioStreamBuilder_setDirection(AAudioStreamBuilder *b, int32_t direction) {
    b->direction = direction;
}
EXPORT void AAudioStreamBuilder_setSampleRate(AAudioStreamBuilder *b, int32_t rate) {
    b->sample_rate = rate;
}
EXPORT void AAudioStreamBuilder_setChannelCount(AAudioStreamBuilder *b, int32_t count) {
    b->channel_count = count;
}
EXPORT void AAudioStreamBuilder_setChannelMask(AAudioStreamBuilder *b, int32_t mask) {
    b->channel_mask = mask;
}
EXPORT void AAudioStreamBuilder_setChannelAcnMask(AAudioStreamBuilder *b, int32_t mask) {
    b->channel_acn_mask = mask;
}
EXPORT void AAudioStreamBuilder_setSamplesPerFrame(AAudioStreamBuilder *b, int32_t count) {
    b->samples_per_frame = count;
}
EXPORT void AAudioStreamBuilder_setFormat(AAudioStreamBuilder *b, int32_t format) { b->format = format; }
EXPORT void AAudioStreamBuilder_setBufferCapacityInFrames(AAudioStreamBuilder *b, int32_t frames) {
    b->buffer_capacity = frames;
}
EXPORT void AAudioStreamBuilder_setFramesPerDataCallback(AAudioStreamBuilder *b, int32_t frames) {
    b->frames_per_callback = frames;
}
EXPORT void AAudioStreamBuilder_setDataCallback(AAudioStreamBuilder *b, data_callback_t callback,
                                                void *user_data) {
    b->data_callback = callback;
    b->user_data = user_data;
}
EXPORT void AAudioStreamBuilder_setErrorCallback(AAudioStreamBuilder *b, error_callback_t callback,
                                                 void *user_data) {
    b->error_callback = callback;
    if (!b->user_data) b->user_data = user_data;
}
EXPORT void AAudioStreamBuilder_setPresentationEndCallback(AAudioStreamBuilder *b,
                                                           presentation_end_callback_t callback,
                                                           void *user_data) {
    b->presentation_end_callback = callback;
    if (!b->user_data) b->user_data = user_data;
}
EXPORT void AAudioStreamBuilder_setRoutingChangedCallback(AAudioStreamBuilder *b,
                                                          routing_changed_callback_t callback,
                                                          void *user_data) {
    b->routing_changed_callback = callback;
    if (!b->user_data) b->user_data = user_data;
}
EXPORT void AAudioStreamBuilder_setPartialDataCallback(AAudioStreamBuilder *b,
                                                       partial_data_callback_t callback,
                                                       void *user_data) {
    b->partial_data_callback = callback;
    if (!b->user_data) b->user_data = user_data;
}
EXPORT void AAudioStreamBuilder_setPerformanceMode(AAudioStreamBuilder *b, int32_t mode) {
    b->performance_mode = mode;
}
EXPORT void AAudioStreamBuilder_setSharingMode(AAudioStreamBuilder *b, int32_t mode) {
    b->sharing_mode = mode;
}
EXPORT void AAudioStreamBuilder_setUsage(AAudioStreamBuilder *b, int32_t usage) { b->usage = usage; }
EXPORT void AAudioStreamBuilder_setContentType(AAudioStreamBuilder *b, int32_t type) {
    b->content_type = type;
}
EXPORT void AAudioStreamBuilder_setInputPreset(AAudioStreamBuilder *b, int32_t preset) {
    b->input_preset = preset;
}
EXPORT void AAudioStreamBuilder_setSessionId(AAudioStreamBuilder *b, int32_t id) { b->session_id = id; }
EXPORT void AAudioStreamBuilder_setPackageName(AAudioStreamBuilder *b, const char *name) {
    if (name) snprintf(b->package_name, sizeof b->package_name, "%s", name);
}
EXPORT void AAudioStreamBuilder_setAttributionTag(AAudioStreamBuilder *b, const char *tag) {
    (void)b;
    (void)tag;
}
EXPORT void AAudioStreamBuilder_setAllowedCapturePolicy(AAudioStreamBuilder *b, int32_t policy) {
    b->allowed_capture_policy = policy;
}
EXPORT void AAudioStreamBuilder_setPrivacySensitive(AAudioStreamBuilder *b, int32_t sensitive) {
    b->privacy_sensitive = sensitive;
}
EXPORT void AAudioStreamBuilder_setIsContentSpatialized(AAudioStreamBuilder *b, int32_t spatialized) {
    b->spatialized = spatialized;
}
EXPORT void AAudioStreamBuilder_setSpatializationBehavior(AAudioStreamBuilder *b, int32_t behavior) {
    b->spatialization_behavior = behavior;
}
EXPORT void AAudioStreamBuilder_addTag(AAudioStreamBuilder *b, const char *tag) {
    (void)b;
    (void)tag;
}
EXPORT void AAudioStreamBuilder_clearTags(AAudioStreamBuilder *b) { (void)b; }

// Waits for the connection the door gave the app (Media.connection() in Java), which comes in the background.
static int wait_connection(void) {
    int waited = 0;
    while (kd_audio_connection_fd() < 0 && waited < 3000) {
        usleep(5000);
        waited += 5;
    }
    return kd_audio_connection_fd();
}

EXPORT aaudio_result_t AAudioStreamBuilder_openStream(AAudioStreamBuilder *b, AAudioStream **out) {
    AAudioStream *s;
    char why[256];
    int32_t rate, channels, format, burst, capacity, connection;
    if (!b || !out) return AAUDIO_ERROR_NULL;
    *out = NULL;
    rate = b->sample_rate > 0 ? b->sample_rate : 48000;
    channels = b->channel_count > 0 ? b->channel_count
               : b->direction == AAUDIO_DIRECTION_INPUT ? 1
                                                        : 2;
    format = b->format > 0 ? b->format : AAUDIO_FORMAT_PCM_I16;
    if (format != AAUDIO_FORMAT_PCM_I16 && format != AAUDIO_FORMAT_PCM_FLOAT &&
        format != AAUDIO_FORMAT_PCM_24 && format != AAUDIO_FORMAT_PCM_32) {
        return AAUDIO_ERROR_INVALID_FORMAT;
    }
    connection = wait_connection();
    if (connection < 0) return AAUDIO_ERROR_NO_SERVICE;
    burst = rate / 250 > 0 ? rate / 250 : 1;
    capacity = b->buffer_capacity > 0 ? b->buffer_capacity : burst * 2;
    // The ring must hold enough to ride out a late callback: 50 ms, as OpenSL ES's does.
    if (capacity < rate / 20) capacity = rate / 20;
    // A recording's room is what an app that reads late does not lose.
    if (b->direction == AAUDIO_DIRECTION_INPUT && capacity < rate / 2) capacity = rate / 2;
    s = calloc(1, sizeof *s);
    if (!s) return AAUDIO_ERROR_NO_MEMORY;
    s->direction = b->direction;
    s->rate = rate;
    s->channels = channels;
    s->format = format;
    s->bytes = bytes_of(channels, format);
    s->capacity = capacity;
    s->burst = burst;
    s->buffer_size = capacity;
    s->frames_per_callback = b->frames_per_callback > 0 ? b->frames_per_callback : burst;
    s->performance_mode = b->performance_mode;
    s->sharing_mode = b->sharing_mode;
    s->usage = b->usage;
    s->content_type = b->content_type;
    s->input_preset = b->input_preset;
    s->session_id = b->session_id;
    s->device_id = b->device_id;
    s->allowed_capture_policy = b->allowed_capture_policy;
    s->privacy_sensitive = b->privacy_sensitive;
    s->spatialized = b->spatialized;
    s->spatialization_behavior = b->spatialization_behavior;
    s->data_callback = b->data_callback;
    s->user_data = b->user_data;
    s->error_callback = b->error_callback;
    s->presentation_end_callback = b->presentation_end_callback;
    s->routing_changed_callback = b->routing_changed_callback;
    s->partial_data_callback = b->partial_data_callback;
    snprintf(s->package_name, sizeof s->package_name, "%s", b->package_name);
    why[0] = 0;
    if (s->direction == AAUDIO_DIRECTION_INPUT) {
        // Preset 7 is VOICE_COMMUNICATION.
        s->sound = kd_audio_record_open(connection, rate, channels, bridge_format(format), capacity,
                                        s->input_preset == 7, why, sizeof why);
    } else {
        s->sound = kd_audio_open(connection, kd_audio_name(), kd_audio_icon(), rate, channels,
                                 bridge_format(format), capacity, why, sizeof why);
    }
    if (!s->sound) {
        free(s);
        return AAUDIO_ERROR_NO_SERVICE;
    }
    s->state = AAUDIO_STREAM_STATE_OPEN;
    *out = s;
    return AAUDIO_OK;
}

// ---- the stream ----

EXPORT aaudio_result_t AAudioStream_requestStart(AAudioStream *s) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (s->closed) return AAUDIO_ERROR_INVALID_STATE;
    set_state(s, AAUDIO_STREAM_STATE_STARTING);
    kd_audio_start(s->sound);
    set_state(s, AAUDIO_STREAM_STATE_STARTED);
    start_thread(s);
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_requestPause(AAudioStream *s) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (s->closed) return AAUDIO_ERROR_INVALID_STATE;
    set_state(s, AAUDIO_STREAM_STATE_PAUSING);
    stop_thread(s);
    kd_audio_pause(s->sound);
    set_state(s, AAUDIO_STREAM_STATE_PAUSED);
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_requestFlush(AAudioStream *s) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (s->closed) return AAUDIO_ERROR_INVALID_STATE;
    set_state(s, AAUDIO_STREAM_STATE_FLUSHING);
    kd_audio_flush(s->sound);
    set_state(s, AAUDIO_STREAM_STATE_FLUSHED);
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_requestStop(AAudioStream *s) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (s->closed) return AAUDIO_ERROR_INVALID_STATE;
    set_state(s, AAUDIO_STREAM_STATE_STOPPING);
    stop_thread(s);
    kd_audio_stop(s->sound);
    set_state(s, AAUDIO_STREAM_STATE_STOPPED);
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_release(AAudioStream *s) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (!s->closed) {
        stop_thread(s);
        kd_audio_stop(s->sound);
        set_state(s, AAUDIO_STREAM_STATE_CLOSED);
        s->closed = 1;
    }
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_close(AAudioStream *s) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (!s->closed) {
        stop_thread(s);
        kd_audio_close(s->sound);
        s->sound = NULL;
        s->closed = 1;
    }
    free(s);
    return AAUDIO_OK;
}

EXPORT int32_t AAudioStream_read(AAudioStream *s, void *buffer, int32_t frames, int64_t timeout) {
    long got;
    if (!s) return AAUDIO_ERROR_NULL;
    if (s->closed || s->direction != AAUDIO_DIRECTION_INPUT) return AAUDIO_ERROR_INVALID_STATE;
    if (get_state(s) != AAUDIO_STREAM_STATE_STARTED) return AAUDIO_ERROR_INVALID_STATE;
    if (frames <= 0) return 0;
    got = kd_audio_read(s->sound, buffer, frames, timeout != 0);
    if (got < 0) return AAUDIO_ERROR_DISCONNECTED;
    s->frames_read += got;
    return (int32_t)got;
}

EXPORT int32_t AAudioStream_write(AAudioStream *s, const void *buffer, int32_t frames, int64_t timeout) {
    long wrote;
    if (!s) return AAUDIO_ERROR_NULL;
    if (s->closed || s->direction != AAUDIO_DIRECTION_OUTPUT) return AAUDIO_ERROR_INVALID_STATE;
    if (get_state(s) != AAUDIO_STREAM_STATE_STARTED) return AAUDIO_ERROR_INVALID_STATE;
    if (frames <= 0) return 0;
    wrote = kd_audio_write(s->sound, buffer, frames, timeout != 0);
    if (wrote < 0) return AAUDIO_ERROR_DISCONNECTED;
    s->frames_written += wrote;
    return (int32_t)wrote;
}

EXPORT aaudio_result_t AAudioStream_setBufferSizeInFrames(AAudioStream *s, int32_t frames) {
    if (!s) return AAUDIO_ERROR_NULL;
    if (frames <= 0) return AAUDIO_ERROR_OUT_OF_RANGE;
    if (frames > s->capacity) frames = s->capacity;
    s->buffer_size = frames;
    return AAUDIO_OK;
}

EXPORT int32_t AAudioStream_getBufferSizeInFrames(AAudioStream *s) {
    return s ? s->buffer_size : 0;
}
EXPORT int32_t AAudioStream_getBufferCapacityInFrames(AAudioStream *s) {
    return s ? s->capacity : 0;
}
EXPORT int32_t AAudioStream_getFramesPerBurst(AAudioStream *s) { return s ? s->burst : 0; }
EXPORT int32_t AAudioStream_getFramesPerDataCallback(AAudioStream *s) {
    return s ? s->frames_per_callback : 0;
}
EXPORT int32_t AAudioStream_getXRunCount(AAudioStream *s) {
    if (!s || !s->sound) return 0;
    return kd_audio_gaps(s->sound);
}
EXPORT int64_t AAudioStream_getFramesWritten(AAudioStream *s) { return s ? s->frames_written : 0; }
EXPORT int64_t AAudioStream_getFramesRead(AAudioStream *s) { return s ? s->frames_read : 0; }
EXPORT int32_t AAudioStream_getSampleRate(AAudioStream *s) { return s ? s->rate : 0; }
EXPORT int32_t AAudioStream_getChannelCount(AAudioStream *s) { return s ? s->channels : 0; }
EXPORT int32_t AAudioStream_getSamplesPerFrame(AAudioStream *s) { return s ? s->channels : 0; }
EXPORT int32_t AAudioStream_getFormat(AAudioStream *s) { return s ? s->format : AAUDIO_FORMAT_INVALID; }
EXPORT int32_t AAudioStream_getSharingMode(AAudioStream *s) {
    return s ? s->sharing_mode : AAUDIO_SHARING_MODE_SHARED;
}
EXPORT int32_t AAudioStream_getPerformanceMode(AAudioStream *s) {
    return s ? s->performance_mode : AAUDIO_PERFORMANCE_MODE_NONE;
}
EXPORT int32_t AAudioStream_getDeviceId(AAudioStream *s) { return s ? s->device_id : 0; }
EXPORT aaudio_result_t AAudioStream_getDeviceIds(AAudioStream *s, int32_t *ids, int32_t count) {
    (void)s;
    if (ids && count > 0) ids[0] = 0;
    return AAUDIO_OK;
}
EXPORT int32_t AAudioStream_getSessionId(AAudioStream *s) { return s ? s->session_id : 0; }
EXPORT int32_t AAudioStream_getUsage(AAudioStream *s) { return s ? s->usage : 0; }
EXPORT int32_t AAudioStream_getContentType(AAudioStream *s) { return s ? s->content_type : 0; }
EXPORT int32_t AAudioStream_getInputPreset(AAudioStream *s) { return s ? s->input_preset : 0; }
EXPORT int32_t AAudioStream_getDirection(AAudioStream *s) {
    return s ? s->direction : AAUDIO_DIRECTION_OUTPUT;
}
EXPORT int32_t AAudioStream_getHardwareChannelCount(AAudioStream *s) { return s ? s->channels : 0; }
EXPORT int32_t AAudioStream_getHardwareSampleRate(AAudioStream *s) { return s ? s->rate : 0; }
EXPORT int32_t AAudioStream_getHardwareFormat(AAudioStream *s) {
    return s ? s->format : AAUDIO_FORMAT_INVALID;
}
EXPORT int32_t AAudioStream_isMMapUsed(AAudioStream *s) {
    (void)s;
    return 0;
}
EXPORT int32_t AAudioStream_isPrivacySensitive(AAudioStream *s) {
    return s ? s->privacy_sensitive : 0;
}
EXPORT int32_t AAudioStream_isContentSpatialized(AAudioStream *s) {
    return s ? s->spatialized : 0;
}
EXPORT int32_t AAudioStream_getSpatializationBehavior(AAudioStream *s) {
    return s ? s->spatialization_behavior : 0;
}
EXPORT int32_t AAudioStream_getAllowedCapturePolicy(AAudioStream *s) {
    return s ? s->allowed_capture_policy : 0;
}
EXPORT int32_t AAudioStream_getChannelMask(AAudioStream *s) { return s ? 0 : 0; }
EXPORT int32_t AAudioStream_getChannelAcnMask(AAudioStream *s) {
    (void)s;
    return 0;
}

EXPORT aaudio_result_t AAudioStream_getPlaybackParameters(AAudioStream *s,
                                                          AAudioStreamParameters *parameters) {
    if (!s || !parameters) return AAUDIO_ERROR_NULL;
    parameters->pitch = 1.0f;
    parameters->speed = 1.0f;
    parameters->skip = 0.0f;
    parameters->fallbackMode = 0;
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_setPlaybackParameters(AAudioStream *s,
                                                          const AAudioStreamParameters *parameters) {
    (void)s;
    (void)parameters;
    return AAUDIO_OK;
}

EXPORT aaudio_result_t AAudioStream_setOffloadDelayPadding(AAudioStream *s, int32_t delay,
                                                           int32_t padding) {
    (void)s;
    (void)delay;
    (void)padding;
    return AAUDIO_OK;
}
EXPORT int32_t AAudioStream_getOffloadDelay(AAudioStream *s) {
    (void)s;
    return 0;
}
EXPORT int32_t AAudioStream_getOffloadPadding(AAudioStream *s) {
    (void)s;
    return 0;
}
EXPORT aaudio_result_t AAudioStream_setOffloadEndOfStream(AAudioStream *s) {
    (void)s;
    return AAUDIO_OK;
}
EXPORT aaudio_result_t AAudioStream_flushFromFrame(AAudioStream *s, int64_t frame) {
    (void)s;
    (void)frame;
    return AAUDIO_ERROR_INVALID_STATE;
}
EXPORT int32_t AAudio_getFlushFromFrameSupport(AAudioStream *s) {
    (void)s;
    return 0;
}
EXPORT aaudio_result_t AAudioStream_obtainTags(AAudioStream *s, void **tags) {
    (void)s;
    if (tags) *tags = NULL;
    return AAUDIO_OK;
}
EXPORT void AAudioStream_destroyTags(AAudioStream *s, void *tags) {
    (void)s;
    (void)tags;
}

EXPORT aaudio_stream_state_t AAudioStream_getState(AAudioStream *s) {
    return s ? get_state(s) : AAUDIO_STREAM_STATE_UNINITIALIZED;
}

EXPORT aaudio_result_t AAudioStream_waitForStateChange(AAudioStream *s, aaudio_stream_state_t input,
                                                       aaudio_stream_state_t *next,
                                                       int64_t timeoutNanoseconds) {
    struct timespec until;
    int64_t deadline;
    if (!s || !next) return AAUDIO_ERROR_NULL;
    deadline = now_ns() + (timeoutNanoseconds > 0 ? timeoutNanoseconds : 0);
    pthread_mutex_lock(&s->lock);
    while (s->state == input) {
        if (timeoutNanoseconds == 0) break;
        if (timeoutNanoseconds > 0) {
            int64_t left = deadline - now_ns();
            if (left <= 0) break;
            until.tv_sec = left / 1000000000ll;
            until.tv_nsec = left % 1000000000ll;
            pthread_cond_timedwait_monotonic_np(&s->changed, &s->lock, &until);
        } else {
            pthread_cond_wait(&s->changed, &s->lock);
        }
    }
    *next = s->state;
    pthread_mutex_unlock(&s->lock);
    return *next != input ? AAUDIO_OK : AAUDIO_ERROR_TIMEOUT;
}

EXPORT aaudio_result_t AAudioStream_getTimestamp(AAudioStream *s, int32_t clock, AAudioTimestamp *stamp) {
    if (!s || !stamp) return AAUDIO_ERROR_NULL;
    if (get_state(s) != AAUDIO_STREAM_STATE_STARTED) return AAUDIO_ERROR_INVALID_STATE;
    stamp->framePosition = s->sound ? kd_audio_heard(s->sound) : 0;
    stamp->timeNanoseconds = now_ns();
    (void)clock;
    return AAUDIO_OK;
}

// ---- the rest of the library ----

EXPORT const char *AAudio_convertResultToText(aaudio_result_t result) {
    switch (result) {
        case AAUDIO_OK:
            return "AAUDIO_OK";
        case AAUDIO_ERROR_DISCONNECTED:
            return "AAUDIO_ERROR_DISCONNECTED";
        case AAUDIO_ERROR_ILLEGAL_ARGUMENT:
            return "AAUDIO_ERROR_ILLEGAL_ARGUMENT";
        case AAUDIO_ERROR_INTERNAL:
            return "AAUDIO_ERROR_INTERNAL";
        case AAUDIO_ERROR_INVALID_STATE:
            return "AAUDIO_ERROR_INVALID_STATE";
        case AAUDIO_ERROR_INVALID_HANDLE:
            return "AAUDIO_ERROR_INVALID_HANDLE";
        case AAUDIO_ERROR_NO_FREE_HANDLES:
            return "AAUDIO_ERROR_NO_FREE_HANDLES";
        case AAUDIO_ERROR_NO_MEMORY:
            return "AAUDIO_ERROR_NO_MEMORY";
        case AAUDIO_ERROR_NULL:
            return "AAUDIO_ERROR_NULL";
        case AAUDIO_ERROR_TIMEOUT:
            return "AAUDIO_ERROR_TIMEOUT";
        case AAUDIO_ERROR_WOULD_BLOCK:
            return "AAUDIO_ERROR_WOULD_BLOCK";
        case AAUDIO_ERROR_INVALID_FORMAT:
            return "AAUDIO_ERROR_INVALID_FORMAT";
        case AAUDIO_ERROR_OUT_OF_RANGE:
            return "AAUDIO_ERROR_OUT_OF_RANGE";
        case AAUDIO_ERROR_NO_SERVICE:
            return "AAUDIO_ERROR_NO_SERVICE";
        case AAUDIO_ERROR_INVALID_RATE:
            return "AAUDIO_ERROR_INVALID_RATE";
        default:
            return "AAUDIO_ERROR_UNKNOWN";
    }
}

EXPORT const char *AAudio_convertStreamStateToText(aaudio_stream_state_t state) {
    switch (state) {
        case AAUDIO_STREAM_STATE_UNINITIALIZED:
            return "UNINITIALIZED";
        case AAUDIO_STREAM_STATE_UNKNOWN:
            return "UNKNOWN";
        case AAUDIO_STREAM_STATE_OPEN:
            return "OPEN";
        case AAUDIO_STREAM_STATE_STARTING:
            return "STARTING";
        case AAUDIO_STREAM_STATE_STARTED:
            return "STARTED";
        case AAUDIO_STREAM_STATE_PAUSING:
            return "PAUSING";
        case AAUDIO_STREAM_STATE_PAUSED:
            return "PAUSED";
        case AAUDIO_STREAM_STATE_FLUSHING:
            return "FLUSHING";
        case AAUDIO_STREAM_STATE_FLUSHED:
            return "FLUSHED";
        case AAUDIO_STREAM_STATE_STOPPING:
            return "STOPPING";
        case AAUDIO_STREAM_STATE_STOPPED:
            return "STOPPED";
        case AAUDIO_STREAM_STATE_CLOSING:
            return "CLOSING";
        case AAUDIO_STREAM_STATE_CLOSED:
            return "CLOSED";
        case AAUDIO_STREAM_STATE_DISCONNECTED:
            return "DISCONNECTED";
        default:
            return "UNKNOWN";
    }
}

EXPORT aaudio_result_t AAudio_setMMapPolicy(aaudio_mmap_policy_t policy) {
    (void)policy;
    return AAUDIO_OK;
}
EXPORT aaudio_mmap_policy_t AAudio_getMMapPolicy(void) { return AAUDIO_POLICY_NEVER; }
EXPORT aaudio_result_t AAudio_getPlatformMMapPolicy(void) { return AAUDIO_POLICY_NEVER; }
EXPORT aaudio_result_t AAudio_getPlatformMMapExclusivePolicy(void) { return AAUDIO_POLICY_NEVER; }
