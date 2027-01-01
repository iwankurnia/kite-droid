// The desktop's side of sound, in the helper: it plays what apps write into memory it shares with them
// (docs/sound.md). An app never gets a connection to PipeWire: through any that may play to a speaker it
// could also record that speaker, read the person's name, and give itself the right to see everything.
//
// All of it runs on one thread of PipeWire's, but for `process`, which runs on the real-time thread: there
// nothing waits and nothing is allocated. Whatever an app says or writes is checked here.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/futex.h>
#include <pipewire/pipewire.h>
#include <pthread.h>
#include <spa/param/audio/format-utils.h>
#include <spa/utils/result.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#include "sound_shared.h"

#define EXPORT __attribute__((visibility("default")))

#define MOST_STREAMS 64
#define MOST_BYTES (8 << 20)        // of one ring
#define MOST_BYTES_OF_APP (64 << 20)  // of all its rings
#define OPENS_A_SECOND 50
// A stream that plays and has nothing to play for this long sleeps, so that the speaker can.
#define SLEEP_AFTER_NS 3000000000ll

struct app;

struct stream {
    struct app *app;
    uint32_t number;
    struct pw_stream *stream;
    struct spa_hook hook;
    struct spa_source *sleeper;
    struct sound_shared *shared;
    uint8_t *ring;
    size_t size;
    // Ours, which the app cannot change.
    int64_t frames, played;
    int rate, channels, bytes, format;
    int64_t empty_since;
};

struct app {
    int socket;
    struct spa_source *source;
    char *id, *name, *icon;
    struct stream *streams[MOST_STREAMS];
    size_t bytes;
    time_t second;
    int opens;
    struct app *next;
};

static pthread_mutex_t once = PTHREAD_MUTEX_INITIALIZER;
static struct pw_thread_loop *thread;
static struct pw_loop *loop;
static struct pw_context *context;
static struct pw_core *core;
static struct spa_hook core_hook;
static int lost;
static struct app *apps;

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ll + t.tv_nsec;
}

// --- the real-time thread ---

static float gain(float asked) { return asked >= 1 ? 1 : asked > 0 ? asked : 0; }  // NaN is 0

static void louder(const struct stream *s, uint8_t *data, int64_t n, float l, float r) {
    int64_t m = n * s->channels;
    if (l == 1 && r == 1) return;
    if (s->format == 4) {
        float *f = (float *)data;
        for (int64_t i = 0; i < m; i++) f[i] *= i % s->channels & 1 ? r : l;
    } else if (s->format == 2) {
        int16_t *f = (int16_t *)data;
        for (int64_t i = 0; i < m; i++) f[i] = (int16_t)(f[i] * (i % s->channels & 1 ? r : l));
    } else if (s->format == 22) {
        int32_t *f = (int32_t *)data;
        for (int64_t i = 0; i < m; i++) f[i] = (int32_t)((double)f[i] * (i % s->channels & 1 ? r : l));
    } else if (s->format == 3) {
        for (int64_t i = 0; i < m; i++) {
            data[i] = (uint8_t)(128 + (data[i] - 128) * (i % s->channels & 1 ? r : l));
        }
    } else {
        for (int64_t i = 0; i < m; i++) {
            uint8_t *b = data + i * 3;
            int32_t v = (int32_t)((uint32_t)b[0] << 8 | (uint32_t)b[1] << 16 | (uint32_t)b[2] << 24) >> 8;
            v = (int32_t)(v * (i % s->channels & 1 ? r : l));
            b[0] = (uint8_t)v;
            b[1] = (uint8_t)(v >> 8);
            b[2] = (uint8_t)(v >> 16);
        }
    }
}

// How much there is to play. An app that claims what cannot be gets silence.
static int64_t ready(struct stream *s) {
    uint64_t skipped = (uint64_t)GET(s->shared->skip) - (uint64_t)s->played;
    uint64_t have;
    if (skipped <= (uint64_t)s->frames) s->played += (int64_t)skipped;
    have = (uint64_t)GET(s->shared->written) - (uint64_t)s->played;
    return have <= (uint64_t)s->frames ? (int64_t)have : 0;
}

static void process(void *data) {
    struct stream *s = data;
    struct sound_shared *shared = s->shared;
    struct pw_buffer *b = pw_stream_dequeue_buffer(s->stream);
    struct spa_data *d;
    struct pw_time c;
    int64_t n, done = 0;
    uint8_t *out;
    int on = GET(shared->on);
    if (!b) return;
    d = b->buffer->datas;
    if (!d->data) {
        pw_stream_queue_buffer(s->stream, b);
        return;
    }
    n = d->maxsize / (uint32_t)s->bytes;
    if (b->requested && (int64_t)b->requested < n) n = (int64_t)b->requested;
    out = d->data;
    if (on) done = ready(s);
    if (done > n) done = n;
    if (!pw_stream_get_time_n(s->stream, &c, sizeof c)) {
        int64_t ns = c.now + (c.rate.denom ? c.delay * 1000000000ll * c.rate.num / c.rate.denom : 0) +
                     (int64_t)(c.queued + c.buffered) * 1000000000ll / s->rate;
        uint32_t seq = GET(shared->seq) | 1;
        PUT(shared->seq, seq);
        PUT(shared->mark_frame, s->played);
        PUT(shared->mark_ns, ns);
        PUT(shared->seq, seq + 1);
    }
    for (int64_t at = s->played, left = done, to = 0; left > 0;) {
        int64_t p = at % s->frames, k = s->frames - p < left ? s->frames - p : left;
        memcpy(out + to * s->bytes, s->ring + p * s->bytes, (size_t)(k * s->bytes));
        at += k;
        to += k;
        left -= k;
    }
    louder(s, out, done, gain(shared->left), gain(shared->right));
    if (done < n) {
        memset(out + done * s->bytes, s->format == 3 ? 128 : 0, (size_t)((n - done) * s->bytes));
        if (on && !GET(shared->ending) && s->played) PUT(shared->gaps, GET(shared->gaps) + 1);
    }
    s->played += done;
    PUT(shared->played, s->played);
    d->chunk->offset = 0;
    d->chunk->stride = s->bytes;
    d->chunk->size = (uint32_t)(n * s->bytes);
    pw_stream_queue_buffer(s->stream, b);
    if (done) {
        PUT(shared->room, GET(shared->room) + 1);
        if (GET(shared->waiting)) syscall(SYS_futex, &shared->room, FUTEX_WAKE, 1, NULL, NULL, 0);
        s->empty_since = 0;
    } else if (!s->empty_since) {
        s->empty_since = now_ns();
    } else if (now_ns() - s->empty_since > SLEEP_AFTER_NS) {
        s->empty_since = 0;
        PUT(shared->asleep, 1);
        pw_loop_signal_event(loop, s->sleeper);
    }
}

// --- our own thread ---

static void on_sleep(void *data, uint64_t count) {
    struct stream *s = data;
    (void)count;
    if (!s->stream || !GET(s->shared->asleep)) return;
    // Written since, by an app that did not see yet that its stream sleeps.
    if (GET(s->shared->on) && GET(s->shared->written) != s->played) {
        PUT(s->shared->asleep, 0);
    } else {
        pw_stream_set_active(s->stream, false);
    }
}

static void on_state(void *data, enum pw_stream_state old, enum pw_stream_state state, const char *error) {
    struct stream *s = data;
    (void)old;
    if (state == PW_STREAM_STATE_ERROR) {
        fprintf(stderr, "kite-droidd: %s: no sound: %s\n", s->app->id, error ? error : "?");
        PUT(s->shared->dead, 1);
    }
}

static const struct pw_stream_events stream_events = {
    PW_VERSION_STREAM_EVENTS,
    .process = process,
    .state_changed = on_state,
};

static void silence(struct stream *s) {
    PUT(s->shared->dead, 1);
    syscall(SYS_futex, &s->shared->room, FUTEX_WAKE, 1, NULL, NULL, 0);
    if (s->stream) pw_stream_destroy(s->stream);
    s->stream = NULL;
}

static void close_stream(struct app *app, int at) {
    struct stream *s = app->streams[at];
    silence(s);
    if (s->sleeper) pw_loop_destroy_source(loop, s->sleeper);
    app->bytes -= s->size;
    munmap(s->shared, s->size);
    free(s);
    app->streams[at] = NULL;
}

static void on_core_error(void *data, uint32_t id, int seq, int res, const char *message) {
    (void)data;
    (void)seq;
    (void)message;
    if (id == PW_ID_CORE && res == -EPIPE) {
        lost = 1;
        for (struct app *app = apps; app; app = app->next) {
            for (int i = 0; i < MOST_STREAMS; i++) {
                if (app->streams[i]) PUT(app->streams[i]->shared->dead, 1);
            }
        }
    }
}

static const struct pw_core_events core_events = {
    PW_VERSION_CORE_EVENTS,
    .error = on_core_error,
};

static int connected(void) {
    if (core && lost) {
        // PipeWire has ended, and may be there again.
        for (struct app *app = apps; app; app = app->next) {
            for (int i = 0; i < MOST_STREAMS; i++) {
                if (app->streams[i]) silence(app->streams[i]);
            }
        }
        spa_hook_remove(&core_hook);
        pw_core_disconnect(core);
        core = NULL;
    }
    if (!core) {
        core = pw_context_connect(context, NULL, 0);
        if (!core) return 0;
        lost = 0;
        spa_zero(core_hook);
        pw_core_add_listener(core, &core_hook, &core_events, NULL);
    }
    return 1;
}

static int connect_stream(struct stream *s) {
    struct app *app = s->app;
    uint8_t room[1024];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(room, sizeof room);
    struct spa_audio_info_raw info = {0};
    static const uint32_t order[8] = {
        SPA_AUDIO_CHANNEL_FL, SPA_AUDIO_CHANNEL_FR, SPA_AUDIO_CHANNEL_FC, SPA_AUDIO_CHANNEL_LFE,
        SPA_AUDIO_CHANNEL_RL, SPA_AUDIO_CHANNEL_RR, SPA_AUDIO_CHANNEL_SL, SPA_AUDIO_CHANNEL_SR,
    };
    const struct spa_pod *param;
    char latency[40];
    // A long buffer means the app does not mind waiting: fewer wake-ups, longer battery.
    long quantum = s->frames / 4 < 256 ? 256 : s->frames / 4 > 8192 ? 8192 : s->frames / 4;
    snprintf(latency, sizeof latency, "%ld/%d", quantum, s->rate);
    info.format = s->format == 4    ? SPA_AUDIO_FORMAT_F32_LE
                  : s->format == 22 ? SPA_AUDIO_FORMAT_S32_LE
                  : s->format == 21 ? SPA_AUDIO_FORMAT_S24_LE
                  : s->format == 3  ? SPA_AUDIO_FORMAT_U8
                                    : SPA_AUDIO_FORMAT_S16_LE;
    info.rate = (uint32_t)s->rate;
    info.channels = (uint32_t)s->channels;
    info.position[0] = SPA_AUDIO_CHANNEL_MONO;
    for (int k = 0; s->channels > 1 && k < s->channels; k++) info.position[k] = order[k];
    param = spa_format_audio_raw_build(&builder, SPA_PARAM_EnumFormat, &info);
    s->stream = pw_stream_new(
        core, app->name,
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CATEGORY, "Playback", PW_KEY_MEDIA_ROLE,
                          "Music", PW_KEY_APP_NAME, app->name, PW_KEY_APP_ID, app->id, PW_KEY_APP_ICON_NAME,
                          app->icon, PW_KEY_NODE_NAME, app->name, PW_KEY_NODE_DESCRIPTION, app->name,
                          PW_KEY_NODE_LATENCY, latency, NULL));
    if (!s->stream) return -errno;
    spa_zero(s->hook);
    pw_stream_add_listener(s->stream, &s->hook, &stream_events, s);
    return pw_stream_connect(s->stream, PW_DIRECTION_OUTPUT, PW_ID_ANY,
                             PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS |
                                 PW_STREAM_FLAG_RT_PROCESS | PW_STREAM_FLAG_INACTIVE,
                             &param, 1);
}

static int find(struct app *app, uint32_t number) {
    for (int i = 0; i < MOST_STREAMS; i++) {
        if (app->streams[i] && app->streams[i]->number == number) return i;
    }
    return -1;
}

// The shared memory of a new stream, or a negative errno.
static int open_stream(struct app *app, const struct sound_asked *asked) {
    struct timespec t;
    struct stream *s;
    size_t size;
    int file, res, free_at = 0;
    clock_gettime(CLOCK_MONOTONIC, &t);
    if (app->second != t.tv_sec) app->opens = 0;
    app->second = t.tv_sec;
    if (++app->opens > OPENS_A_SECOND) return -EAGAIN;
    while (free_at < MOST_STREAMS && app->streams[free_at]) free_at++;
    if (free_at == MOST_STREAMS) return -EMFILE;
    if (!asked->stream || find(app, asked->stream) >= 0 || asked->rate < 1000 || asked->rate > 768000 ||
        asked->channels < 1 || asked->channels > 8 ||
        !(asked->format == 2 || asked->format == 3 || asked->format == 4 || asked->format == 21 ||
          asked->format == 22) ||
        asked->frames < 1 || asked->frames > MOST_BYTES / sound_bytes(asked->channels, asked->format)) {
        return -EINVAL;
    }
    size = SOUND_RING + (size_t)asked->frames * (size_t)sound_bytes(asked->channels, asked->format);
    if (app->bytes + size > MOST_BYTES_OF_APP) return -ENOMEM;
    if (!connected()) return -ENOTCONN;
    s = calloc(1, sizeof *s);
    if (!s) return -ENOMEM;
    file = memfd_create("kite-droid sound", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    // Sealed: an app that made it smaller would end us.
    if (file < 0 || ftruncate(file, (off_t)size) ||
        fcntl(file, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL)) {
        res = -errno;
        goto failed;
    }
    s->shared = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
    if (s->shared == MAP_FAILED) {
        res = -errno;
        goto failed;
    }
    s->app = app;
    s->number = asked->stream;
    s->size = size;
    s->ring = (uint8_t *)s->shared + SOUND_RING;
    s->frames = asked->frames;
    s->rate = asked->rate;
    s->channels = asked->channels;
    s->format = asked->format;
    s->bytes = sound_bytes(asked->channels, asked->format);
    s->shared->left = s->shared->right = 1;
    app->streams[free_at] = s;
    app->bytes += size;
    s->sleeper = pw_loop_add_event(loop, on_sleep, s);
    res = s->sleeper ? connect_stream(s) : -ENOMEM;
    if (res < 0) {
        close_stream(app, free_at);
        close(file);
        return res;
    }
    return file;
failed:
    if (file >= 0) close(file);
    free(s);
    return res;
}

static void end_app(struct app *app) {
    struct app **at = &apps;
    for (int i = 0; i < MOST_STREAMS; i++) {
        if (app->streams[i]) close_stream(app, i);
    }
    while (*at && *at != app) at = &(*at)->next;
    if (*at) *at = app->next;
    pw_loop_destroy_source(loop, app->source);  // and the socket
    free(app->id);
    free(app->name);
    free(app->icon);
    free(app);
}

static void answer(struct app *app, uint32_t stream, int file) {
    struct sound_answer said = {.stream = stream, .error = file < 0 ? -file : 0};
    struct iovec part = {&said, sizeof said};
    union {
        struct cmsghdr head;
        char room[CMSG_SPACE(sizeof(int))];
    } beside = {0};
    struct msghdr message = {.msg_iov = &part, .msg_iovlen = 1};
    if (file >= 0) {
        struct cmsghdr *one = &beside.head;
        message.msg_control = beside.room;
        message.msg_controllen = sizeof beside.room;
        one->cmsg_level = SOL_SOCKET;
        one->cmsg_type = SCM_RIGHTS;
        one->cmsg_len = CMSG_LEN(sizeof(int));
        memcpy(CMSG_DATA(one), &file, sizeof file);
    }
    // An app that does not read its answers gets none.
    (void)!sendmsg(app->socket, &message, MSG_DONTWAIT | MSG_NOSIGNAL);
    if (file >= 0) close(file);
}

static void on_app(void *data, int socket, uint32_t mask) {
    struct app *app = data;
    // A few at a time, so that no app keeps the others waiting.
    for (int i = 0; i < 16; i++) {
        struct sound_asked asked;
        // Files that an app sends along are not taken: there is no room for them.
        ssize_t got = recv(socket, &asked, sizeof asked, MSG_DONTWAIT | MSG_TRUNC);
        int at;
        if (got < 0 && (errno == EAGAIN || errno == EINTR)) break;
        if (got != sizeof asked) {
            end_app(app);
            return;
        }
        if (asked.what == ASK_OPEN) {
            int file = open_stream(app, &asked);
            answer(app, asked.stream, file);
            continue;
        }
        at = find(app, asked.stream);
        if (at < 0) continue;
        if (asked.what == ASK_CLOSE) {
            close_stream(app, at);
        } else if (app->streams[at]->stream) {
            if (asked.what == ASK_PLAY) PUT(app->streams[at]->shared->asleep, 0);
            pw_stream_set_active(app->streams[at]->stream, asked.what == ASK_PLAY);
        }
    }
    if (mask & (SPA_IO_HUP | SPA_IO_ERR)) end_app(app);
}

static int started(void) {
    if (thread) return 1;
    pw_init(NULL, NULL);
    thread = pw_thread_loop_new("sound", NULL);
    if (!thread) return 0;
    loop = pw_thread_loop_get_loop(thread);
    context = pw_context_new(loop, pw_properties_new(PW_KEY_CONFIG_NAME, "client.conf", NULL), 0);
    if (!context || pw_thread_loop_start(thread)) {
        if (context) pw_context_destroy(context);
        pw_thread_loop_destroy(thread);
        context = NULL;
        thread = NULL;
        return 0;
    }
    return 1;
}

// A socket on which one app asks for streams: its end, which goes to the app, or a negative errno. Nothing
// waits here. The app's streams go when it ends, as the socket does then. The names are what the desktop's
// volume control shows.
EXPORT int kd_speaker_for(const char *id, const char *name, const char *icon) {
    struct app *app;
    int ends[2];
    pthread_mutex_lock(&once);
    if (!started()) {
        pthread_mutex_unlock(&once);
        return -ENOSYS;
    }
    pthread_mutex_unlock(&once);
    if (socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, ends)) return -errno;
    app = calloc(1, sizeof *app);
    if (!app || !(app->id = strdup(id)) || !(app->name = strdup(name)) || !(app->icon = strdup(icon))) {
        abort();
    }
    app->socket = ends[0];
    pw_thread_loop_lock(thread);
    app->next = apps;
    apps = app;
    app->source = pw_loop_add_io(loop, ends[0], SPA_IO_IN | SPA_IO_HUP | SPA_IO_ERR, true, on_app, app);
    pw_thread_loop_unlock(thread);
    return ends[1];
}
