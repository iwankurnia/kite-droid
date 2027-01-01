// The desktop's sound: PipeWire streams for Android's audio (docs/sound.md).
//
// Two callers. The door (kite-droidd) asks for a connection an app may play through and see nothing else
// of, and hands its descriptor to the app. The app's own process plays through it, one stream for each
// track. A stream's process callback runs on PipeWire's real-time thread: it copies from a ring the app's
// thread fills, and does nothing else there.
#define _GNU_SOURCE
#include <errno.h>
#include <pipewire/pipewire.h>
#include <pthread.h>
#include <semaphore.h>
#include <spa/param/audio/format-utils.h>
#include <spa/utils/result.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define EXPORT __attribute__((visibility("default")))
#define GET(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
#define PUT(x, v) __atomic_store_n(&(x), v, __ATOMIC_RELEASE)

// How long the door waits for PipeWire to answer while it makes a connection, in milliseconds.
#define PATIENCE_MS 5000

// --- the door's side: a connection that may play and nothing else ---

// What the app may see: the client-node factory to make streams from, and the speakers to play to. A link
// is only allowed when the stream's owner can see the node it plays to (PipeWire's check_permission).
#define MOST_SINKS 64
#define MOST_PORTS 512

struct search {
    struct pw_main_loop *loop;
    uint32_t factory;
    uint32_t sinks[MOST_SINKS];
    int sink_count;
    uint32_t ports[MOST_PORTS];
    uint32_t port_node[MOST_PORTS];
    int port_count;
    int seq;
    int answered;
};

static void on_global(void *data, uint32_t id, uint32_t permissions, const char *type, uint32_t version,
                      const struct spa_dict *props) {
    struct search *s = data;
    const char *name;
    (void)permissions;
    (void)version;
    if (!props) return;
    if (spa_streq(type, PW_TYPE_INTERFACE_Factory)) {
        name = spa_dict_lookup(props, PW_KEY_FACTORY_NAME);
        if (name && spa_streq(name, "client-node")) s->factory = id;
    } else if (spa_streq(type, PW_TYPE_INTERFACE_Node)) {
        name = spa_dict_lookup(props, PW_KEY_MEDIA_CLASS);
        if (name && spa_streq(name, "Audio/Sink") && s->sink_count < MOST_SINKS) {
            s->sinks[s->sink_count++] = id;
        }
    } else if (spa_streq(type, PW_TYPE_INTERFACE_Port)) {
        name = spa_dict_lookup(props, PW_KEY_NODE_ID);
        if (name && s->port_count < MOST_PORTS) {
            s->port_node[s->port_count] = (uint32_t)strtoul(name, NULL, 10);
            s->ports[s->port_count++] = id;
        }
    }
}

static const struct pw_registry_events registry_events = {
    PW_VERSION_REGISTRY_EVENTS,
    .global = on_global,
};

static void on_done(void *data, uint32_t id, int seq) {
    struct search *s = data;
    if (id == PW_ID_CORE && seq == s->seq) {
        s->answered = 1;
        pw_main_loop_quit(s->loop);
    }
}

static void on_error(void *data, uint32_t id, int seq, int res, const char *message) {
    struct search *s = data;
    (void)seq;
    (void)res;
    (void)message;
    if (id == PW_ID_CORE) pw_main_loop_quit(s->loop);
}

static const struct pw_core_events core_events = {
    PW_VERSION_CORE_EVENTS,
    .done = on_done,
    .error = on_error,
};

static void on_timeout(void *data, uint64_t expirations) {
    (void)expirations;
    pw_main_loop_quit(data);
}

// Waits until PipeWire has answered everything sent so far, or the patience is over.
static int roundtrip(struct pw_core *core, struct search *s) {
    struct pw_loop *loop = pw_main_loop_get_loop(s->loop);
    struct spa_source *timer = pw_loop_add_timer(loop, on_timeout, s->loop);
    struct timespec value = {.tv_sec = PATIENCE_MS / 1000, .tv_nsec = PATIENCE_MS % 1000 * 1000000};
    if (timer) pw_loop_update_timer(loop, timer, &value, NULL, false);
    s->answered = 0;
    s->seq = pw_core_sync(core, PW_ID_CORE, 0);
    pw_main_loop_run(s->loop);
    if (timer) pw_loop_destroy_source(loop, timer);
    return s->answered ? 0 : -ETIMEDOUT;
}

// A connection for one app: it may make streams (the core and the client-node factory) and see nothing
// else of PipeWire. Returns its descriptor, which the app then connects with, or -1 and why.
EXPORT int kd_sound_connection(const char *app_id, const char *name, const char *icon, char *why,
                               size_t size) {
    struct pw_main_loop *loop = NULL;
    struct pw_context *context = NULL;
    struct pw_core *core = NULL;
    struct pw_registry *registry = NULL;
    struct pw_client *client = NULL;
    struct spa_hook registry_hook, core_hook;
    struct search s = {0};
    int fd = -1;
    int res;

    pw_init(NULL, NULL);
    loop = pw_main_loop_new(NULL);
    if (!loop) {
        snprintf(why, size, "no PipeWire loop");
        goto done;
    }
    s.loop = loop;
    context = pw_context_new(pw_main_loop_get_loop(loop), NULL, 0);
    if (!context) {
        snprintf(why, size, "no PipeWire context: %s", strerror(errno));
        goto done;
    }
    core = pw_context_connect(context,
                              pw_properties_new(PW_KEY_APP_NAME, name, PW_KEY_APP_ID, app_id,
                                                PW_KEY_APP_ICON_NAME, icon, NULL),
                              0);
    if (!core) {
        snprintf(why, size, "no PipeWire: %s", strerror(errno));
        goto done;
    }
    pw_core_add_listener(core, &core_hook, &core_events, &s);
    registry = pw_core_get_registry(core, PW_VERSION_REGISTRY, 0);
    if (!registry) {
        snprintf(why, size, "no PipeWire registry");
        goto done;
    }
    pw_registry_add_listener(registry, &registry_hook, &registry_events, &s);
    if (roundtrip(core, &s) != 0) {
        snprintf(why, size, "PipeWire did not answer");
        goto done;
    }
    if (!s.factory) {
        snprintf(why, size, "PipeWire has no client-node factory");
        goto done;
    }
    client = pw_core_get_client(core);
    if (!client) {
        snprintf(why, size, "PipeWire gave no client");
        goto done;
    }
    {
        // The core to make streams with, the factory to make them from, the speakers to play to, and
        // nothing else at all: no microphone, no other app's stream, no settings.
        struct pw_permission permissions[2 + MOST_SINKS + MOST_PORTS + 1];
        int count = 0;
        permissions[count++] = (struct pw_permission){PW_ID_CORE, PW_PERM_R | PW_PERM_W | PW_PERM_X};
        permissions[count++] = (struct pw_permission){s.factory, PW_PERM_R};
        for (int i = 0; i < s.sink_count; i++) {
            permissions[count++] = (struct pw_permission){s.sinks[i], PW_PERM_R};
        }
        for (int i = 0; i < s.port_count; i++) {
            for (int k = 0; k < s.sink_count; k++) {
                if (s.port_node[i] == s.sinks[k]) {
                    permissions[count++] = (struct pw_permission){s.ports[i], PW_PERM_R};
                    break;
                }
            }
        }
        permissions[count++] = (struct pw_permission){PW_ID_ANY, 0};
        pw_client_update_permissions(client, count, permissions);
    }
    if (roundtrip(core, &s) != 0) {
        snprintf(why, size, "PipeWire did not take the permissions");
        goto done;
    }
    fd = pw_core_steal_fd(core);
    if (fd < 0) {
        snprintf(why, size, "PipeWire gave no descriptor");
        goto done;
    }
    res = 0;
    (void)res;
done:
    if (core) pw_core_disconnect(core);
    if (context) pw_context_destroy(context);
    if (loop) pw_main_loop_destroy(loop);
    return fd;
}

// --- the app's side: streams on that connection ---

struct sound {
    struct pw_stream *stream;
    struct spa_hook hook;
    uint8_t *ring;
    int64_t frames;  // room in the ring
    int64_t written, played;  // frames the app gave, frames PipeWire took
    int rate, channels, bytes, format;
    int on, ending, dead, gaps;
    float left, right;
    sem_t room;
    int64_t mark_frame, mark_ns, frozen, last;
    unsigned seq;
};

static struct pw_thread_loop *loop;
static struct pw_context *context;
static struct pw_core *core;
static int connected = -1;
static pthread_mutex_t once = PTHREAD_MUTEX_INITIALIZER;
static int broken;

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ll + t.tv_nsec;
}

static void copy_out(struct sound *s, uint8_t *out, int64_t at, int64_t n) {
    while (n > 0) {
        int64_t p = at % s->frames, k = s->frames - p < n ? s->frames - p : n;
        memcpy(out, s->ring + p * s->bytes, k * s->bytes);
        out += k * s->bytes;
        at += k;
        n -= k;
    }
}

static void louder(struct sound *s, void *data, int64_t n) {
    float l = s->left, r = s->right;
    int64_t m = n * s->channels;
    if (l == 1 && r == 1) return;
    if (s->format == 4) {
        float *f = data;
        for (int64_t i = 0; i < m; i++) f[i] *= i % s->channels & 1 ? r : l;
    } else if (s->format == 2) {
        int16_t *f = data;
        for (int64_t i = 0; i < m; i++) f[i] = f[i] * (i % s->channels & 1 ? r : l);
    } else if (s->format == 22) {
        int32_t *f = data;
        for (int64_t i = 0; i < m; i++) f[i] = (double)f[i] * (i % s->channels & 1 ? r : l);
    } else if (s->format == 3) {
        uint8_t *f = data;
        for (int64_t i = 0; i < m; i++) f[i] = 128 + (f[i] - 128) * (i % s->channels & 1 ? r : l);
    }
}

// PipeWire's real-time thread: no lock, no allocation, no Java.
static void process(void *data) {
    struct sound *s = data;
    struct pw_buffer *b = pw_stream_dequeue_buffer(s->stream);
    struct spa_data *d;
    int64_t n, played, done = 0;
    uint8_t *out;
    struct pw_time c;
    if (!b) return;
    d = b->buffer->datas;
    if (!d->data) {
        pw_stream_queue_buffer(s->stream, b);
        return;
    }
    n = d->maxsize / s->bytes;
    if (b->requested && (int64_t)b->requested < n) n = b->requested;
    played = s->played;
    out = d->data;
    if (!pw_stream_get_time_n(s->stream, &c, sizeof c)) {
        int64_t ns = c.now + (c.rate.denom ? c.delay * 1000000000ll * c.rate.num / c.rate.denom : 0) +
                     (int64_t)(c.queued + c.buffered) * 1000000000ll / s->rate;
        PUT(s->seq, s->seq + 1);
        __atomic_thread_fence(__ATOMIC_SEQ_CST);
        s->mark_frame = played;
        s->mark_ns = ns;
        __atomic_thread_fence(__ATOMIC_SEQ_CST);
        PUT(s->seq, s->seq + 1);
    }
    if (GET(s->on)) {
        while (done < n) {
            int64_t have = GET(s->written) - played;
            if (have > n - done) have = n - done;
            if (have <= 0) break;
            copy_out(s, out + done * s->bytes, played, have);
            played += have;
            done += have;
        }
    }
    louder(s, out, done);
    if (done < n) {
        memset(out + done * s->bytes, s->format == 3 ? 128 : 0, (n - done) * s->bytes);
        if (s->on && !s->ending && played) s->gaps++;
    }
    PUT(s->played, played);
    d->chunk->offset = 0;
    d->chunk->stride = s->bytes;
    d->chunk->size = n * s->bytes;
    pw_stream_queue_buffer(s->stream, b);
    {
        int v;
        if (!sem_getvalue(&s->room, &v) && v < 1) sem_post(&s->room);
    }
}

static void on_state(void *data, enum pw_stream_state old, enum pw_stream_state state, const char *error) {
    struct sound *s = data;
    (void)old;
    if (state == PW_STREAM_STATE_ERROR) {
        fprintf(stderr, "sound: %s\n", error ? error : "?");
        PUT(s->dead, 1);
    }
}

static const struct pw_stream_events stream_events = {
    PW_VERSION_STREAM_EVENTS,
    .process = process,
    .state_changed = on_state,
};

static void on_core_error(void *data, uint32_t id, int seq, int res, const char *message) {
    (void)data;
    (void)seq;
    (void)message;
    if (id == PW_ID_CORE && res == -EPIPE) broken = 1;
}

static const struct pw_core_events app_core_events = {
    PW_VERSION_CORE_EVENTS,
    .error = on_core_error,
};

// One thread loop for all the app's streams, made when the first one opens.
static int begin(int connection) {
    pthread_mutex_lock(&once);
    if (!loop) {
        pw_init(NULL, NULL);
        loop = pw_thread_loop_new("sound", NULL);
        if (loop) {
            context = pw_context_new(pw_thread_loop_get_loop(loop),
                                     pw_properties_new(PW_KEY_CONFIG_NAME, "client.conf", NULL), 0);
        }
        if (context) pw_thread_loop_start(loop);
    }
    if (context && core && (connected != connection || broken)) {
        pw_thread_loop_lock(loop);
        pw_core_disconnect(core);
        core = NULL;
        pw_thread_loop_unlock(loop);
        broken = 0;
    }
    if (context && !core) {
        pw_thread_loop_lock(loop);
        core = pw_context_connect_fd(context, connection, NULL, 0);
        if (core) {
            static struct spa_hook core_hook;
            spa_zero(core_hook);
            pw_core_add_listener(core, &core_hook, &app_core_events, NULL);
            connected = connection;
        } else {
            fprintf(stderr, "sound: no PipeWire: %s\n", strerror(errno));
        }
        pw_thread_loop_unlock(loop);
    }
    pthread_mutex_unlock(&once);
    return core != NULL;
}

static int bytes_of(int channels, int format) {
    int each = format == 4 || format == 22 ? 4 : format == 3 ? 1 : format == 21 ? 3 : 2;
    return channels * each;
}

// A stream on the app's connection. `frames` is the room the app has to write ahead. Returns NULL and why
// if PipeWire would not take it.
EXPORT struct sound *kd_sound_open(int connection, const char *name, const char *icon, int rate,
                                   int channels, int format, int frames, char *why, size_t size) {
    struct sound *s;
    struct pw_properties *props;
    uint8_t buf[1024];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(buf, sizeof buf);
    struct spa_audio_info_raw info = {0};
    static const uint32_t order[8] = {
        SPA_AUDIO_CHANNEL_FL, SPA_AUDIO_CHANNEL_FR, SPA_AUDIO_CHANNEL_FC, SPA_AUDIO_CHANNEL_LFE,
        SPA_AUDIO_CHANNEL_RL, SPA_AUDIO_CHANNEL_RR, SPA_AUDIO_CHANNEL_SL, SPA_AUDIO_CHANNEL_SR,
    };
    const struct spa_pod *param;
    long quantum;
    char latency[40];
    int res;

    if (!begin(connection)) {
        snprintf(why, size, "no PipeWire");
        return NULL;
    }
    s = calloc(1, sizeof *s);
    if (!s) {
        snprintf(why, size, "no memory");
        return NULL;
    }
    s->rate = rate;
    s->channels = channels;
    s->format = format;
    s->bytes = bytes_of(channels, format);
    s->frames = frames;
    s->left = s->right = 1;
    s->ring = calloc(frames, s->bytes);
    if (!s->ring) {
        free(s);
        snprintf(why, size, "no memory");
        return NULL;
    }
    sem_init(&s->room, 0, 0);
    // A long buffer means the app does not mind waiting: fewer wake-ups, longer battery.
    quantum = frames / 4 < 256 ? 256 : frames / 4 > 8192 ? 8192 : frames / 4;
    snprintf(latency, sizeof latency, "%ld/%d", quantum, rate);
    props = pw_properties_new(PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CATEGORY, "Playback",
                              PW_KEY_MEDIA_ROLE, "Music", PW_KEY_APP_NAME, name, PW_KEY_APP_ICON_NAME, icon,
                              PW_KEY_NODE_NAME, name, PW_KEY_NODE_DESCRIPTION, name, PW_KEY_NODE_LATENCY,
                              latency, NULL);
    info.format = format == 4    ? SPA_AUDIO_FORMAT_F32_LE
                  : format == 22 ? SPA_AUDIO_FORMAT_S32_LE
                  : format == 21 ? SPA_AUDIO_FORMAT_S24_LE
                  : format == 3  ? SPA_AUDIO_FORMAT_U8
                                 : SPA_AUDIO_FORMAT_S16_LE;
    info.rate = rate;
    info.channels = channels;
    if (channels == 1) {
        info.position[0] = SPA_AUDIO_CHANNEL_MONO;
    } else {
        for (int k = 0; k < channels && k < 8; k++) info.position[k] = order[k];
    }
    param = spa_format_audio_raw_build(&builder, SPA_PARAM_EnumFormat, &info);
    pw_thread_loop_lock(loop);
    s->stream = pw_stream_new(core, name, props);
    res = -1;
    if (s->stream) {
        pw_stream_add_listener(s->stream, &s->hook, &stream_events, s);
        res = pw_stream_connect(s->stream, PW_DIRECTION_OUTPUT, PW_ID_ANY,
                                PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS |
                                    PW_STREAM_FLAG_RT_PROCESS | PW_STREAM_FLAG_INACTIVE,
                                &param, 1);
    }
    pw_thread_loop_unlock(loop);
    if (res < 0) {
        snprintf(why, size, "%s", spa_strerror(res));
        if (s->stream) pw_stream_destroy(s->stream);
        free(s->ring);
        free(s);
        return NULL;
    }
    return s;
}

// The frames the app has heard: where the ear is, not where PipeWire has read to.
EXPORT long kd_sound_heard(struct sound *s) {
    int64_t frame, ns, p, played;
    unsigned a;
    if (!GET(s->on)) return s->frozen;
    do {
        a = GET(s->seq);
        frame = s->mark_frame;
        ns = s->mark_ns;
        __atomic_thread_fence(__ATOMIC_SEQ_CST);
    } while (a & 1 || a != GET(s->seq));
    if (!ns) return s->frozen;
    p = frame + (now_ns() - ns) * s->rate / 1000000000ll;
    played = GET(s->played);
    if (p > played) p = played;
    if (p < s->last) p = s->last;
    s->last = p;
    return (long)p;
}

static void active(struct sound *s, int on) {
    pw_thread_loop_lock(loop);
    pw_stream_set_active(s->stream, on);
    pw_thread_loop_unlock(loop);
}

EXPORT void kd_sound_start(struct sound *s) {
    if (s->on && !s->ending) return;
    s->ending = 0;
    s->mark_ns = 0;
    s->frozen = s->last;
    PUT(s->on, 1);
    active(s, 1);
}

EXPORT void kd_sound_pause(struct sound *s) {
    long p = kd_sound_heard(s);
    s->frozen = s->last = p;
    PUT(s->on, 0);
    active(s, 0);
    sem_post(&s->room);
}

EXPORT void kd_sound_flush(struct sound *s) {
    pw_thread_loop_lock(loop);
    s->played = s->written = 0;
    s->last = s->frozen = s->mark_frame = 0;
    s->mark_ns = 0;
    pw_thread_loop_unlock(loop);
    sem_post(&s->room);
}

// What is written still plays to its end.
EXPORT void kd_sound_stop(struct sound *s) { PUT(s->ending, 1); }

EXPORT void kd_sound_volume(struct sound *s, float left, float right) {
    s->left = left;
    s->right = right;
}

// Writes frames into the ring, waiting for room when `wait` is set. Returns the frames taken, or -1.
EXPORT long kd_sound_write(struct sound *s, const void *data, long frames, int wait) {
    const uint8_t *p = data;
    long done = 0;
    while (done < frames) {
        int64_t room, k, at, m;
        if (GET(s->dead)) return done ? done : -1;
        room = s->frames - (s->written - GET(s->played));
        k = frames - done < room ? frames - done : room;
        if (k > 0) {
            at = s->written % s->frames;
            m = s->frames - at < k ? s->frames - at : k;
            memcpy(s->ring + at * s->bytes, p + done * s->bytes, m * s->bytes);
            memcpy(s->ring, p + (done + m) * s->bytes, (k - m) * s->bytes);
            PUT(s->written, s->written + k);
            done += k;
        }
        if (done == frames || !wait || !GET(s->on)) break;
        {
            struct timespec w;
            clock_gettime(CLOCK_REALTIME, &w);
            w.tv_nsec += 100000000;
            if (w.tv_nsec >= 1000000000) {
                w.tv_sec++;
                w.tv_nsec -= 1000000000;
            }
            sem_timedwait(&s->room, &w);
        }
    }
    return done;
}

EXPORT long kd_sound_written(struct sound *s) { return (long)s->written; }

EXPORT int kd_sound_gaps(struct sound *s) { return s->gaps; }

EXPORT void kd_sound_close(struct sound *s) {
    PUT(s->dead, 1);
    PUT(s->on, 0);
    sem_post(&s->room);
    pw_thread_loop_lock(loop);
    pw_stream_destroy(s->stream);
    pw_thread_loop_unlock(loop);
    {
        struct timespec w = {0, 2000000};
        nanosleep(&w, NULL);
    }
    free(s->ring);
    free(s);
}
