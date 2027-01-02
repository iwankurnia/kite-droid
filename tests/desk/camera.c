// The made-up camera of the tests: a PipeWire node that says what a webcam's node says and gives pictures out
// of files. For the tests' own PipeWire alone.
//
//   camera NAME FORMAT:WIDTHxHEIGHT@RATE:FILE ...      FORMAT: nv12, i420, yuy2, bgrx or mjpg
//
// Every picture is the file's, but for a square of 16 x 16 at the top left of an unpacked one, which is light
// and dark in turn: so a test sees that they move.
//
// SIGUSR1: the next of the formats is the only one from now on, as when a shared window changes its size.
// SIGUSR2: what the next pictures say of their place in the memory is wrong, each in another way.
#define _GNU_SOURCE
#include <pipewire/pipewire.h>
#include <signal.h>
#include <spa/param/video/format-utils.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>

enum { MOST = 8 };

static struct kind {
    const char *name;
    uint32_t spa;
    int bytes, line;  // of a whole picture, in halves of a byte a pixel; of a line, in bytes a pixel
} kinds[] = {
    {"nv12", SPA_VIDEO_FORMAT_NV12, 3, 1}, {"i420", SPA_VIDEO_FORMAT_I420, 3, 1},
    {"yuy2", SPA_VIDEO_FORMAT_YUY2, 4, 2}, {"bgrx", SPA_VIDEO_FORMAT_BGRx, 8, 4},
    {"mjpg", 0, 4, 0},
};

struct way {
    struct kind *kind;
    unsigned width, height, rate;
    uint8_t *picture;
    size_t size;
};

static struct way ways[MOST];
static int count;
static struct way *now;
static struct pw_main_loop *loop;
static struct pw_stream *stream;
static struct spa_source *timer;
static unsigned number;
static const struct spa_pod *formats[MOST];
static int only, lies;

// Offset, size and stride, none of which fits the memory.
static const struct spa_chunk wrong[] = {
    {.offset = UINT32_MAX, .size = 4096, .stride = 4}, {.offset = 0, .size = UINT32_MAX, .stride = INT32_MAX},
    {.offset = 4096, .size = 0, .stride = 0},          {.offset = 0, .size = 4096, .stride = INT32_MIN},
    {.offset = 1, .size = 4096, .stride = -1},         {.offset = UINT32_MAX - 3, .size = 1, .stride = 0},
};

static void on_process(void *data) {
    struct pw_buffer *b = pw_stream_dequeue_buffer(stream);
    (void)data;
    if (!b) return;
    struct spa_data *d = b->buffer->datas;
    if (now && d[0].data && d[0].maxsize >= now->size) {
        unsigned line = now->width * (unsigned)now->kind->line;
        memcpy(d[0].data, now->picture, now->size);
        for (unsigned y = 0; line && y < 16; y++)
            memset((uint8_t *)d[0].data + y * line, number & 8 ? 220 : 30, 16u * (unsigned)now->kind->line);
        number++;
        d[0].chunk->offset = 0;
        d[0].chunk->size = (uint32_t)now->size;
        d[0].chunk->stride = (int32_t)line;
        if (lies > 0) *d[0].chunk = wrong[--lies];
    }
    pw_stream_queue_buffer(stream, b);
}

static void on_timer(void *data, uint64_t times) {
    (void)data;
    (void)times;
    pw_stream_trigger_process(stream);
}

static void on_state(void *data, enum pw_stream_state old, enum pw_stream_state state, const char *error) {
    struct timespec every = {0};
    (void)data;
    (void)old;
    if (error) fprintf(stderr, "camera: %s\n", error);
    if (state == PW_STREAM_STATE_STREAMING && now) every.tv_nsec = 1000000000 / now->rate;
    pw_loop_update_timer(pw_main_loop_get_loop(loop), timer, &every, &every, false);
    // The tests read it: does somebody film?
    printf("%s\n", state == PW_STREAM_STATE_STREAMING ? "on" : "off");
    fflush(stdout);
}

static void on_param(void *data, uint32_t id, const struct spa_pod *param) {
    uint32_t type, subtype;
    uint8_t room[512];
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(room, sizeof room);
    struct spa_video_info info = {0};
    (void)data;
    if (id != SPA_PARAM_Format) return;
    now = NULL;
    if (!param || spa_format_parse(param, &type, &subtype) < 0) return;
    if (subtype == SPA_MEDIA_SUBTYPE_mjpg)
        spa_format_video_mjpg_parse(param, &info.info.mjpg);
    else
        spa_format_video_raw_parse(param, &info.info.raw);
    for (int i = 0; i < count; i++) {
        struct way *w = &ways[i];
        int packed = !w->kind->spa;
        struct spa_rectangle size = packed ? info.info.mjpg.size : info.info.raw.size;
        if (packed != (subtype == SPA_MEDIA_SUBTYPE_mjpg) || size.width != w->width
            || size.height != w->height)
            continue;
        if (packed || w->kind->spa == info.info.raw.format) now = w;
    }
    if (!now) return;
    printf("filming %s %ux%u\n", now->kind->name, now->width, now->height);
    const struct spa_pod *wanted = spa_pod_builder_add_object(
        &b, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers, SPA_PARAM_BUFFERS_buffers,
        SPA_POD_CHOICE_RANGE_Int(4, 2, 8), SPA_PARAM_BUFFERS_blocks, SPA_POD_Int(1), SPA_PARAM_BUFFERS_size,
        SPA_POD_Int((int)(now->width * now->height * (unsigned)now->kind->bytes / 2)),
        SPA_PARAM_BUFFERS_stride, SPA_POD_Int((int)now->width * now->kind->line), SPA_PARAM_BUFFERS_dataType,
        SPA_POD_CHOICE_FLAGS_Int(1 << SPA_DATA_MemFd));
    pw_stream_update_params(stream, &wanted, 1);
}

static const struct pw_stream_events events = {
    PW_VERSION_STREAM_EVENTS,
    .state_changed = on_state,
    .param_changed = on_param,
    .process = on_process,
};

static int parse(const char *word, struct way *w) {
    char kind[8], file[512];
    if (sscanf(word, "%7[^:]:%ux%u@%u:%511s", kind, &w->width, &w->height, &w->rate, file) != 5) return 0;
    for (size_t i = 0; i < SPA_N_ELEMENTS(kinds); i++) {
        if (!strcmp(kinds[i].name, kind)) w->kind = &kinds[i];
    }
    FILE *f = fopen(file, "rb");
    if (!w->kind || !f) return 0;
    size_t whole = (size_t)w->width * w->height * (size_t)w->kind->bytes / 2;
    w->picture = calloc(1, whole);
    w->size = fread(w->picture, 1, whole, f);
    fclose(f);
    return w->size > 0 && (!w->kind->spa || w->size == whole);
}

static void on_resize(void *data, int signal) {
    (void)data;
    (void)signal;
    only = (only + 1) % count;
    pw_stream_update_params(stream, &formats[only], 1);
}

static void on_lie(void *data, int signal) {
    (void)data;
    (void)signal;
    lies = (int)SPA_N_ELEMENTS(wrong);
}

int main(int argc, char **argv) {
    uint8_t room[8192];
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(room, sizeof room);
    for (int i = 2; i < argc && count < MOST; i++) {
        struct way *w = &ways[count];
        if (!parse(argv[i], w)) {
            fprintf(stderr, "camera: cannot use %s\n", argv[i]);
            return 2;
        }
        struct spa_rectangle size = {w->width, w->height};
        struct spa_fraction rate = {w->rate, 1};
        struct spa_pod_frame frame;
        spa_pod_builder_push_object(&b, &frame, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat);
        spa_pod_builder_add(&b, SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_video),
                            SPA_FORMAT_mediaSubtype,
                            SPA_POD_Id(w->kind->spa ? SPA_MEDIA_SUBTYPE_raw : SPA_MEDIA_SUBTYPE_mjpg), 0);
        if (w->kind->spa) spa_pod_builder_add(&b, SPA_FORMAT_VIDEO_format, SPA_POD_Id(w->kind->spa), 0);
        spa_pod_builder_add(&b, SPA_FORMAT_VIDEO_size, SPA_POD_Rectangle(&size), SPA_FORMAT_VIDEO_framerate,
                            SPA_POD_Fraction(&rate), 0);
        formats[count++] = spa_pod_builder_pop(&b, &frame);
    }
    if (!count) return 2;
    pw_init(NULL, NULL);
    loop = pw_main_loop_new(NULL);
    timer = pw_loop_add_timer(pw_main_loop_get_loop(loop), on_timer, NULL);
    pw_loop_add_signal(pw_main_loop_get_loop(loop), SIGUSR1, on_resize, NULL);
    pw_loop_add_signal(pw_main_loop_get_loop(loop), SIGUSR2, on_lie, NULL);
    stream = pw_stream_new_simple(
        pw_main_loop_get_loop(loop), argv[1],
        pw_properties_new(PW_KEY_MEDIA_CLASS, "Video/Source", PW_KEY_MEDIA_ROLE, "Camera", PW_KEY_NODE_NAME,
                          argv[1], PW_KEY_NODE_DESCRIPTION, argv[1], "priority.session", "1000", NULL),
        &events, NULL);
    if (pw_stream_connect(stream, PW_DIRECTION_OUTPUT, PW_ID_ANY,
                          PW_STREAM_FLAG_DRIVER | PW_STREAM_FLAG_MAP_BUFFERS, formats, (uint32_t)count) < 0)
        return 1;
    pw_main_loop_run(loop);
    return 0;
}
