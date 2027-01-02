// The desktop's side of cameras and of a shared screen, in the helper: it takes each picture and copies it
// into memory that it shares with the app (docs/camera.md, docs/screen.md). An app never gets a connection to
// PipeWire: no permission of PipeWire's makes one safe (T190).
//
// All of it runs on one thread of PipeWire's, also what the helper's main thread calls.
// Whatever an app says is checked here, and nothing of what it may write is read: its memory is read-only.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pipewire/pipewire.h>
#include <pthread.h>
#include <spa/param/video/format-utils.h>
#include <spa/pod/iter.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include "view_shared.h"

#define EXPORT __attribute__((visibility("default")))

#define MOST_STREAMS 3
#define MOST_BYTES_OF_APP (192ll << 20)
#define OPENS_A_SECOND 8
#define MOST_CAMERAS 16
#define MOST_WAYS 128
// An app that has all places and returns none for this long has stopped looking: its camera is closed.
#define LOOKS_AWAY_NS 800000000ll
// The most pictures a second that a shared screen is asked for.
#define SCREEN_RATE 30
// The least time between two pictures of a screen: a desktop need not keep to the rate that it was asked for.
#define SCREEN_INTERVAL_NS (1000000000ll / SCREEN_RATE)

// One way a camera can film.
struct way {
    enum view_format format;
    uint32_t spa;  // the format's name in PipeWire; 0 for JPEG
    int width, height;
    struct spa_fraction rate;
};

struct camera {
    uint32_t global;  // PipeWire's number for it; 0: this place is free
    char serial[24];
    int facing, known;  // are all its sizes here?
    struct pw_node *node;
    struct spa_hook hook;
    struct way ways[MOST_WAYS];
    int count;
};

struct app;

struct stream {
    struct app *app;
    uint32_t number;
    uint32_t global;  // of the camera
    struct pw_stream *stream;
    struct spa_hook hook;
    struct way way;
    struct spa_video_info_raw raw;
    int width, height, ready, full_range, bt709;
    uint8_t *memory;
    int64_t place_size, whole;
    unsigned taken;  // a bit for each place that the app has
    int64_t returned_ns;
    // A screen's picture that came too soon after the last one, and the timer that sends it.
    struct pw_buffer *held;
    struct spa_source *later;
    int64_t sent_ns;
    int over;  // it ended by itself: closed outside of its own callback
};

struct app {
    unsigned handle;
    int socket, allowed, told, full, tell;
    struct spa_source *source;
    char *id, *name;
    // A share of the screen has a connection to PipeWire of its own, which the desktop's portal gave for it
    // alone, and in it the node that the person picked. An app's cameras have neither.
    int screen, over, pipewire;
    uint32_t node;
    struct pw_core *own;
    struct pw_registry *own_registry;
    struct spa_hook own_hook, own_registry_hook;
    struct stream *streams[MOST_STREAMS];
    int64_t bytes;
    time_t second;
    int opens;
    struct app *next;
};

static pthread_mutex_t once = PTHREAD_MUTEX_INITIALIZER;
static struct pw_thread_loop *thread;
static struct pw_loop *loop;
static struct pw_context *context;
// From here on the thread's own.
static struct pw_core *core;
static struct pw_registry *registry;
static struct spa_hook core_hook, registry_hook;
static struct spa_source *sweeper;
static int listed, asked_for, lost;
static struct camera cameras[MOST_CAMERAS];
static struct app *apps;
static unsigned last_handle;

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ll + t.tv_nsec;
}

// --- words to an app ---

// 0 if the app's queue is full, or it has gone.
static int say(struct app *app, const struct view_told *told, int file) {
    struct iovec part = {(void *)told, told->what == TOLD_CAMERA ? sizeof *told : VIEW_TOLD_HEAD};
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
    return sendmsg(app->socket, &message, MSG_DONTWAIT | MSG_NOSIGNAL) >= 0;
}

// What the app must hear to go on. One that does not read loses its socket, soon and not here.
static void must_say(struct app *app, const struct view_told *told, int file) {
    if (!say(app, told, file)) {
        app->full = 1;
        pw_loop_signal_event(loop, sweeper);
    }
}

// The helper's main loop hears that an app has begun or stopped to film.
static void tell_helper(struct app *app) {
    uint64_t one = 1;
    if (app->tell >= 0) (void)!write(app->tell, &one, sizeof one);
}

static void tell_cameras(struct app *app) {
    int count = 0;
    if (app->screen) return;
    for (int i = 0; i < MOST_CAMERAS; i++) {
        const struct camera *c = &cameras[i];
        struct view_told told = {.what = TOLD_CAMERA, .camera = i, .facing = c->facing};
        if (!c->global || !c->count) continue;
        // One line for each size, with the most pictures a second that any format has there.
        for (int w = 0; w < c->count; w++) {
            const struct way *way = &c->ways[w];
            int rate = way->rate.num ? (int)(way->rate.num / SPA_MAX(way->rate.denom, 1u)) : 30, k = 0;
            while (k < told.count &&
                   (told.modes[k].width != way->width || told.modes[k].height != way->height))
                k++;
            if (k == VIEW_MODES) continue;
            if (k == told.count) {
                told.modes[k] = (struct view_mode){way->width, way->height, 0};
                told.count++;
            }
            if (rate > told.modes[k].rate) told.modes[k].rate = rate;
        }
        must_say(app, &told, -1);
        count++;
    }
    must_say(app, &(struct view_told){.what = TOLD_LIST, .count = count}, -1);
    app->told = 1;
}

// --- streams ---

static void close_stream(struct app *app, int at, int error) {
    struct stream *s = app->streams[at];
    if (s->later) pw_loop_destroy_source(loop, s->later);
    s->held = NULL;
    if (s->stream) {
        // Destroying it says "unconnected", which is not news here, and would end a whole share of a screen.
        spa_hook_remove(&s->hook);
        pw_stream_destroy(s->stream);
    }
    if (s->memory) munmap(s->memory, (size_t)s->whole);
    app->bytes -= s->whole;
    app->streams[at] = NULL;
    must_say(app, &(struct view_told){.what = TOLD_CLOSED, .stream = s->number, .error = error}, -1);
    free(s);
    tell_helper(app);
}

static void close_all(struct app *app, int error) {
    for (int i = 0; i < MOST_STREAMS; i++) {
        if (app->streams[i]) close_stream(app, i, error);
    }
}

// Ends a stream from inside one of its own callbacks.
static void end_later(struct stream *s, int error) {
    if (!s->over) s->over = error;
    pw_loop_signal_event(loop, sweeper);
}

// The rows of one part of a picture. 0 if the camera's memory does not hold them.
static int copy_part(uint8_t *into, int into_line, const struct spa_data *d, uint32_t from_at, int from_line,
                     int bytes, int rows) {
    uint64_t end = (uint64_t)from_at + (uint64_t)from_line * (uint64_t)(rows - 1) + (uint64_t)bytes;
    const uint8_t *from = d->data;
    if (!from || from_line < bytes || end > d->maxsize) return 0;
    for (int y = 0; y < rows; y++)
        memcpy(into + (int64_t)y * into_line, from + from_at + (size_t)y * (size_t)from_line, (size_t)bytes);
    return 1;
}

// A picture of the camera's into the app's memory: the bytes used, or 0.
static int64_t copy_picture(const struct stream *s, uint8_t *into, const struct spa_buffer *b) {
    const struct spa_data *d = b->datas;
    int64_t at[3], size = view_layout(s->way.format, s->width, s->height, at, (int[3]){0});
    int line[3], w = s->width, h = s->height, pairs = (w + 1) / 2, half = (h + 1) / 2;
    view_layout(s->way.format, w, h, at, line);
    if (!b->n_datas || !d[0].data || !d[0].chunk || (d[0].chunk->flags & SPA_CHUNK_FLAG_CORRUPTED)) return 0;
    uint32_t offset = d[0].chunk->offset;
    int from = d[0].chunk->stride;
    if (s->way.format == VIEW_MJPG) {
        uint32_t used = d[0].chunk->size;
        if (!used || used > size || offset > d[0].maxsize || used > d[0].maxsize - offset) return 0;
        memcpy(into, (const uint8_t *)d[0].data + offset, used);
        return used;
    }
    if (s->way.format == VIEW_NV12 || s->way.format == VIEW_I420) {
        int flat = s->way.format == VIEW_NV12;
        if (from <= 0) from = w;
        if (!copy_part(into, line[0], &d[0], offset, from, w, h)) return 0;
        uint64_t next = offset + (uint64_t)from * (uint64_t)h;
        for (int p = 1; p < (flat ? 2 : 3); p++) {
            const struct spa_data *e = &d[0];
            int step = flat ? from : from / 2;
            uint64_t start = next;
            if (b->n_datas > (uint32_t)p && d[p].chunk && d[p].data) {
                e = &d[p];
                start = e->chunk->offset;
                if (e->chunk->stride > 0) step = e->chunk->stride;
            }
            if (start > UINT32_MAX ||
                !copy_part(into + at[p], line[p], e, (uint32_t)start, step, flat ? pairs * 2 : pairs, half))
                return 0;
            next = start + (uint64_t)step * (uint64_t)half;
        }
        return size;
    }
    int bytes = s->way.format == VIEW_YUY2 || s->way.format == VIEW_UYVY ? pairs * 4 : w * 4;
    if (from <= 0) from = bytes;
    return copy_part(into, line[0], &d[0], offset, from, bytes, h) ? size : 0;
}

static int shared_memory(struct stream *s);

static void send_picture(struct stream *s, struct pw_buffer *b) {
    if (s->ready && !s->over) {
        int place = 0;
        while (place < VIEW_PLACES && s->taken & 1u << place) place++;
        if (place < VIEW_PLACES) {
            int64_t used = copy_picture(s, s->memory + place * s->place_size, b->buffer);
            struct view_told told = {.what = TOLD_PICTURE, .stream = s->number, .place = place, .size = used,
                                     .full_range = s->full_range, .bt709 = s->bt709, .ns = now_ns()};
            // An app whose queue is full has not got this one, and so does not hold it.
            if (used > 0 && say(s->app, &told, -1)) s->taken |= 1u << place;
        } else if (now_ns() - s->returned_ns > LOOKS_AWAY_NS) {
            end_later(s, ETIME);
        }
    }
    pw_stream_queue_buffer(s->stream, b);
}

// The time of a screen's picture that was held back has come.
static void on_later(void *data, uint64_t expirations) {
    struct stream *s = data;
    struct pw_buffer *b = s->held;
    (void)expirations;
    if (!b) return;
    s->held = NULL;
    s->sent_ns = now_ns();
    send_picture(s, b);
}

static void on_process(void *data) {
    struct stream *s = data;
    struct pw_buffer *b = NULL, *next;
    // Only the newest counts.
    while ((next = pw_stream_dequeue_buffer(s->stream))) {
        if (b) pw_stream_queue_buffer(s->stream, b);
        b = next;
    }
    if (!b) return;
    if (s->app->screen) {
        int64_t wait = s->sent_ns + SCREEN_INTERVAL_NS - now_ns();
        if (s->held) pw_stream_queue_buffer(s->stream, s->held);
        s->held = NULL;
        // Too soon: held until its time, never dropped, as it may be the last for long.
        if (wait > 0) {
            struct timespec after = {0, (long)wait};
            s->held = b;
            pw_loop_update_timer(loop, s->later, &after, NULL, false);
            return;
        }
        s->sent_ns = now_ns();
    }
    send_picture(s, b);
}

static void on_remove_buffer(void *data, struct pw_buffer *b) {
    struct stream *s = data;
    if (s->held == b) s->held = NULL;
}

static void on_state(void *data, enum pw_stream_state old, enum pw_stream_state state, const char *error) {
    struct stream *s = data;
    (void)old;
    if (state == PW_STREAM_STATE_ERROR) {
        fprintf(stderr, "kite-droidd: %s: no %s: %s\n", s->app->id, s->app->screen ? "screen" : "camera",
                error ? error : "?");
        end_later(s, EBUSY);
    } else if (state == PW_STREAM_STATE_UNCONNECTED) {
        end_later(s, ENODEV);
    } else {
        return;
    }
    // What the person picked gives no pictures any more: the share is over.
    s->app->over |= s->app->screen;
}

// A screen's size is known only now, and changes when a shared window does: new memory, and word of it.
static void screen_sized(struct stream *s, const struct spa_video_info_raw *info) {
    enum view_format format = info->format == SPA_VIDEO_FORMAT_BGRx || info->format == SPA_VIDEO_FORMAT_BGRA
                                  ? VIEW_BGRX
                              : info->format == SPA_VIDEO_FORMAT_RGBx || info->format == SPA_VIDEO_FORMAT_RGBA
                                  ? VIEW_RGBX
                                  : VIEW_NONE;
    int64_t at[3];
    int line[3], file;
    int width = (int)info->size.width, height = (int)info->size.height;
    int64_t place = (view_layout(format, width, height, at, line) + 4095) & ~4095ll;
    s->full_range = 1;
    if (s->memory && format == s->way.format && width == s->way.width && height == s->way.height) return;
    if (s->memory) munmap(s->memory, (size_t)s->whole);
    s->app->bytes -= s->whole;
    s->memory = NULL;
    s->whole = 0;
    s->taken = 0;
    if (!place || s->app->bytes + place * VIEW_PLACES > MOST_BYTES_OF_APP) {
        end_later(s, ENOMEM);
        return;
    }
    s->way = (struct way){.format = format, .width = width, .height = height};
    s->width = width;
    s->height = height;
    s->place_size = place;
    s->whole = place * VIEW_PLACES;
    s->app->bytes += s->whole;
    file = shared_memory(s);
    if (file < 0) {
        end_later(s, -file);
        return;
    }
    must_say(s->app,
             &(struct view_told){.what = TOLD_OPEN, .stream = s->number, .width = width, .height = height,
                                 .format = (int32_t)format, .count = VIEW_PLACES, .size = place},
             file);
    close(file);
}

static void on_param(void *data, uint32_t id, const struct spa_pod *param) {
    struct stream *s = data;
    uint8_t room[512];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(room, sizeof room);
    const struct spa_pod *wanted;
    uint32_t type, subtype;
    if (id != SPA_PARAM_Format || !param) return;
    s->ready = 0;
    if (spa_format_parse(param, &type, &subtype) < 0 || type != SPA_MEDIA_TYPE_video) return;
    if (s->app->screen) {
        struct spa_video_info_raw info = {0};
        if (subtype != SPA_MEDIA_SUBTYPE_raw || spa_format_video_raw_parse(param, &info) < 0) return;
        screen_sized(s, &info);
        if (!s->memory || s->over) return;
    } else if (s->way.format == VIEW_MJPG) {
        struct spa_video_info_mjpg info = {0};
        if (subtype != SPA_MEDIA_SUBTYPE_mjpg || spa_format_video_mjpg_parse(param, &info) < 0) return;
        s->width = (int)info.size.width;
        s->height = (int)info.size.height;
        s->full_range = 1;
    } else {
        struct spa_video_info_raw info = {0};
        if (subtype != SPA_MEDIA_SUBTYPE_raw || spa_format_video_raw_parse(param, &info) < 0) return;
        if (info.format != s->way.spa) return;
        s->width = (int)info.size.width;
        s->height = (int)info.size.height;
        s->full_range = info.color_range == SPA_VIDEO_COLOR_RANGE_0_255;
        s->bt709 = info.color_matrix == SPA_VIDEO_COLOR_MATRIX_BT709;
    }
    // A camera's memory was made for this size, and the app was told it.
    if (s->width != s->way.width || s->height != s->way.height) {
        end_later(s, EIO);
        return;
    }
    wanted = spa_pod_builder_add_object(
        &builder, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers, SPA_PARAM_BUFFERS_buffers,
        SPA_POD_CHOICE_RANGE_Int(4, 2, 8), SPA_PARAM_BUFFERS_dataType,
        SPA_POD_CHOICE_FLAGS_Int(1 << SPA_DATA_MemFd | 1 << SPA_DATA_MemPtr));
    pw_stream_update_params(s->stream, &wanted, 1);
    s->ready = 1;
}

static const struct pw_stream_events stream_events = {
    PW_VERSION_STREAM_EVENTS,
    .state_changed = on_state,
    .param_changed = on_param,
    .process = on_process,
    .remove_buffer = on_remove_buffer,
};

// The way to film that costs least and gives the app what it asked for: the smallest pictures that are
// large enough, fast enough, and not packed as JPEG, in that order.
static const struct way *choose(const struct camera *c, int width, int height, int rate) {
    const struct way *best = NULL;
    int64_t least = INT64_MAX;
    for (int i = 0; i < c->count; i++) {
        const struct way *w = &c->ways[i];
        int64_t area = (int64_t)w->width * w->height;
        int fast = w->rate.num == 0 || (int64_t)w->rate.num >= (int64_t)(rate - 1) * w->rate.denom;
        int large = w->width >= width && w->height >= height;
        int64_t cost = large ? area : 2 * (int64_t)VIEW_WIDEST * VIEW_WIDEST - area;
        cost = cost * 2 + !fast;
        cost = cost * 16 + w->format;
        if (cost < least) {
            least = cost;
            best = w;
        }
    }
    return best;
}

static const struct spa_pod *format_of(struct spa_pod_builder *b, const struct way *w) {
    struct spa_rectangle size = {(uint32_t)w->width, (uint32_t)w->height};
    if (w->format == VIEW_MJPG) {
        return spa_pod_builder_add_object(b, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat,
                                          SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_video),
                                          SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_mjpg),
                                          SPA_FORMAT_VIDEO_size, SPA_POD_Rectangle(&size),
                                          SPA_FORMAT_VIDEO_framerate, SPA_POD_Fraction(&w->rate));
    }
    return spa_pod_builder_add_object(b, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat, SPA_FORMAT_mediaType,
                                      SPA_POD_Id(SPA_MEDIA_TYPE_video), SPA_FORMAT_mediaSubtype,
                                      SPA_POD_Id(SPA_MEDIA_SUBTYPE_raw), SPA_FORMAT_VIDEO_format,
                                      SPA_POD_Id(w->spa), SPA_FORMAT_VIDEO_size, SPA_POD_Rectangle(&size),
                                      SPA_FORMAT_VIDEO_framerate, SPA_POD_Fraction(&w->rate));
}

static int connect_stream(struct stream *s, const struct camera *c) {
    uint8_t room[1024];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(room, sizeof room);
    const struct spa_pod *format = format_of(&builder, &s->way);
    s->stream = pw_stream_new(
        core, s->app->name,
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Video", PW_KEY_MEDIA_CATEGORY, "Capture", PW_KEY_MEDIA_ROLE,
                          "Camera", PW_KEY_APP_NAME, s->app->name, PW_KEY_APP_ID, s->app->id,
                          PW_KEY_NODE_NAME, s->app->id, PW_KEY_NODE_DESCRIPTION, s->app->name,
                          PW_KEY_TARGET_OBJECT, c->serial, NULL));
    if (!s->stream) return -ENOMEM;
    pw_stream_add_listener(s->stream, &s->hook, &stream_events, s);
    // T34: a converter would be put in between, which not every desktop has.
    return pw_stream_connect(s->stream, PW_DIRECTION_INPUT, PW_ID_ANY,
                             PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS |
                                 PW_STREAM_FLAG_DONT_RECONNECT | PW_STREAM_FLAG_NO_CONVERT,
                             &format, 1);
}

// Any of the four ways a screen comes in memory, at any size, and only as often as it changes.
static int connect_screen(struct stream *s) {
    uint8_t room[1024];
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(room, sizeof room);
    struct spa_rectangle usual = {1920, 1080}, least = {16, 16}, most = {VIEW_WIDEST, VIEW_WIDEST};
    struct spa_fraction changes = {0, 1}, one = {1, 1}, rate = {SCREEN_RATE, 1}, fastest = {1000, 1};
    const struct spa_pod *format = spa_pod_builder_add_object(
        &b, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat, SPA_FORMAT_mediaType,
        SPA_POD_Id(SPA_MEDIA_TYPE_video), SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_raw),
        SPA_FORMAT_VIDEO_format,
        SPA_POD_CHOICE_ENUM_Id(5, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_RGBx,
                               SPA_VIDEO_FORMAT_BGRA, SPA_VIDEO_FORMAT_RGBA),
        SPA_FORMAT_VIDEO_size, SPA_POD_CHOICE_RANGE_Rectangle(&usual, &least, &most),
        SPA_FORMAT_VIDEO_framerate, SPA_POD_CHOICE_RANGE_Fraction(&changes, &changes, &fastest),
        SPA_FORMAT_VIDEO_maxFramerate,
        SPA_POD_CHOICE_RANGE_Fraction(&rate, &one, &rate));
    s->stream = pw_stream_new(
        s->app->own, s->app->name,
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Video", PW_KEY_MEDIA_CATEGORY, "Capture", PW_KEY_MEDIA_ROLE,
                          "Screen", PW_KEY_APP_NAME, s->app->name, PW_KEY_APP_ID, s->app->id,
                          PW_KEY_NODE_NAME, s->app->id, PW_KEY_NODE_DESCRIPTION, s->app->name, NULL));
    if (!s->stream) return -ENOMEM;
    pw_stream_add_listener(s->stream, &s->hook, &stream_events, s);
    // The node's number is the one the portal gave, in the connection it gave.
    return pw_stream_connect(s->stream, PW_DIRECTION_INPUT, s->app->node,
                             PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS |
                                 PW_STREAM_FLAG_DONT_RECONNECT | PW_STREAM_FLAG_NO_CONVERT,
                             &format, 1);
}

static int find(const struct app *app, uint32_t number) {
    for (int i = 0; i < MOST_STREAMS; i++) {
        if (app->streams[i] && app->streams[i]->number == number) return i;
    }
    return -1;
}

// Memory that the app can read and nobody can shorten: one that could would end us.
static int shared_memory(struct stream *s) {
    int file = memfd_create("kite-droid camera", MFD_CLOEXEC | MFD_ALLOW_SEALING), res;
    if (file < 0) return -errno;
    if (ftruncate(file, s->whole) == 0) {
        void *at = mmap(NULL, (size_t)s->whole, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
        // F_SEAL_FUTURE_WRITE: ours stays writable, the app's is not.
        if (at != MAP_FAILED) s->memory = at;
        if (at != MAP_FAILED &&
            fcntl(file, F_ADD_SEALS,
                  F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_FUTURE_WRITE | F_SEAL_SEAL) == 0)
            return file;
    }
    res = -errno;
    close(file);
    return res;
}

static int open_stream(struct app *app, const struct view_asked *asked) {
    struct timespec t;
    struct stream *s;
    struct camera *c;
    const struct way *way;
    int64_t at[3];
    int line[3], file, res, free_at = 0;
    clock_gettime(CLOCK_MONOTONIC, &t);
    if (app->second != t.tv_sec) app->opens = 0;
    app->second = t.tv_sec;
    if (++app->opens > OPENS_A_SECOND) return -EAGAIN;
    if (!app->allowed) return -EACCES;
    if (app->screen) {
        // One picture of the screen at a time. Which screen is the person's pick, not the app's.
        if (!asked->stream || app->streams[0]) return -EMFILE;
        if (!app->own || app->over) return -ENODEV;
        s = calloc(1, sizeof *s);
        if (!s) return -ENOMEM;
        s->app = app;
        s->number = asked->stream;
        s->returned_ns = now_ns();
        app->streams[0] = s;
        res = connect_screen(s);
        if (res < 0) {
            if (s->stream) pw_stream_destroy(s->stream);
            app->streams[0] = NULL;
            free(s);
            return res;
        }
        s->later = pw_loop_add_timer(loop, on_later, s);
        if (!s->later) {
            spa_hook_remove(&s->hook);
            pw_stream_destroy(s->stream);
            app->streams[0] = NULL;
            free(s);
            return -ENOMEM;
        }
        // TOLD_OPEN follows when the size is known.
        tell_helper(app);
        return 0;
    }
    while (free_at < MOST_STREAMS && app->streams[free_at]) free_at++;
    if (free_at == MOST_STREAMS) return -EMFILE;
    if (!asked->stream || find(app, asked->stream) >= 0 || asked->width < 1 || asked->height < 1 ||
        asked->width > VIEW_WIDEST || asked->height > VIEW_WIDEST || asked->rate < 1 || asked->rate > 1000)
        return -EINVAL;
    if (asked->camera < 0 || asked->camera >= MOST_CAMERAS || !core || lost) return -ENODEV;
    c = &cameras[asked->camera];
    if (!c->global || !(way = choose(c, asked->width, asked->height, asked->rate))) return -ENODEV;
    s = calloc(1, sizeof *s);
    if (!s) return -ENOMEM;
    s->app = app;
    s->number = asked->stream;
    s->global = c->global;
    s->way = *way;
    s->returned_ns = now_ns();
    s->place_size = (view_layout(way->format, way->width, way->height, at, line) + 4095) & ~4095ll;
    s->whole = s->place_size * VIEW_PLACES;
    if (app->bytes + s->whole > MOST_BYTES_OF_APP) {
        free(s);
        return -ENOMEM;
    }
    app->bytes += s->whole;
    app->streams[free_at] = s;
    file = shared_memory(s);
    res = file < 0 ? file : connect_stream(s, c);
    if (res < 0) {
        if (file >= 0) close(file);
        if (s->stream) pw_stream_destroy(s->stream);
        if (s->memory) munmap(s->memory, (size_t)s->whole);
        app->bytes -= s->whole;
        app->streams[free_at] = NULL;
        free(s);
        return res;
    }
    must_say(app,
             &(struct view_told){.what = TOLD_OPEN, .stream = s->number, .camera = asked->camera,
                                 .width = way->width, .height = way->height, .format = (int32_t)way->format,
                                 .count = VIEW_PLACES, .size = s->place_size},
             file);
    close(file);
    tell_helper(app);
    return 0;
}

// --- which cameras there are ---

// A webcam at a cable can face anywhere; what is built into the computer faces the person.
static int facing_of(const struct spa_dict *props) {
    const char *said = spa_dict_lookup(props, "api.libcamera.location");
    const char *path = spa_dict_lookup(props, "api.v4l2.path");
    char file[128], word[16] = "";
    FILE *f;
    if (said) return !strcmp(said, "back") ? FACING_AWAY : !strcmp(said, "external") ? FACING_ANYWHERE : 0;
    if (!path || strncmp(path, "/dev/", 5) || strchr(path + 5, '/')) return FACING_PERSON;
    snprintf(file, sizeof file, "/sys/class/video4linux/%.32s/device/../removable", path + 5);
    if ((f = fopen(file, "re"))) {
        if (!fgets(word, sizeof word, f)) word[0] = 0;
        fclose(f);
    }
    return !strncmp(word, "removable", 9) ? FACING_ANYWHERE : FACING_PERSON;
}

static void tell_all(void) {
    for (struct app *app = apps; app; app = app->next) tell_cameras(app);
}

// Is every camera's list of sizes complete? Then the apps hear of them.
static void on_done(void *data, uint32_t id, int seq) {
    (void)data;
    if (id != PW_ID_CORE || seq != asked_for) return;
    for (int i = 0; i < MOST_CAMERAS; i++) cameras[i].known = 1;
    listed = 1;
    tell_all();
}

static void ask_for_the_end(void) {
    asked_for = pw_core_sync(core, PW_ID_CORE, 0);
}

static enum view_format format_named(uint32_t spa) {
    switch (spa) {
        case SPA_VIDEO_FORMAT_NV12: return VIEW_NV12;
        case SPA_VIDEO_FORMAT_I420: return VIEW_I420;
        case SPA_VIDEO_FORMAT_YUY2: return VIEW_YUY2;
        case SPA_VIDEO_FORMAT_UYVY: return VIEW_UYVY;
        case SPA_VIDEO_FORMAT_RGBx:
        case SPA_VIDEO_FORMAT_RGBA: return VIEW_RGBX;
        case SPA_VIDEO_FORMAT_BGRx:
        case SPA_VIDEO_FORMAT_BGRA: return VIEW_BGRX;
        default: return VIEW_NONE;
    }
}

static void add_way(struct camera *c, struct way way) {
    if (way.width < 16 || way.height < 16 || way.width > VIEW_WIDEST || way.height > VIEW_WIDEST) return;
    for (int i = 0; i < c->count; i++) {
        struct way *w = &c->ways[i];
        if (w->spa == way.spa && w->format == way.format && w->width == way.width &&
            w->height == way.height) {
            if ((uint64_t)way.rate.num * w->rate.denom > (uint64_t)w->rate.num * way.rate.denom)
                w->rate = way.rate;
            return;
        }
    }
    if (c->count < MOST_WAYS) c->ways[c->count++] = way;
}

// A property's values: one, or those to choose from, the first of which is the one it has by itself.
static const void *values_of(const struct spa_pod *format, uint32_t key, uint32_t type, uint32_t *count,
                             uint32_t *kind) {
    const struct spa_pod_prop *prop = spa_pod_find_prop(format, NULL, key);
    const struct spa_pod *value;
    *count = 0;
    if (!prop) return NULL;
    value = spa_pod_get_values(&prop->value, count, kind);
    if (!value || value->type != type) {
        *count = 0;
        return NULL;
    }
    return SPA_POD_BODY_CONST(value);
}

static void on_node_param(void *data, int seq, uint32_t id, uint32_t index, uint32_t next,
                          const struct spa_pod *param) {
    struct camera *c = data;
    uint32_t type, subtype, formats, sizes, rates, kind, size_kind, rate_kind;
    const uint32_t *format;
    const struct spa_rectangle *size;
    const struct spa_fraction *rate;
    static const struct spa_rectangle usual[] = {{640, 480}, {1280, 720}, {1920, 1080}};
    (void)seq;
    (void)index;
    (void)next;
    if (id != SPA_PARAM_EnumFormat || !param || spa_format_parse(param, &type, &subtype) < 0) return;
    if (type != SPA_MEDIA_TYPE_video) return;
    // Some nodes tell their sizes only after the round trip that was to be the end of them.
    if (c->known) {
        c->known = 0;
        ask_for_the_end();
    }
    if (subtype != SPA_MEDIA_SUBTYPE_raw && subtype != SPA_MEDIA_SUBTYPE_mjpg) return;
    format = values_of(param, SPA_FORMAT_VIDEO_format, SPA_TYPE_Id, &formats, &kind);
    size = values_of(param, SPA_FORMAT_VIDEO_size, SPA_TYPE_Rectangle, &sizes, &size_kind);
    rate = values_of(param, SPA_FORMAT_VIDEO_framerate, SPA_TYPE_Fraction, &rates, &rate_kind);
    if (subtype == SPA_MEDIA_SUBTYPE_mjpg) formats = 1;
    if (!sizes) return;
    struct spa_fraction fastest = {0, 1};
    for (uint32_t i = 0; rate && i < rates; i++) {
        // Nobody looks at more than 60 a second, and a range may say "any".
        if (!rate[i].denom || rate[i].num > 60ull * rate[i].denom) continue;
        if ((uint64_t)rate[i].num * fastest.denom > (uint64_t)fastest.num * rate[i].denom) fastest = rate[i];
    }
    for (uint32_t f = 0; f < formats; f++) {
        struct way way = {.format = VIEW_MJPG, .rate = fastest};
        if (subtype == SPA_MEDIA_SUBTYPE_raw) {
            way.spa = format[f];
            way.format = format_named(format[f]);
            if (way.format == VIEW_NONE) continue;
        }
        if ((size_kind == SPA_CHOICE_Range || size_kind == SPA_CHOICE_Step) && sizes >= 3) {
            for (size_t i = 0; i < SPA_N_ELEMENTS(usual); i++) {
                if (usual[i].width < size[1].width || usual[i].height < size[1].height ||
                    usual[i].width > size[2].width || usual[i].height > size[2].height)
                    continue;
                way.width = (int)usual[i].width;
                way.height = (int)usual[i].height;
                add_way(c, way);
            }
            sizes = 1;
        }
        for (uint32_t i = 0; i < sizes; i++) {
            way.width = (int)SPA_MIN(size[i].width, 100000u);
            way.height = (int)SPA_MIN(size[i].height, 100000u);
            add_way(c, way);
        }
    }
}

static const struct pw_node_events node_events = {
    PW_VERSION_NODE_EVENTS,
    .param = on_node_param,
};

static void on_global(void *data, uint32_t id, uint32_t permissions, const char *type, uint32_t version,
                      const struct spa_dict *props) {
    const char *class, *role, *serial;
    struct camera *c = NULL;
    (void)data;
    (void)permissions;
    (void)version;
    if (!props || strcmp(type, PW_TYPE_INTERFACE_Node)) return;
    class = spa_dict_lookup(props, PW_KEY_MEDIA_CLASS);
    role = spa_dict_lookup(props, PW_KEY_MEDIA_ROLE);
    serial = spa_dict_lookup(props, PW_KEY_OBJECT_SERIAL);
    // A shared screen is a video source too.
    if (!class || strcmp(class, "Video/Source") || !role || strcmp(role, "Camera") || !serial) return;
    for (int i = 0; i < MOST_CAMERAS && !c; i++) {
        if (!cameras[i].global) c = &cameras[i];
    }
    if (!c) return;
    memset(c, 0, sizeof *c);
    c->node = pw_registry_bind(registry, id, type, PW_VERSION_NODE, 0);
    if (!c->node) return;
    c->global = id;
    snprintf(c->serial, sizeof c->serial, "%s", serial);
    c->facing = facing_of(props);
    pw_node_add_listener(c->node, &c->hook, &node_events, c);
    pw_node_enum_params(c->node, 0, SPA_PARAM_EnumFormat, 0, UINT32_MAX, NULL);
    ask_for_the_end();
}

static void forget_camera(struct camera *c) {
    uint32_t global = c->global;
    if (c->node) {
        spa_hook_remove(&c->hook);
        pw_proxy_destroy((struct pw_proxy *)c->node);
    }
    memset(c, 0, sizeof *c);
    for (struct app *app = apps; app; app = app->next) {
        for (int i = 0; i < MOST_STREAMS; i++) {
            if (app->streams[i] && app->streams[i]->global == global) end_later(app->streams[i], ENODEV);
        }
    }
}

static void on_global_gone(void *data, uint32_t id) {
    (void)data;
    for (int i = 0; i < MOST_CAMERAS; i++) {
        if (cameras[i].global != id) continue;
        forget_camera(&cameras[i]);
        if (listed) tell_all();
    }
}

static const struct pw_registry_events registry_events = {
    PW_VERSION_REGISTRY_EVENTS,
    .global = on_global,
    .global_remove = on_global_gone,
};

static void on_core_error(void *data, uint32_t id, int seq, int res, const char *message) {
    (void)data;
    (void)seq;
    (void)message;
    if (id == PW_ID_CORE && res == -EPIPE) {
        lost = 1;
        pw_loop_signal_event(loop, sweeper);
    }
}

static const struct pw_core_events core_events = {
    PW_VERSION_CORE_EVENTS,
    .done = on_done,
    .error = on_core_error,
};

// PipeWire has ended, or no app is left that could ask: nothing of it stays connected.
static void disconnect(void) {
    if (!core) return;
    for (struct app *app = apps; app; app = app->next) {
        if (!app->screen) close_all(app, ENODEV);
    }
    for (int i = 0; i < MOST_CAMERAS; i++) {
        if (cameras[i].global) forget_camera(&cameras[i]);
    }
    spa_hook_remove(&registry_hook);
    pw_proxy_destroy((struct pw_proxy *)registry);
    spa_hook_remove(&core_hook);
    pw_core_disconnect(core);
    core = NULL;
    registry = NULL;
    listed = lost = 0;
}

static void connect_core(void) {
    if (core) return;
    core = pw_context_connect(context, NULL, 0);
    if (!core) return;
    spa_zero(core_hook);
    spa_zero(registry_hook);
    pw_core_add_listener(core, &core_hook, &core_events, NULL);
    registry = pw_core_get_registry(core, PW_VERSION_REGISTRY, 0);
    pw_registry_add_listener(registry, &registry_hook, &registry_events, NULL);
    ask_for_the_end();
}

// --- shared screens ---

static void on_share_error(void *data, uint32_t id, int seq, int res, const char *message) {
    struct app *app = data;
    (void)seq;
    (void)message;
    if (id == PW_ID_CORE && res == -EPIPE) {
        app->over = 1;
        pw_loop_signal_event(loop, sweeper);
    }
}

static void on_share_global_gone(void *data, uint32_t id) {
    struct app *app = data;
    // T38: the desktop or the person ended the share at the other end.
    if (id == app->node) {
        app->over = 1;
        pw_loop_signal_event(loop, sweeper);
    }
}

static const struct pw_core_events share_core_events = {
    PW_VERSION_CORE_EVENTS,
    .error = on_share_error,
};

static const struct pw_registry_events share_registry_events = {
    PW_VERSION_REGISTRY_EVENTS,
    .global_remove = on_share_global_gone,
};

// `app->pipewire` is the portal's socket, which is PipeWire's from here on.
static int join_share(struct app *app) {
    app->own = pw_context_connect_fd(context, app->pipewire, NULL, 0);
    app->pipewire = -1;
    if (!app->own) return 0;
    pw_core_add_listener(app->own, &app->own_hook, &share_core_events, app);
    app->own_registry = pw_core_get_registry(app->own, PW_VERSION_REGISTRY, 0);
    pw_registry_add_listener(app->own_registry, &app->own_registry_hook, &share_registry_events, app);
    return 1;
}

static void leave_share(struct app *app) {
    if (app->pipewire >= 0) close(app->pipewire);
    if (!app->own) return;
    spa_hook_remove(&app->own_registry_hook);
    pw_proxy_destroy((struct pw_proxy *)app->own_registry);
    spa_hook_remove(&app->own_hook);
    pw_core_disconnect(app->own);
    app->own = NULL;
}

// --- apps ---

static void end_app(struct app *app) {
    struct app **at = &apps;
    while (*at && *at != app) at = &(*at)->next;
    if (*at) *at = app->next;
    close_all(app, EPIPE);
    leave_share(app);
    pw_loop_destroy_source(loop, app->source);  // and the socket
    // The helper's main loop learns that a share is over, whoever ended it.
    tell_helper(app);
    if (app->tell >= 0) close(app->tell);
    free(app->id);
    free(app->name);
    free(app);
    for (app = apps; app && app->screen; app = app->next) {}
    if (!app) disconnect();
}

// What could not be done where it was noticed.
static void on_sweep(void *data, uint64_t count) {
    (void)data;
    (void)count;
    if (lost) {
        disconnect();
        tell_all();
    }
    for (struct app *app = apps, *next; app; app = next) {
        next = app->next;
        for (int i = 0; i < MOST_STREAMS; i++) {
            if (app->streams[i] && app->streams[i]->over) close_stream(app, i, app->streams[i]->over);
        }
        if (app->full || app->over) {
            end_app(app);
            if (!apps) return;
        }
    }
}

static void look(struct app *app) {
    if (app->screen) return;
    connect_core();
    if (listed || !core) tell_cameras(app);
}

static void on_app(void *data, int socket, uint32_t mask) {
    struct app *app = data;
    // A few at a time, so that no app keeps the others waiting.
    for (int i = 0; i < 16; i++) {
        struct view_asked asked;
        // Files that an app sends along are not taken: there is no room for them.
        ssize_t got = recv(socket, &asked, sizeof asked, MSG_DONTWAIT | MSG_TRUNC);
        int at, res;
        if (got < 0 && (errno == EAGAIN || errno == EINTR)) break;
        if (got != sizeof asked) {
            end_app(app);
            return;
        }
        if (asked.what == ASK_LOOK) {
            look(app);
        } else if (asked.what == ASK_OPEN) {
            res = open_stream(app, &asked);
            if (res < 0)
                must_say(app, &(struct view_told){.what = TOLD_OPEN, .stream = asked.stream, .error = -res},
                         -1);
        } else if ((at = find(app, asked.stream)) >= 0) {
            struct stream *s = app->streams[at];
            if (asked.what == ASK_CLOSE) {
                close_stream(app, at, 0);
            } else if (asked.what == ASK_RETURN && asked.camera >= 0 && asked.camera < VIEW_PLACES) {
                s->taken &= ~(1u << asked.camera);
                s->returned_ns = now_ns();
            }
        }
    }
    if (mask & (SPA_IO_HUP | SPA_IO_ERR)) end_app(app);
}

static int started(void) {
    if (thread) return 1;
    pw_init(NULL, NULL);
    thread = pw_thread_loop_new("camera", NULL);
    if (!thread) return 0;
    loop = pw_thread_loop_get_loop(thread);
    context = pw_context_new(loop, pw_properties_new(PW_KEY_CONFIG_NAME, "client.conf", NULL), 0);
    sweeper = pw_loop_add_event(loop, on_sweep, NULL);
    if (!context || !sweeper || pw_thread_loop_start(thread)) {
        if (context) pw_context_destroy(context);
        pw_thread_loop_destroy(thread);
        context = NULL;
        thread = NULL;
        return 0;
    }
    return 1;
}

// What the helper's main thread wants done is done on the thread of the streams: one that is destroyed from
// another thread may still have a picture waiting there, and it ends us (T200).
struct errand {
    unsigned handle;
    int allowed, count;
    struct app *app;
};

static struct app *app_of(unsigned handle) {
    struct app *app = apps;
    while (app && app->handle != handle) app = app->next;
    return app;
}

static int do_begin(struct spa_loop *on, bool async, uint32_t seq, const void *data, size_t size,
                    void *user) {
    struct app *app = ((struct errand *)user)->app;
    (void)on, (void)async, (void)seq, (void)data, (void)size;
    app->handle = ++last_handle;
    app->next = apps;
    apps = app;
    app->source =
        pw_loop_add_io(loop, app->socket, SPA_IO_IN | SPA_IO_HUP | SPA_IO_ERR, true, on_app, app);
    if (!app->source) abort();
    ((struct errand *)user)->handle = app->handle;
    if (app->screen && !join_share(app)) {
        app->over = 1;
        pw_loop_signal_event(loop, sweeper);
    }
    look(app);
    return 0;
}

static int do_there(struct spa_loop *on, bool async, uint32_t seq, const void *data, size_t size,
                    void *user) {
    struct errand *errand = user;
    struct app *app = app_of(errand->handle);
    (void)on, (void)async, (void)seq, (void)data, (void)size;
    errand->count = app && !app->over && !app->full;
    return 0;
}

static int do_allow(struct spa_loop *on, bool async, uint32_t seq, const void *data, size_t size,
                    void *user) {
    struct errand *errand = user;
    struct app *app = app_of(errand->handle);
    (void)on, (void)async, (void)seq, (void)data, (void)size;
    if (!app) return 0;
    app->allowed = errand->allowed;
    if (!app->allowed) close_all(app, EACCES);
    return 0;
}

static int do_count(struct spa_loop *on, bool async, uint32_t seq, const void *data, size_t size,
                    void *user) {
    struct errand *errand = user;
    struct app *app = app_of(errand->handle);
    (void)on, (void)async, (void)seq, (void)data, (void)size;
    for (int i = 0; app && i < MOST_STREAMS; i++) errand->count += app->streams[i] != NULL;
    return 0;
}

static int do_end(struct spa_loop *on, bool async, uint32_t seq, const void *data, size_t size, void *user) {
    struct app *app = app_of(((struct errand *)user)->handle);
    (void)on, (void)async, (void)seq, (void)data, (void)size;
    if (app) end_app(app);
    return 0;
}

// The lock is PipeWire's rule for a call that waits; it is let go of meanwhile.
static void send_out(spa_invoke_func_t what, struct errand *errand) {
    pw_thread_loop_lock(thread);
    pw_loop_invoke(loop, what, 0, NULL, 0, true, errand);
    pw_thread_loop_unlock(thread);
}

// A socket on which one app asks for cameras: its end, which goes to the app, or a negative errno. `tell` is
// an eventfd that hears when the app begins and stops to film; it stays the caller's. `*handle` is the app
// for the functions below. It may not film before kd_view_allow.
static int begin(const char *id, const char *name, int tell, int pipewire, uint32_t node, unsigned *handle) {
    struct errand errand = {0};
    struct app *app;
    int ends[2], ready;
    pthread_mutex_lock(&once);
    ready = started();
    pthread_mutex_unlock(&once);
    if (!ready || socketpair(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0, ends)) {
        ready = ready ? -errno : -ENOSYS;
        if (pipewire >= 0) close(pipewire);
        return ready;
    }
    app = calloc(1, sizeof *app);
    if (!app || !(app->id = strdup(id)) || !(app->name = strdup(name))) abort();
    app->socket = ends[0];
    app->screen = pipewire >= 0;
    app->pipewire = pipewire;
    app->node = node;
    app->tell = tell < 0 ? -1 : fcntl(tell, F_DUPFD_CLOEXEC, 0);
    errand.app = app;
    send_out(do_begin, &errand);
    *handle = errand.handle;
    return ends[1];
}

EXPORT int kd_view_for(const char *id, const char *name, int tell, unsigned *handle) {
    return begin(id, name, tell, -1, 0, handle);
}

// As kd_view_for, for one share of the screen: `pipewire` is the socket that the desktop's portal gave, which
// is ours from here on, and `node` what the person picked. The share is over when the socket hangs up.
EXPORT int kd_view_screen(const char *id, const char *name, int tell, int pipewire, uint32_t node,
                          unsigned *handle) {
    if (pipewire < 0) return -EBADF;
    return begin(id, name, tell, pipewire, node, handle);
}

// Is what kd_view_for or kd_view_screen began still there?
EXPORT int kd_view_there(unsigned handle) {
    struct errand errand = {.handle = handle};
    if (thread) send_out(do_there, &errand);
    return errand.count;
}

// May the app film from now on? Where it may not, its cameras are closed when this returns.
EXPORT void kd_view_allow(unsigned handle, int allowed) {
    struct errand errand = {.handle = handle, .allowed = allowed};
    if (thread) send_out(do_allow, &errand);
}

// How many cameras it films with now.
EXPORT int kd_view_filming(unsigned handle) {
    struct errand errand = {.handle = handle};
    if (thread) send_out(do_count, &errand);
    return errand.count;
}

// The app has ended. Its socket may live on in a process it started.
EXPORT void kd_view_end(unsigned handle) {
    struct errand errand = {.handle = handle};
    if (thread) send_out(do_end, &errand);
}
