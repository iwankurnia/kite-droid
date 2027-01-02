// Android's native media interfaces for apps in C and C++: AMediaFormat, AMediaExtractor and AMediaCodec
// (docs/media.md, M5.5). The exported functions are made by tools/ndk_calls.py from ndk_calls.txt; what they
// call is here. The decoders and the reader are the desktop's (bridge/media), reached through the bridge as
// codec.c and extractor.c do. Handles are small numbers checked against a table: a wrong or freed one gives
// an error, not a crash. Asynchronous callbacks come on a thread of ours.
#include <stdbool.h>
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "graphics.h"
#include "ndk.h"

// --- the desktop's media library, found once ---

struct desktop {
    int (*chip)(const char *);
    void *(*open)(const char *, const int64_t *, char *, int);
    void (*close)(void *);
    int (*start)(void *);
    int (*flush)(void *);
    int (*send)(void *, const void *, int, int64_t, int);
    void *(*get)(void *, int64_t *);
    void (*free_frame)(void *, void *);
    int (*sound)(void *, void *, void *, int);
    int (*copy)(void *, void *, void *, int, int, int);
    int (*show)(void *, void *, const int64_t *);
    void *(*in_open)(int, const char *, int64_t, int64_t, int64_t, char *, int);
    void (*in_close)(void *);
    int (*in_info)(void *, int64_t *);
    int (*in_track)(void *, int, int64_t *, char *, int, void *, int);
    int (*in_pick)(void *, int, int);
    int (*in_seek)(void *, int64_t, int);
    int (*in_next)(void *, int64_t *);
    int (*in_data)(void *, void *, int);
    int (*in_format)(void *, char *, int);
};

static struct desktop desktop;
static int looked;

static int find(void) {
    if (looked) return looked > 0;
    looked = -1;
    desktop.chip = kd_bridge_find("libkd_media.so", "kd_media_chip");
    desktop.open = kd_bridge_find("libkd_media.so", "kd_media_open");
    desktop.close = kd_bridge_find("libkd_media.so", "kd_media_close");
    desktop.start = kd_bridge_find("libkd_media.so", "kd_media_start");
    desktop.flush = kd_bridge_find("libkd_media.so", "kd_media_flush");
    desktop.send = kd_bridge_find("libkd_media.so", "kd_media_send");
    desktop.get = kd_bridge_find("libkd_media.so", "kd_media_get");
    desktop.free_frame = kd_bridge_find("libkd_media.so", "kd_media_free_frame");
    desktop.sound = kd_bridge_find("libkd_media.so", "kd_media_sound");
    desktop.copy = kd_bridge_find("libkd_media.so", "kd_media_copy");
    desktop.show = kd_bridge_find("libkd_media.so", "kd_media_show");
    desktop.in_open = kd_bridge_find("libkd_media.so", "kd_media_in_open");
    desktop.in_close = kd_bridge_find("libkd_media.so", "kd_media_in_close");
    desktop.in_info = kd_bridge_find("libkd_media.so", "kd_media_in_info");
    desktop.in_track = kd_bridge_find("libkd_media.so", "kd_media_in_track");
    desktop.in_pick = kd_bridge_find("libkd_media.so", "kd_media_in_pick");
    desktop.in_seek = kd_bridge_find("libkd_media.so", "kd_media_in_seek");
    desktop.in_next = kd_bridge_find("libkd_media.so", "kd_media_in_next");
    desktop.in_data = kd_bridge_find("libkd_media.so", "kd_media_in_data");
    desktop.in_format = kd_bridge_find("libkd_media.so", "kd_media_in_format");
    if (!desktop.chip || !desktop.open || !desktop.close || !desktop.start || !desktop.flush ||
        !desktop.send || !desktop.get || !desktop.free_frame || !desktop.sound || !desktop.copy ||
        !desktop.show || !desktop.in_open || !desktop.in_close || !desktop.in_info || !desktop.in_track ||
        !desktop.in_pick || !desktop.in_seek || !desktop.in_next || !desktop.in_data ||
        !desktop.in_format) {
        kd_warn("ndk media: %s", kd_bridge_problem());
        return 0;
    }
    looked = 1;
    return 1;
}

// --- handles: small numbers checked against a table ---

enum { KIND_FORMAT = 1, KIND_EXTRACTOR = 2, KIND_CODEC = 3 };
#define MOST_HANDLES 256

struct handle_slot {
    int kind;
    uint64_t gen;
    void *thing;
};

static struct handle_slot handles[MOST_HANDLES];
static pthread_mutex_t handles_lock;
static uint64_t next_gen = 1;

// A handle is (generation << 24) | (kind << 16) | (slot + 1). Zero is never one.
static void *handle_new(int kind, void *thing) {
    void *result = NULL;
    pthread_mutex_lock(&handles_lock);
    for (int i = 0; i < MOST_HANDLES; i++) {
        if (handles[i].kind != 0) continue;
        handles[i].kind = kind;
        handles[i].gen = next_gen++;
        handles[i].thing = thing;
        result = (void *)(uintptr_t)((handles[i].gen << 24) | ((uint64_t)kind << 16) | (uint64_t)(i + 1));
        break;
    }
    pthread_mutex_unlock(&handles_lock);
    return result;
}

static void *handle_get(const void *handle, int kind) {
    uint64_t h = (uint64_t)(uintptr_t)handle;
    unsigned index = (unsigned)(h & 0xffff);
    unsigned k = (unsigned)((h >> 16) & 0xff);
    uint64_t gen = h >> 24;
    if (index == 0 || index > MOST_HANDLES || k != (unsigned)kind) return NULL;
    pthread_mutex_lock(&handles_lock);
    struct handle_slot *s = &handles[index - 1];
    void *thing = (s->kind == kind && s->gen == gen) ? s->thing : NULL;
    pthread_mutex_unlock(&handles_lock);
    return thing;
}

static void *handle_drop(const void *handle, int kind) {
    uint64_t h = (uint64_t)(uintptr_t)handle;
    unsigned index = (unsigned)(h & 0xffff);
    unsigned k = (unsigned)((h >> 16) & 0xff);
    uint64_t gen = h >> 24;
    if (index == 0 || index > MOST_HANDLES || k != (unsigned)kind) return NULL;
    pthread_mutex_lock(&handles_lock);
    struct handle_slot *s = &handles[index - 1];
    void *thing = NULL;
    if (s->kind == kind && s->gen == gen) {
        thing = s->thing;
        s->kind = 0;
        s->thing = NULL;
    }
    pthread_mutex_unlock(&handles_lock);
    return thing;
}

// --- AMediaFormat ---

enum {
    VALUE_INT32,
    VALUE_INT64,
    VALUE_FLOAT,
    VALUE_DOUBLE,
    VALUE_STRING,
    VALUE_BUFFER,
    VALUE_RECT,
    VALUE_SIZE,
};

struct format_value {
    char *name;
    int type;
    union {
        int32_t i32;
        int64_t i64;
        float f;
        double d;
        char *text;
        struct {
            void *data;
            size_t size;
        } b;
        struct {
            int32_t left, top, right, bottom;
        } r;
        size_t size;
    } v;
};

struct AMediaFormat {
    struct format_value *items;
    int count, cap;
};

static char *text_copy(const char *text) {
    size_t n = strlen(text) + 1;
    char *copy = malloc(n);
    if (copy) memcpy(copy, text, n);
    return copy;
}

static void value_free(struct format_value *item) {
    free(item->name);
    if (item->type == VALUE_STRING) free(item->v.text);
    if (item->type == VALUE_BUFFER) free(item->v.b.data);
    memset(item, 0, sizeof *item);
}

static int format_find(const struct AMediaFormat *f, const char *name) {
    for (int i = 0; i < f->count; i++)
        if (strcmp(f->items[i].name, name) == 0) return i;
    return -1;
}

static struct format_value *format_put(struct AMediaFormat *f, const char *name, int type) {
    int i = format_find(f, name);
    if (i >= 0) {
        value_free(&f->items[i]);
    } else {
        if (f->count == f->cap) {
            int cap = f->cap ? f->cap * 2 : 8;
            struct format_value *grown = realloc(f->items, (size_t)cap * sizeof *grown);
            if (!grown) return NULL;
            f->items = grown;
            f->cap = cap;
        }
        i = f->count++;
        memset(&f->items[i], 0, sizeof f->items[i]);
        f->items[i].name = text_copy(name);
        if (!f->items[i].name) {
            f->count--;
            return NULL;
        }
    }
    f->items[i].type = type;
    return &f->items[i];
}

static struct format_value *format_get(struct AMediaFormat *f, const char *name, int type) {
    if (!f || !name) return NULL;
    int i = format_find(f, name);
    if (i < 0 || f->items[i].type != type) return NULL;
    return &f->items[i];
}

AMediaFormat *kd_format_new(void) {
    struct AMediaFormat *f = calloc(1, sizeof *f);
    if (!f) return NULL;
    void *h = handle_new(KIND_FORMAT, f);
    if (!h) free(f);
    return h;
}

void kd_format_delete(AMediaFormat *format) {
    struct AMediaFormat *f = handle_drop(format, KIND_FORMAT);
    if (!f) return;
    for (int i = 0; i < f->count; i++) value_free(&f->items[i]);
    free(f->items);
    free(f);
}

void kd_format_clear(AMediaFormat *format) {
    struct AMediaFormat *f = handle_get(format, KIND_FORMAT);
    if (!f) return;
    for (int i = 0; i < f->count; i++) value_free(&f->items[i]);
    f->count = 0;
}

static int format_copy_into(struct AMediaFormat *to, const struct AMediaFormat *from) {
    for (int i = 0; i < from->count; i++) {
        const struct format_value *v = &from->items[i];
        struct format_value *d;
        switch (v->type) {
        case VALUE_INT32:
            d = format_put(to, v->name, VALUE_INT32);
            if (d) d->v.i32 = v->v.i32;
            break;
        case VALUE_INT64:
            d = format_put(to, v->name, VALUE_INT64);
            if (d) d->v.i64 = v->v.i64;
            break;
        case VALUE_FLOAT:
            d = format_put(to, v->name, VALUE_FLOAT);
            if (d) d->v.f = v->v.f;
            break;
        case VALUE_DOUBLE:
            d = format_put(to, v->name, VALUE_DOUBLE);
            if (d) d->v.d = v->v.d;
            break;
        case VALUE_STRING:
            d = format_put(to, v->name, VALUE_STRING);
            if (d) d->v.text = text_copy(v->v.text);
            break;
        case VALUE_BUFFER:
            d = format_put(to, v->name, VALUE_BUFFER);
            if (d) {
                d->v.b.size = v->v.b.size;
                d->v.b.data = malloc(v->v.b.size ? v->v.b.size : 1);
                if (d->v.b.data && v->v.b.size) memcpy(d->v.b.data, v->v.b.data, v->v.b.size);
            }
            break;
        case VALUE_RECT:
            d = format_put(to, v->name, VALUE_RECT);
            if (d) d->v.r = v->v.r;
            break;
        case VALUE_SIZE:
            d = format_put(to, v->name, VALUE_SIZE);
            if (d) d->v.size = v->v.size;
            break;
        }
        if (!d) return -1;
    }
    return 0;
}

AMediaFormat *kd_format_copy(AMediaFormat *format) {
    struct AMediaFormat *f = handle_get(format, KIND_FORMAT);
    if (!f) return NULL;
    AMediaFormat *h = kd_format_new();
    struct AMediaFormat *copy = handle_get(h, KIND_FORMAT);
    if (!copy || format_copy_into(copy, f) != 0) {
        kd_format_delete(h);
        return NULL;
    }
    return h;
}

bool kd_format_get_int32(AMediaFormat *format, const char *name, int32_t *out) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_INT32);
    if (!v || !out) return false;
    *out = v->v.i32;
    return true;
}

bool kd_format_get_int64(AMediaFormat *format, const char *name, int64_t *out) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_INT64);
    if (!v || !out) return false;
    *out = v->v.i64;
    return true;
}

bool kd_format_get_float(AMediaFormat *format, const char *name, float *out) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_FLOAT);
    if (!v || !out) return false;
    *out = v->v.f;
    return true;
}

bool kd_format_get_double(AMediaFormat *format, const char *name, double *out) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_DOUBLE);
    if (!v || !out) return false;
    *out = v->v.d;
    return true;
}

bool kd_format_get_string(AMediaFormat *format, const char *name, const char **out) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_STRING);
    if (!v || !out) return false;
    *out = v->v.text;
    return true;
}

bool kd_format_get_buffer(AMediaFormat *format, const char *name, void **data, size_t *size) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_BUFFER);
    if (!v || !data || !size) return false;
    *data = v->v.b.data;
    *size = v->v.b.size;
    return true;
}

bool kd_format_get_rect(AMediaFormat *format, const char *name, int32_t *left, int32_t *top, int32_t *right,
                        int32_t *bottom) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_RECT);
    if (!v || !left || !top || !right || !bottom) return false;
    *left = v->v.r.left;
    *top = v->v.r.top;
    *right = v->v.r.right;
    *bottom = v->v.r.bottom;
    return true;
}

bool kd_format_get_size(AMediaFormat *format, const char *name, size_t *out) {
    struct format_value *v = format_get(handle_get(format, KIND_FORMAT), name, VALUE_SIZE);
    if (!v || !out) return false;
    *out = v->v.size;
    return true;
}

void kd_format_set_int32(AMediaFormat *format, const char *name, int32_t value) {
    struct format_value *v = format_put(handle_get(format, KIND_FORMAT), name, VALUE_INT32);
    if (v) v->v.i32 = value;
}

void kd_format_set_int64(AMediaFormat *format, const char *name, int64_t value) {
    struct format_value *v = format_put(handle_get(format, KIND_FORMAT), name, VALUE_INT64);
    if (v) v->v.i64 = value;
}

void kd_format_set_float(AMediaFormat *format, const char *name, float value) {
    struct format_value *v = format_put(handle_get(format, KIND_FORMAT), name, VALUE_FLOAT);
    if (v) v->v.f = value;
}

void kd_format_set_double(AMediaFormat *format, const char *name, double value) {
    struct format_value *v = format_put(handle_get(format, KIND_FORMAT), name, VALUE_DOUBLE);
    if (v) v->v.d = value;
}

void kd_format_set_string(AMediaFormat *format, const char *name, const char *value) {
    struct AMediaFormat *f = handle_get(format, KIND_FORMAT);
    if (!f || !name) return;
    // Copy first: value may be the old text of this very item.
    char *copy = value ? text_copy(value) : text_copy("");
    if (!copy) return;
    struct format_value *v = format_put(f, name, VALUE_STRING);
    if (v) v->v.text = copy;
    else free(copy);
}

void kd_format_set_buffer(AMediaFormat *format, const char *name, const void *data, size_t size) {
    struct AMediaFormat *f = handle_get(format, KIND_FORMAT);
    if (!f || !name) return;
    void *copy = malloc(size ? size : 1);
    if (!copy) return;
    if (size && data) memcpy(copy, data, size);
    struct format_value *v = format_put(f, name, VALUE_BUFFER);
    if (!v) {
        free(copy);
        return;
    }
    v->v.b.size = size;
    v->v.b.data = copy;
}

void kd_format_set_rect(AMediaFormat *format, const char *name, int32_t left, int32_t top, int32_t right,
                        int32_t bottom) {
    struct format_value *v = format_put(handle_get(format, KIND_FORMAT), name, VALUE_RECT);
    if (!v) return;
    v->v.r.left = left;
    v->v.r.top = top;
    v->v.r.right = right;
    v->v.r.bottom = bottom;
}

void kd_format_set_size(AMediaFormat *format, const char *name, size_t size) {
    struct format_value *v = format_put(handle_get(format, KIND_FORMAT), name, VALUE_SIZE);
    if (v) v->v.size = size;
}

static int append_text(char **out, size_t *cap, size_t *len, const char *text) {
    size_t n = strlen(text);
    if (*len + n + 1 > *cap) {
        size_t want = (*len + n + 1) * 2;
        char *grown = realloc(*out, want);
        if (!grown) return -1;
        *out = grown;
        *cap = want;
    }
    memcpy(*out + *len, text, n + 1);
    *len += n;
    return 0;
}

char *kd_format_to_string(AMediaFormat *format) {
    struct AMediaFormat *f = handle_get(format, KIND_FORMAT);
    if (!f) return NULL;
    size_t cap = 256, len = 0;
    char *out = malloc(cap);
    if (!out) return NULL;
    out[0] = 0;
    append_text(&out, &cap, &len, "AMediaFormat{");
    for (int i = 0; i < f->count; i++) {
        struct format_value *v = &f->items[i];
        char num[64];
        append_text(&out, &cap, &len, i ? ", " : " ");
        append_text(&out, &cap, &len, v->name);
        append_text(&out, &cap, &len, "=");
        switch (v->type) {
        case VALUE_INT32:
            snprintf(num, sizeof num, "%d", (int)v->v.i32);
            append_text(&out, &cap, &len, num);
            break;
        case VALUE_INT64:
            snprintf(num, sizeof num, "%lld", (long long)v->v.i64);
            append_text(&out, &cap, &len, num);
            break;
        case VALUE_FLOAT:
            snprintf(num, sizeof num, "%g", (double)v->v.f);
            append_text(&out, &cap, &len, num);
            break;
        case VALUE_DOUBLE:
            snprintf(num, sizeof num, "%g", v->v.d);
            append_text(&out, &cap, &len, num);
            break;
        case VALUE_STRING:
            append_text(&out, &cap, &len, v->v.text);
            break;
        case VALUE_BUFFER:
            snprintf(num, sizeof num, "(%zu bytes)", v->v.b.size);
            append_text(&out, &cap, &len, num);
            break;
        case VALUE_RECT:
            snprintf(num, sizeof num, "%d,%d,%d,%d", (int)v->v.r.left, (int)v->v.r.top, (int)v->v.r.right,
                     (int)v->v.r.bottom);
            append_text(&out, &cap, &len, num);
            break;
        case VALUE_SIZE:
            snprintf(num, sizeof num, "%zu", v->v.size);
            append_text(&out, &cap, &len, num);
            break;
        }
    }
    append_text(&out, &cap, &len, " }");
    return out;
}

// --- AMediaExtractor ---

struct AMediaExtractor {
    void *reader;
    int tracks;
    int64_t duration, bitrate, start;
    int has_sample;
    int64_t sample_track, sample_time, sample_size, sample_flags;
    void *extra;  // the codec data of a track, up to 64 KB
    char mime[64];
};

static const char *container_mime(const char *name) {
    if (strstr(name, "mp4") || strstr(name, "mov")) return "video/mp4";
    if (strstr(name, "matroska")) return "video/x-matroska";
    if (strstr(name, "webm")) return "video/webm";
    if (strstr(name, "ogg")) return "application/ogg";
    if (strstr(name, "mp3")) return "audio/mpeg";
    if (strstr(name, "flac")) return "audio/flac";
    if (strstr(name, "wav")) return "audio/x-wav";
    if (strstr(name, "mpegts")) return "video/mp2t";
    if (strstr(name, "aac")) return "audio/aac";
    if (strstr(name, "avi")) return "video/avi";
    return "application/octet-stream";
}

AMediaExtractor *kd_extractor_new(void) {
    struct AMediaExtractor *e = calloc(1, sizeof *e);
    if (!e) return NULL;
    e->extra = malloc(65536);
    if (!e->extra) {
        free(e);
        return NULL;
    }
    void *h = handle_new(KIND_EXTRACTOR, e);
    if (!h) {
        free(e->extra);
        free(e);
    }
    return h;
}

void kd_extractor_delete(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_drop(extractor, KIND_EXTRACTOR);
    if (!e) return;
    if (e->reader) desktop.in_close(e->reader);
    free(e->extra);
    free(e);
}

static media_status_t extractor_opened(struct AMediaExtractor *e, void *reader) {
    e->reader = reader;
    int64_t info[4] = {0, 0, 0, 0};
    desktop.in_info(reader, info);
    e->tracks = (int)info[0];
    e->duration = info[1];
    e->bitrate = info[2];
    e->start = info[3];
    e->has_sample = 0;
    return AMEDIA_OK;
}

media_status_t kd_extractor_set_data_source(AMediaExtractor *extractor, const char *path) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e) return AMEDIA_ERROR_INVALID_OBJECT;
    if (!path) return AMEDIA_ERROR_INVALID_PARAMETER;
    if (e->reader) return AMEDIA_ERROR_INVALID_OPERATION;
    if (!find()) return AMEDIA_ERROR_UNSUPPORTED;
    char why[256];
    why[0] = 0;
    void *reader = desktop.in_open(0, path, 0, 0, 0, why, sizeof why);
    if (!reader) {
        kd_warn("extractor: %s", why[0] ? why : "cannot open it");
        return AMEDIA_ERROR_IO;
    }
    return extractor_opened(e, reader);
}

media_status_t kd_extractor_set_data_source_fd(AMediaExtractor *extractor, int fd, off64_t offset,
                                               off64_t length) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e) return AMEDIA_ERROR_INVALID_OBJECT;
    if (e->reader) return AMEDIA_ERROR_INVALID_OPERATION;
    if (!find()) return AMEDIA_ERROR_UNSUPPORTED;
    char why[256];
    why[0] = 0;
    void *reader = desktop.in_open(1, NULL, fd, offset, length, why, sizeof why);
    if (!reader) {
        kd_warn("extractor: %s", why[0] ? why : "cannot open it");
        return AMEDIA_ERROR_IO;
    }
    return extractor_opened(e, reader);
}

media_status_t kd_extractor_set_data_source_custom(AMediaExtractor *extractor, AMediaDataSource *src) {
    (void)src;
    if (!handle_get(extractor, KIND_EXTRACTOR)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

size_t kd_extractor_get_track_count(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    return e && e->reader ? (size_t)e->tracks : 0;
}

AMediaFormat *kd_extractor_get_track_format(AMediaExtractor *extractor, size_t idx) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader || idx >= (size_t)e->tracks) return NULL;
    int64_t out[10];
    memset(out, 0, sizeof out);
    if (desktop.in_track(e->reader, (int)idx, out, e->mime, sizeof e->mime, e->extra, 65536) < 0) return NULL;
    AMediaFormat *m = kd_format_new();
    if (!m) return NULL;
    kd_format_set_string(m, "mime", e->mime);
    int kind = (int)out[0];
    if (kind == 1) {
        kd_format_set_int32(m, "width", (int32_t)out[1]);
        kd_format_set_int32(m, "height", (int32_t)out[2]);
        if (out[4] > 0) kd_format_set_float(m, "frame-rate", (float)out[4] / 1000.0f);
        if (out[3] != 0) kd_format_set_int32(m, "rotation-degrees", (int32_t)out[3]);
    } else if (kind == 2) {
        kd_format_set_int32(m, "sample-rate", (int32_t)out[1]);
        kd_format_set_int32(m, "channel-count", (int32_t)out[2]);
        if (out[9] != 0) kd_format_set_int32(m, "pcm-encoding", (int32_t)out[9]);
    }
    if (out[5] > 0) kd_format_set_int64(m, "durationUs", out[5]);
    if (out[6] > 0) kd_format_set_int32(m, "bitrate", (int32_t)out[6]);
    if (out[7] > 0) {
        size_t total = (size_t)out[7];
        if (total > 65536) total = 65536;
        if (strcmp(e->mime, "audio/vorbis") == 0 && out[8] != 0) {
            size_t a = (size_t)((out[8] >> 32) & 0xffff);
            size_t b = (size_t)((out[8] >> 16) & 0xffff);
            size_t c = (size_t)(out[8] & 0xffff);
            if (a + b + c <= total) {
                kd_format_set_buffer(m, "csd-0", e->extra, a);
                kd_format_set_buffer(m, "csd-1", (char *)e->extra + a, b);
                kd_format_set_buffer(m, "csd-2", (char *)e->extra + a + b, c);
            } else {
                kd_format_set_buffer(m, "csd-0", e->extra, total);
            }
        } else {
            kd_format_set_buffer(m, "csd-0", e->extra, total);
        }
    }
    return m;
}

media_status_t kd_extractor_select_track(AMediaExtractor *extractor, size_t idx) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader) return AMEDIA_ERROR_INVALID_OBJECT;
    if (idx >= (size_t)e->tracks) return AMEDIA_ERROR_INVALID_PARAMETER;
    return desktop.in_pick(e->reader, (int)idx, 1) == 0 ? AMEDIA_OK : AMEDIA_ERROR_UNKNOWN;
}

media_status_t kd_extractor_unselect_track(AMediaExtractor *extractor, size_t idx) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader) return AMEDIA_ERROR_INVALID_OBJECT;
    if (idx >= (size_t)e->tracks) return AMEDIA_ERROR_INVALID_PARAMETER;
    return desktop.in_pick(e->reader, (int)idx, 0) == 0 ? AMEDIA_OK : AMEDIA_ERROR_UNKNOWN;
}

media_status_t kd_extractor_seek_to(AMediaExtractor *extractor, int64_t timeUs, AMediaExtractorSeekTo mode) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader) return AMEDIA_ERROR_INVALID_OBJECT;
    int m = mode == AMEDIAEXTRACTOR_SEEK_NEXT_SYNC ? 1 : mode == AMEDIAEXTRACTOR_SEEK_CLOSEST_SYNC ? 2 : 0;
    e->has_sample = 0;
    return desktop.in_seek(e->reader, timeUs, m) == 0 ? AMEDIA_OK : AMEDIA_ERROR_UNKNOWN;
}

bool kd_extractor_advance(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader) return false;
    int64_t out[5];
    if (!desktop.in_next(e->reader, out)) {
        e->has_sample = 0;
        return false;
    }
    e->has_sample = 1;
    e->sample_track = out[0];
    e->sample_time = out[1];
    e->sample_size = out[2];
    e->sample_flags = out[3];
    return true;
}

ssize_t kd_extractor_read_sample_data(AMediaExtractor *extractor, uint8_t *buffer, size_t capacity) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader || !e->has_sample || !buffer) return -1;
    if ((int64_t)capacity < e->sample_size) return -1;
    return desktop.in_data(e->reader, buffer, (int)e->sample_size);
}

int kd_extractor_get_sample_track_index(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    return e && e->has_sample ? (int)e->sample_track : -1;
}

int64_t kd_extractor_get_sample_time(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    return e && e->has_sample ? e->sample_time : 0;
}

size_t kd_extractor_get_sample_size(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    return e && e->has_sample ? (size_t)e->sample_size : 0;
}

uint32_t kd_extractor_get_sample_flags(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->has_sample) return 0;
    return (e->sample_flags & 1) ? AMEDIAEXTRACTOR_SAMPLE_FLAG_SYNC : 0;
}

media_status_t kd_extractor_get_sample_format(AMediaExtractor *extractor, AMediaFormat *format) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    struct AMediaFormat *f = handle_get(format, KIND_FORMAT);
    if (!e || !f) return AMEDIA_ERROR_INVALID_OBJECT;
    if (!e->has_sample) return AMEDIA_ERROR_INVALID_OPERATION;
    AMediaFormat *track = kd_extractor_get_track_format(extractor, (size_t)e->sample_track);
    struct AMediaFormat *t = handle_get(track, KIND_FORMAT);
    if (!t) return AMEDIA_ERROR_UNKNOWN;
    kd_format_clear(format);
    int r = format_copy_into(f, t);
    kd_format_delete(track);
    return r == 0 ? AMEDIA_OK : AMEDIA_ERROR_UNKNOWN;
}

AMediaFormat *kd_extractor_get_file_format(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader) return NULL;
    char name[128];
    name[0] = 0;
    desktop.in_format(e->reader, name, sizeof name);
    AMediaFormat *m = kd_format_new();
    if (!m) return NULL;
    kd_format_set_string(m, "mime", container_mime(name));
    kd_format_set_int64(m, "durationUs", e->duration);
    return m;
}

int64_t kd_extractor_get_cached_duration(AMediaExtractor *extractor) {
    struct AMediaExtractor *e = handle_get(extractor, KIND_EXTRACTOR);
    if (!e || !e->reader) return -1;
    return e->duration > 0 ? e->duration : -1;
}

media_status_t kd_extractor_get_pssh_info(AMediaExtractor *extractor, AMediaPsshInfo *info) {
    (void)info;
    if (!handle_get(extractor, KIND_EXTRACTOR)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

media_status_t kd_extractor_get_sample_crypto_info(AMediaExtractor *extractor, AMediaCodecCryptoInfo **info) {
    (void)info;
    if (!handle_get(extractor, KIND_EXTRACTOR)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

// --- AMediaCodec ---

enum { IN_FREE = 0, IN_QUEUED = 1, IN_TAKEN = 2 };
enum { OUT_FREE = 0, OUT_READY = 1, OUT_TAKEN = 2 };
// A picture whose time is nearer than this (ns) is shown at once.
#define SOON 3000000

enum { MOST_IN = 8, MOST_OUT = 24, MOST_TIMED = 24 };
#define MAGIC 0x6b646266  // "kdbf", buffers.c's mark of a buffer of ours

struct in_slot {
    void *mem;
    size_t cap;
    int state;
    size_t offset, size;
    int64_t pts;
    uint32_t flags;
};

struct out_slot {
    void *frame;
    int64_t pts;
    int64_t width, height, samples, range, colorspace, transfer, onchip, key;
    size_t size;
    void *mem;
    size_t cap;
    int state;
    int eos;
};

// A picture given back with the time it is to be seen.
struct timed {
    void *frame;
    int64_t pts, at;
    int width, height;
};

struct AMediaCodec {
    void *self;  // the handle the app knows
    int state;   // 0 uninitialized, 1 configured, 2 started
    int broken;
    char name[64];
    char mime[64];
    int video, chip, width, height, rate, channels, pcm, turn;
    size_t in_size;
    void *dec;
    void *csd[4];
    size_t csd_len[4];
    int csd_count;
    AMediaFormat *asked;
    AMediaFormat *outfmt;
    struct window *surface;
    struct in_slot in[MOST_IN];
    int free_in[MOST_IN], free_in_count;
    int work_in[MOST_IN], work_in_count;
    struct out_slot out[MOST_OUT];
    int free_out[MOST_OUT], free_out_count;
    int ready_out[MOST_OUT], ready_out_count;
    int format_changed;
    int ended;
    int eos_pending;
    int64_t last_pts;
    AMediaCodecOnAsyncNotifyCallback cb;
    void *cb_user;
    int async;
    int announce;
    AMediaCodecOnFrameRenderedCallback rendered;
    void *rendered_user;
    long thread;
    int thread_started;
    pthread_mutex_t lock;
    pthread_mutex_t desk;
    pthread_mutex_t pumping;  // taken before the others
    pthread_cond_t cond;
    int quit;
    int wake;
    int gen;
    int64_t frames, shown;
    // The pictures that wait for their time, the soonest first, and the thread that shows them.
    struct timed timed[MOST_TIMED];
    int timed_count, clock_started, clock_quit, showing;
    long clock;
    pthread_cond_t clock_cond;
};

static struct {
    int state;
    int (*set_geometry)(struct window *, int, int, int);
} android;

static int android_find(void) {
    if (android.state) return android.state > 0;
    android.state = -1;
    void *library = dlopen("libandroid.so", RTLD_NOW);
    if (!library) return 0;
    android.set_geometry = dlsym(library, "ANativeWindow_setBuffersGeometry");
    if (!android.set_geometry) return 0;
    android.state = 1;
    return 1;
}

// Android's codec connects a window as a media producer; ours must too when the app has not (a window that
// an app's EGL already connected answers an error here and stays connected).
static void connect_surface(struct window *surface) {
    if (surface && android_find()) kd_window_connect_media(surface);
}

// The picture into a window's buffer: the desktop's side writes it (on the chip where the frame is on the
// chip), and the buffer is handed back to the window.
static int show_frame(struct AMediaCodec *c, void *frame, struct window *window, int width, int height) {
    struct window_buffer *buffer = NULL;
    int fence = -1;
    int r = -1;
    if (!window || !frame || !android_find()) return -1;
    android.set_geometry(window, width, height, 1);
    if (window->dequeue(window, &buffer, &fence) == 0 && buffer != NULL) {
        struct kd_buffer *ours = (struct kd_buffer *)buffer->handle;
        if (ours != NULL && ours->magic == MAGIC) {
            int64_t b[12];
            kd_buffer_describe(ours, b);
            pthread_mutex_lock(&c->desk);
            r = desktop.show(c->dec, frame, b);
            pthread_mutex_unlock(&c->desk);
        }
        if (window->queue(window, buffer, fence) != 0) r = -3;
    }
    return r;
}

// The name Android gives a decoder of ours: the chip's or the processor's (CodecFacts.name).
static void codec_name(const char *mime, int hw, char *out, size_t size) {
    const char *base = strstr(mime, "/");
    base = base ? base + 1 : mime;
    static const char *const others[][2] = {
        {"audio/mp4a-latm", "aac"}, {"audio/mpeg", "mp3"}, {"audio/3gpp", "amrnb"},
        {"audio/amr-wb", "amrwb"},  {"video/3gpp", "h263"}, {"video/mp4v-es", "mpeg4"},
        {"video/av01", "av1"},
    };
    const char *part = strncmp(base, "x-vnd.on2.", 10) == 0 ? base + 10 : base;
    for (size_t i = 0; i < sizeof others / sizeof *others; i++)
        if (strcmp(mime, others[i][0]) == 0) part = others[i][1];
    snprintf(out, size, "%s%s.decoder", hw ? "c2.kite.chip." : "c2.android.", part);
}

// The codec data the desktop's decoder wants, from the csd-0..3 buffers of a format (Codec.java's extra).
static void *build_extra(const char *mime, void *const *csd, const size_t *len, int count, size_t *out_size) {
    *out_size = 0;
    if (count == 0) return NULL;
    if (strcmp(mime, "audio/opus") == 0) {
        size_t n = len[0];
        void *copy = malloc(n ? n : 1);
        if (!copy) return NULL;
        if (n) memcpy(copy, csd[0], n);
        *out_size = n;
        return copy;
    }
    if (strcmp(mime, "audio/vorbis") == 0) {
        // csd-0 is the identification header and the last one the setup header; a comment header between
        // them is not read. T207: the decoder wants the three laced as Ogg does, the middle one empty.
        size_t a = len[0], b = len[count - 1];
        if (a >= 255) return NULL;
        uint8_t *all = calloc(1, 3 + a + b);
        if (!all) return NULL;
        all[0] = 2;
        all[1] = (uint8_t)a;
        if (a) memcpy(all + 3, csd[0], a);
        if (b) memcpy(all + 3 + a, csd[count - 1], b);
        *out_size = 3 + a + b;
        return all;
    }
    if (strcmp(mime, "audio/flac") == 0) {
        size_t a = len[0];
        if (a <= 42) return NULL;
        size_t n = a - 42;
        void *rest = malloc(n);
        if (!rest) return NULL;
        memcpy(rest, (uint8_t *)csd[0] + 42, n);
        *out_size = n;
        return rest;
    }
    size_t total = 0;
    for (int i = 0; i < count; i++) total += len[i];
    uint8_t *all = malloc(total ? total : 1);
    if (!all) return NULL;
    size_t at = 0;
    for (int i = 0; i < count; i++) {
        if (len[i]) memcpy(all + at, csd[i], len[i]);
        at += len[i];
    }
    *out_size = total;
    return all;
}

// Opens the desktop's decoder for the codec's mime and codec data. 0 if done.
static int codec_open(struct AMediaCodec *c) {
    size_t extra_size = 0;
    void *extra = build_extra(c->mime, c->csd, c->csd_len, c->csd_count, &extra_size);
    int64_t opts[6];
    opts[0] = (int64_t)(intptr_t)extra;
    opts[1] = (int64_t)extra_size;
    opts[2] = c->video ? c->width : c->rate;
    opts[3] = c->video ? c->height : c->channels;
    opts[4] = c->chip;
    opts[5] = c->pcm;
    char why[256];
    why[0] = 0;
    pthread_mutex_lock(&c->desk);
    void *dec = desktop.open(c->mime, opts, why, sizeof why);
    pthread_mutex_unlock(&c->desk);
    free(extra);
    if (!dec) {
        kd_warn("codec %s: %s", c->mime, why[0] ? why : "no decoder");
        return -1;
    }
    pthread_mutex_lock(&c->lock);
    c->dec = dec;
    pthread_mutex_unlock(&c->lock);
    return 0;
}

static size_t output_size(struct AMediaCodec *c, struct out_slot *o) {
    if (o->eos) return 0;
    if (c->video) {
        if (c->surface) return 0;
        return (((size_t)o->width + 1) & ~(size_t)1) * (((size_t)o->height + 1) & ~(size_t)1) * 3 / 2;
    }
    int bytes = c->pcm == 4 ? 4 : 2;
    return (size_t)o->samples * (size_t)o->height * (size_t)bytes;
}

// Builds the output format from a frame's facts. 1 if it is new or changed.
static int format_update(struct AMediaCodec *c, struct out_slot *o) {
    if (c->outfmt) {
        int32_t a = 0, b = 0;
        if (c->video) {
            kd_format_get_int32(c->outfmt, "width", &a);
            kd_format_get_int32(c->outfmt, "height", &b);
            if (a == o->width && b == o->height) return 0;
        } else {
            kd_format_get_int32(c->outfmt, "sample-rate", &a);
            kd_format_get_int32(c->outfmt, "channel-count", &b);
            if (a == o->width && b == o->height) return 0;
        }
        kd_format_delete(c->outfmt);
        c->outfmt = NULL;
    }
    AMediaFormat *m = kd_format_new();
    if (!m) return 0;
    if (c->video) {
        kd_format_set_string(m, "mime", "video/raw");
        kd_format_set_int32(m, "width", (int32_t)o->width);
        kd_format_set_int32(m, "height", (int32_t)o->height);
        kd_format_set_int32(m, "stride", ((int32_t)o->width + 1) & ~1);
        kd_format_set_int32(m, "slice-height", ((int32_t)o->height + 1) & ~1);
        kd_format_set_int32(m, "color-format", c->surface != NULL ? 0x7F000789 : 21);
        kd_format_set_int32(m, "crop-left", 0);
        kd_format_set_int32(m, "crop-top", 0);
        kd_format_set_int32(m, "crop-right", (int32_t)o->width - 1);
        kd_format_set_int32(m, "crop-bottom", (int32_t)o->height - 1);
        kd_format_set_int32(m, "color-range", o->range == 1 ? 1 : 2);
        kd_format_set_int32(m, "color-standard",
                            o->colorspace == 9 ? 6 : (o->colorspace == 1 || o->height >= 720) ? 1 : 4);
        kd_format_set_int32(m, "color-transfer", o->transfer == 16 ? 6 : o->transfer == 18 ? 7 : 3);
        if (c->turn != 0) kd_format_set_int32(m, "rotation-degrees", c->turn);
    } else {
        kd_format_set_string(m, "mime", "audio/raw");
        kd_format_set_int32(m, "sample-rate", (int32_t)o->width);
        kd_format_set_int32(m, "channel-count", (int32_t)o->height);
        kd_format_set_int32(m, "pcm-encoding", c->pcm);
    }
    c->outfmt = m;
    return 1;
}

static void report_error(struct AMediaCodec *c) {
    c->broken = 1;
    if (c->async && c->cb.onAsyncError) {
        AMediaCodecOnAsyncError fn = c->cb.onAsyncError;
        void *user = c->cb_user;
        void *self = c->self;
        pthread_mutex_unlock(&c->lock);
        fn(self, user, AMEDIA_ERROR_UNKNOWN, "the decoder stopped");
        pthread_mutex_lock(&c->lock);
    }
}

// One round of work: send the queued input buffers the decoder takes, take the frames it has for free
// output slots, and give the end of the stream. Callbacks (async mode) are called without the lock.
// Returns 1 if anything moved.
static int pump_alone(struct AMediaCodec *c) {
    int moved = 0;
    int64_t info[10];
    for (;;) {
        pthread_mutex_lock(&c->lock);
        if (c->broken || c->state != 2 || c->work_in_count == 0) {
            pthread_mutex_unlock(&c->lock);
            break;
        }
        int idx = c->work_in[0];
        for (int i = 1; i < c->work_in_count; i++) c->work_in[i - 1] = c->work_in[i];
        c->work_in_count--;
        struct in_slot *s = &c->in[idx];
        size_t offset = s->offset, size = s->size;
        int64_t pts = s->pts;
        uint32_t flags = s->flags;
        int gen = c->gen;
        void *dec = c->dec;
        pthread_mutex_unlock(&c->lock);
        int r;
        if ((flags & AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG) && size > 0) {
            // Codec data sent as a buffer: add it and open the decoder again.
            pthread_mutex_lock(&c->lock);
            if (c->csd_count < 4) {
                void *copy = malloc(size);
                if (copy) {
                    memcpy(copy, (char *)s->mem + offset, size);
                    c->csd[c->csd_count] = copy;
                    c->csd_len[c->csd_count] = size;
                    c->csd_count++;
                }
            }
            void *old = c->dec;
            c->dec = NULL;
            pthread_mutex_unlock(&c->lock);
            if (old) {
                pthread_mutex_lock(&c->desk);
                desktop.close(old);
                pthread_mutex_unlock(&c->desk);
            }
            r = codec_open(c) == 0 ? 0 : -5;
        } else if (flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) {
            pthread_mutex_lock(&c->lock);
            c->last_pts = pts;
            pthread_mutex_unlock(&c->lock);
            pthread_mutex_lock(&c->desk);
            r = desktop.send(dec, NULL, 0, pts, 1);
            pthread_mutex_unlock(&c->desk);
        } else {
            pthread_mutex_lock(&c->desk);
            r = size > 0 ? desktop.send(dec, (char *)s->mem + offset, (int)size, pts, 0) : 0;
            pthread_mutex_unlock(&c->desk);
        }
        pthread_mutex_lock(&c->lock);
        if (gen == c->gen) {
            if (r != -11) {
                s->size = 0;
                s->offset = 0;
                s->flags = 0;
                s->state = IN_FREE;
                c->free_in[c->free_in_count++] = idx;
                moved = 1;
                if (r == -5) report_error(c);
                if (c->async && c->cb.onAsyncInputAvailable) {
                    AMediaCodecOnAsyncInputAvailable fn = c->cb.onAsyncInputAvailable;
                    void *user = c->cb_user;
                    void *self = c->self;
                    pthread_mutex_unlock(&c->lock);
                    fn(self, user, idx);
                    pthread_mutex_lock(&c->lock);
                }
                pthread_cond_broadcast(&c->cond);
            } else {
                for (int i = c->work_in_count; i > 0; i--) c->work_in[i] = c->work_in[i - 1];
                c->work_in[0] = idx;
                c->work_in_count++;
                pthread_mutex_unlock(&c->lock);
                break;
            }
        }
        pthread_mutex_unlock(&c->lock);
    }
    for (;;) {
        pthread_mutex_lock(&c->lock);
        if (c->broken || c->state != 2 || c->free_out_count == 0) {
            pthread_mutex_unlock(&c->lock);
            break;
        }
        int slot = c->free_out[0];
        int gen = c->gen;
        void *dec = c->dec;
        pthread_mutex_unlock(&c->lock);
        pthread_mutex_lock(&c->desk);
        void *f = desktop.get(dec, info);
        pthread_mutex_unlock(&c->desk);
        pthread_mutex_lock(&c->lock);
        if (gen != c->gen) {
            if (f) desktop.free_frame(dec, f);
            pthread_mutex_unlock(&c->lock);
            break;
        }
        if (!f) {
            if (info[0] == 2) {
                c->eos_pending = 1;
                moved = 1;
            } else if (info[0] == 3) {
                report_error(c);
                moved = 1;
            }
            pthread_mutex_unlock(&c->lock);
            break;
        }
        struct out_slot *o = &c->out[slot];
        o->frame = f;
        o->pts = info[1];
        o->width = info[2];
        o->height = info[3];
        o->samples = info[4];
        o->range = info[5];
        o->colorspace = info[6];
        o->transfer = info[7];
        o->onchip = info[8];
        o->key = info[9];
        o->size = 0;
        o->eos = 0;
        o->state = OUT_READY;
        for (int i = 1; i < c->free_out_count; i++) c->free_out[i - 1] = c->free_out[i];
        c->free_out_count--;
        c->ready_out[c->ready_out_count++] = slot;
        c->frames++;
        moved = 1;
        int changed = format_update(c, o);
        if (changed && !c->async) c->format_changed = 1;
        AMediaFormat *fmt = (changed && c->async) ? kd_format_copy(c->outfmt) : NULL;
        AMediaCodecOnAsyncFormatChanged ffn = (changed && c->async) ? c->cb.onAsyncFormatChanged : NULL;
        AMediaCodecOnAsyncOutputAvailable ofn = c->async ? c->cb.onAsyncOutputAvailable : NULL;
        void *user = c->cb_user;
        void *self = c->self;
        AMediaCodecBufferInfo bi;
        bi.offset = 0;
        bi.size = (int32_t)output_size(c, o);
        bi.presentationTimeUs = o->pts;
        bi.flags = 0;
        pthread_mutex_unlock(&c->lock);
        if (ffn && fmt) ffn(self, user, fmt);
        if (ofn) ofn(self, user, slot, &bi);
    }
    pthread_mutex_lock(&c->lock);
    if (c->eos_pending && !c->ended && c->free_out_count > 0 && c->state == 2 && !c->broken) {
        int slot = c->free_out[0];
        for (int i = 1; i < c->free_out_count; i++) c->free_out[i - 1] = c->free_out[i];
        c->free_out_count--;
        struct out_slot *o = &c->out[slot];
        o->frame = NULL;
        o->pts = c->last_pts;
        o->eos = 1;
        o->size = 0;
        o->state = OUT_READY;
        c->ready_out[c->ready_out_count++] = slot;
        c->ended = 1;
        moved = 1;
        AMediaCodecOnAsyncOutputAvailable ofn = c->async ? c->cb.onAsyncOutputAvailable : NULL;
        void *user = c->cb_user;
        void *self = c->self;
        AMediaCodecBufferInfo bi;
        bi.offset = 0;
        bi.size = 0;
        bi.presentationTimeUs = o->pts;
        bi.flags = AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM;
        pthread_mutex_unlock(&c->lock);
        if (ofn) ofn(self, user, slot, &bi);
    } else {
        pthread_mutex_unlock(&c->lock);
    }
    return moved;
}

// One thread at a time: an app may feed on one and fetch on another (VLC), and two would take the same slot.
static int pump(struct AMediaCodec *c) {
    pthread_mutex_lock(&c->pumping);
    int moved = pump_alone(c);
    pthread_mutex_unlock(&c->pumping);
    return moved;
}

static void *async_loop(void *arg) {
    struct AMediaCodec *c = arg;
    for (;;) {
        pthread_mutex_lock(&c->lock);
        while (!c->quit && !c->wake) pthread_cond_wait(&c->cond, &c->lock);
        if (c->quit) {
            pthread_mutex_unlock(&c->lock);
            break;
        }
        c->wake = 0;
        int announce = c->announce;
        c->announce = 0;
        int list[MOST_IN], n = 0;
        if (announce)
            for (int i = 0; i < c->free_in_count && n < MOST_IN; i++) list[n++] = c->free_in[i];
        AMediaCodecOnAsyncInputAvailable in_fn = c->cb.onAsyncInputAvailable;
        void *user = c->cb_user;
        void *self = c->self;
        pthread_mutex_unlock(&c->lock);
        if (announce && in_fn)
            for (int i = 0; i < n; i++) in_fn(self, user, list[i]);
        int moved = pump(c);
        pthread_mutex_lock(&c->lock);
        if (moved && !c->quit) c->wake = 1;
        pthread_mutex_unlock(&c->lock);
    }
    return NULL;
}

static int64_t now_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec;
}

// Puts a picture on the app's surface and frees it. Called without the lock.
static void show_and_free(struct AMediaCodec *c, void *dec, struct window *surface, const struct timed *t) {
    if (surface && show_frame(c, t->frame, surface, t->width, t->height) == 0) {
        pthread_mutex_lock(&c->lock);
        c->shown++;
        AMediaCodecOnFrameRenderedCallback rendered = c->rendered;
        void *user = c->rendered_user;
        void *self = c->self;
        pthread_mutex_unlock(&c->lock);
        if (rendered) rendered(self, user, t->pts, now_ns());
    }
    desktop.free_frame(dec, t->frame);
}

static void *clock_loop(void *arg) {
    struct AMediaCodec *c = arg;
    pthread_mutex_lock(&c->lock);
    while (!c->clock_quit) {
        if (!c->timed_count) {
            pthread_cond_wait(&c->clock_cond, &c->lock);
            continue;
        }
        if (c->timed[0].at > now_ns()) {
            struct timespec until = {.tv_sec = (long)(c->timed[0].at / 1000000000),
                                     .tv_nsec = (long)(c->timed[0].at % 1000000000)};
            pthread_cond_timedwait_monotonic_np(&c->clock_cond, &c->lock, &until);
            continue;
        }
        struct timed next = c->timed[0];
        c->timed_count--;
        for (int i = 0; i < c->timed_count; i++) c->timed[i] = c->timed[i + 1];
        struct window *surface = c->surface;
        void *dec = c->dec;
        c->showing = 1;
        pthread_mutex_unlock(&c->lock);
        show_and_free(c, dec, surface, &next);
        pthread_mutex_lock(&c->lock);
        c->showing = 0;
        pthread_cond_broadcast(&c->clock_cond);
    }
    pthread_mutex_unlock(&c->lock);
    return NULL;
}

// Drops the pictures that still wait, and waits for the one that is being shown. Called with the lock, before
// the decoder is emptied or closed, or the surface goes.
static void drop_timed(struct AMediaCodec *c) {
    for (int i = 0; i < c->timed_count; i++) desktop.free_frame(c->dec, c->timed[i].frame);
    c->timed_count = 0;
    if (c->clock_started && pthread_self() == c->clock) return;
    while (c->showing) pthread_cond_wait(&c->clock_cond, &c->lock);
}

static void stop_clock(struct AMediaCodec *c) {
    pthread_mutex_lock(&c->lock);
    drop_timed(c);
    int started = c->clock_started;
    c->clock_quit = 1;
    pthread_cond_broadcast(&c->clock_cond);
    pthread_mutex_unlock(&c->lock);
    if (started) pthread_join(c->clock, NULL);
}

static void stop_thread(struct AMediaCodec *c) {
    pthread_mutex_lock(&c->lock);
    int started = c->thread_started;
    c->thread_started = 0;
    c->quit = 1;
    c->wake = 1;
    pthread_cond_broadcast(&c->cond);
    int self = pthread_self() == c->thread;
    pthread_mutex_unlock(&c->lock);
    if (started && !self) pthread_join(c->thread, NULL);
    if (!self) {
        pthread_mutex_lock(&c->lock);
        c->quit = 0;
        pthread_mutex_unlock(&c->lock);
    }
}

static void codec_free_frames(struct AMediaCodec *c) {
    for (int i = 0; i < MOST_OUT; i++) {
        if (c->out[i].frame) {
            desktop.free_frame(c->dec, c->out[i].frame);
            c->out[i].frame = NULL;
        }
        c->out[i].state = OUT_FREE;
        c->out[i].eos = 0;
        c->out[i].size = 0;
    }
    c->free_out_count = 0;
    c->ready_out_count = 0;
    for (int i = 0; i < MOST_OUT; i++) c->free_out[c->free_out_count++] = i;
    for (int i = 0; i < MOST_IN; i++) {
        c->in[i].state = IN_FREE;
        c->in[i].size = 0;
        c->in[i].offset = 0;
        c->in[i].flags = 0;
    }
    c->free_in_count = 0;
    for (int i = 0; i < MOST_IN; i++) c->free_in[c->free_in_count++] = i;
    c->work_in_count = 0;
}

AMediaCodec *kd_codec_create_decoder(const char *mime) {
    if (!mime || !find()) return NULL;
    struct AMediaCodec *c = calloc(1, sizeof *c);
    if (!c) return NULL;
    snprintf(c->mime, sizeof c->mime, "%s", mime);
    c->video = strncmp(mime, "video/", 6) == 0;
    c->pcm = 2;
    c->chip = desktop.chip(mime) ? 1 : 0;
    codec_name(mime, c->chip, c->name, sizeof c->name);
    void *h = handle_new(KIND_CODEC, c);
    if (!h) {
        free(c);
        return NULL;
    }
    c->self = h;
    return h;
}

AMediaCodec *kd_codec_create_decoder_for_client(const char *mime,
                                                AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                void *userdata) {
    AMediaCodec *h = kd_codec_create_decoder(mime);
    struct AMediaCodec *c = handle_get(h, KIND_CODEC);
    if (c) {
        c->rendered = onFrameRendered;
        c->rendered_user = userdata;
    }
    return h;
}

AMediaCodec *kd_codec_create_by_name(const char *name) {
    static const struct {
        const char *part;
        const char *mime;
    } names[] = {
        {"avc", "video/avc"},        {"hevc", "video/hevc"},      {"vp8", "video/x-vnd.on2.vp8"},
        {"vp9", "video/x-vnd.on2.vp9"}, {"av1", "video/av01"},    {"mpeg4", "video/mp4v-es"},
        {"h263", "video/3gpp"},      {"mpeg2", "video/mpeg2"},    {"mjpeg", "video/mjpeg"},
        {"aac", "audio/mp4a-latm"},  {"mp3", "audio/mpeg"},       {"vorbis", "audio/vorbis"},
        {"opus", "audio/opus"},      {"flac", "audio/flac"},      {"alac", "audio/alac"},
        {"ac3", "audio/ac3"},        {"eac3", "audio/eac3"},      {"amrwb", "audio/amr-wb"},
        {"amrnb", "audio/3gpp"},     {"raw", "audio/raw"},
        {"g711-alaw", "audio/g711-alaw"}, {"g711-mlaw", "audio/g711-mlaw"},
    };
    if (!name) return NULL;
    const char *part = NULL;
    if (strncmp(name, "c2.kite.chip.", 13) == 0) part = name + 13;
    else if (strncmp(name, "c2.android.", 11) == 0) part = name + 11;
    if (!part) return NULL;
    size_t n = strlen(part);
    if (n <= 8 || strcmp(part + n - 8, ".decoder") != 0) return NULL;
    char middle[64];
    size_t m = n - 8;
    if (m >= sizeof middle) return NULL;
    memcpy(middle, part, m);
    middle[m] = 0;
    for (size_t i = 0; i < sizeof names / sizeof *names; i++)
        if (strcmp(names[i].part, middle) == 0) return kd_codec_create_decoder(names[i].mime);
    return NULL;
}

AMediaCodec *kd_codec_create_by_name_for_client(const char *name,
                                                AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                void *userdata) {
    AMediaCodec *h = kd_codec_create_by_name(name);
    struct AMediaCodec *c = handle_get(h, KIND_CODEC);
    if (c) {
        c->rendered = onFrameRendered;
        c->rendered_user = userdata;
    }
    return h;
}

AMediaCodec *kd_codec_create_encoder(const char *mime) {
    (void)mime;
    return NULL;
}

AMediaCodec *kd_codec_create_encoder_for_client(const char *mime,
                                                AMediaCodecOnFrameRenderedCallback onFrameRendered,
                                                void *userdata) {
    (void)mime;
    (void)onFrameRendered;
    (void)userdata;
    return NULL;
}

media_status_t kd_codec_configure(AMediaCodec *codec, const AMediaFormat *format, ANativeWindow *surface,
                                  AMediaCrypto *crypto, uint32_t flags) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    if (!format) return AMEDIA_ERROR_INVALID_PARAMETER;
    if (crypto) return AMEDIA_ERROR_UNSUPPORTED;
    if (flags & AMEDIACODEC_CONFIGURE_FLAG_ENCODE) return AMEDIA_ERROR_UNSUPPORTED;
    if (!find()) return AMEDIA_ERROR_UNSUPPORTED;
    pthread_mutex_lock(&c->lock);
    if (c->state != 0) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    const char *mime = NULL;
    if (!kd_format_get_string((AMediaFormat *)format, "mime", &mime) || !mime) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_PARAMETER;
    }
    snprintf(c->mime, sizeof c->mime, "%s", mime);
    c->video = strncmp(c->mime, "video/", 6) == 0;
    int32_t v;
    c->width = c->height = c->rate = c->channels = c->turn = 0;
    c->pcm = 2;
    if (kd_format_get_int32((AMediaFormat *)format, "width", &v)) c->width = v;
    if (kd_format_get_int32((AMediaFormat *)format, "height", &v)) c->height = v;
    if (kd_format_get_int32((AMediaFormat *)format, "sample-rate", &v)) c->rate = v;
    if (kd_format_get_int32((AMediaFormat *)format, "channel-count", &v)) c->channels = v;
    if (kd_format_get_int32((AMediaFormat *)format, "pcm-encoding", &v)) c->pcm = v;
    if (kd_format_get_int32((AMediaFormat *)format, "rotation-degrees", &v)) c->turn = v;
    for (int i = 0; i < c->csd_count; i++) free(c->csd[i]);
    c->csd_count = 0;
    for (int i = 0; i < 4; i++) {
        char key[8];
        snprintf(key, sizeof key, "csd-%d", i);
        void *data = NULL;
        size_t size = 0;
        if (!kd_format_get_buffer((AMediaFormat *)format, key, &data, &size) || size == 0) continue;
        void *copy = malloc(size);
        if (!copy) {
            pthread_mutex_unlock(&c->lock);
            return AMEDIA_ERROR_UNKNOWN;
        }
        memcpy(copy, data, size);
        c->csd[c->csd_count] = copy;
        c->csd_len[c->csd_count] = size;
        c->csd_count++;
    }
    c->chip = desktop.chip(c->mime) ? 1 : 0;
    codec_name(c->mime, c->chip, c->name, sizeof c->name);
    c->in_size = c->video ? (size_t)c->width * (size_t)c->height / 2 : 65536;
    if (c->video && c->in_size < (1u << 20)) c->in_size = 1u << 20;
    if (c->in_size < 65536) c->in_size = 65536;
    c->surface = surface;
    connect_surface(surface);
    c->asked = kd_format_copy((AMediaFormat *)format);
    pthread_mutex_unlock(&c->lock);
    if (codec_open(c) != 0) {
        pthread_mutex_lock(&c->lock);
        if (c->asked) {
            kd_format_delete(c->asked);
            c->asked = NULL;
        }
        for (int i = 0; i < c->csd_count; i++) {
            free(c->csd[i]);
            c->csd[i] = NULL;
        }
        c->csd_count = 0;
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_UNSUPPORTED;
    }
    pthread_mutex_lock(&c->lock);
    c->state = 1;
    pthread_mutex_unlock(&c->lock);
    return AMEDIA_OK;
}

media_status_t kd_codec_start(AMediaCodec *codec) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    if (c->state != 1) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    int need_open = c->dec == NULL;
    pthread_mutex_unlock(&c->lock);
    if (need_open && codec_open(c) != 0) return AMEDIA_ERROR_UNSUPPORTED;
    pthread_mutex_lock(&c->lock);
    c->state = 2;
    c->gen++;
    c->broken = 0;
    c->ended = 0;
    c->eos_pending = 0;
    c->format_changed = 0;
    codec_free_frames(c);
    c->wake = 1;
    c->announce = c->async;
    pthread_cond_broadcast(&c->cond);
    int async = c->async;
    void *dec = c->dec;
    pthread_mutex_unlock(&c->lock);
    pthread_mutex_lock(&c->desk);
    int r = desktop.start(dec);
    pthread_mutex_unlock(&c->desk);
    if (r != 0) {
        pthread_mutex_lock(&c->lock);
        c->state = 1;
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_UNKNOWN;
    }
    if (async) {
        pthread_mutex_lock(&c->lock);
        int started = c->thread_started;
        pthread_mutex_unlock(&c->lock);
        if (!started) {
            if (pthread_create(&c->thread, NULL, async_loop, c) != 0) return AMEDIA_ERROR_UNKNOWN;
            pthread_mutex_lock(&c->lock);
            c->thread_started = 1;
            pthread_mutex_unlock(&c->lock);
        }
    }
    return AMEDIA_OK;
}

media_status_t kd_codec_stop(AMediaCodec *codec) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    stop_thread(c);
    pthread_mutex_lock(&c->lock);
    if (c->state == 0) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    // Back to configured: start() opens the decoder again.
    c->state = 1;
    drop_timed(c);
    codec_free_frames(c);
    void *dec = c->dec;
    c->dec = NULL;
    if (c->outfmt) {
        kd_format_delete(c->outfmt);
        c->outfmt = NULL;
    }
    c->broken = 0;
    c->ended = 0;
    c->eos_pending = 0;
    c->format_changed = 0;
    pthread_mutex_unlock(&c->lock);
    if (dec) {
        pthread_mutex_lock(&c->desk);
        desktop.close(dec);
        pthread_mutex_unlock(&c->desk);
    }
    return AMEDIA_OK;
}

media_status_t kd_codec_flush(AMediaCodec *codec) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    if (c->state != 2) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    c->gen++;
    drop_timed(c);
    codec_free_frames(c);
    c->format_changed = 0;
    c->ended = 0;
    c->eos_pending = 0;
    c->broken = 0;
    c->wake = 1;
    pthread_cond_broadcast(&c->cond);
    void *dec = c->dec;
    pthread_mutex_unlock(&c->lock);
    pthread_mutex_lock(&c->desk);
    desktop.flush(dec);
    pthread_mutex_unlock(&c->desk);
    return AMEDIA_OK;
}

void kd_codec_delete(AMediaCodec *codec) {
    struct AMediaCodec *c = handle_drop(codec, KIND_CODEC);
    if (!c) return;
    stop_thread(c);
    stop_clock(c);
    pthread_mutex_lock(&c->lock);
    codec_free_frames(c);
    void *dec = c->dec;
    c->dec = NULL;
    if (c->asked) {
        kd_format_delete(c->asked);
        c->asked = NULL;
    }
    if (c->outfmt) {
        kd_format_delete(c->outfmt);
        c->outfmt = NULL;
    }
    for (int i = 0; i < c->csd_count; i++) free(c->csd[i]);
    for (int i = 0; i < MOST_IN; i++) free(c->in[i].mem);
    for (int i = 0; i < MOST_OUT; i++) free(c->out[i].mem);
    pthread_mutex_unlock(&c->lock);
    if (dec) {
        pthread_mutex_lock(&c->desk);
        desktop.close(dec);
        pthread_mutex_unlock(&c->desk);
    }
    free(c);
}

uint8_t *kd_codec_get_input_buffer(AMediaCodec *codec, size_t idx, size_t *out_size) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c || idx >= MOST_IN) return NULL;
    pthread_mutex_lock(&c->lock);
    struct in_slot *s = &c->in[idx];
    if (s->state == IN_QUEUED) {
        pthread_mutex_unlock(&c->lock);
        return NULL;
    }
    if (!s->mem) {
        s->mem = malloc(c->in_size);
        if (!s->mem) {
            pthread_mutex_unlock(&c->lock);
            return NULL;
        }
        s->cap = c->in_size;
    }
    if (out_size) *out_size = s->cap;
    uint8_t *result = s->mem;
    pthread_mutex_unlock(&c->lock);
    return result;
}

uint8_t *kd_codec_get_output_buffer(AMediaCodec *codec, size_t idx, size_t *out_size) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c || idx >= MOST_OUT) return NULL;
    pthread_mutex_lock(&c->lock);
    struct out_slot *o = &c->out[idx];
    if (o->state == OUT_FREE || o->eos) {
        pthread_mutex_unlock(&c->lock);
        return NULL;
    }
    if (c->video && c->surface) {
        pthread_mutex_unlock(&c->lock);
        return NULL;
    }
    if (o->frame) {
        size_t size = output_size(c, o);
        if (size == 0) {
            pthread_mutex_unlock(&c->lock);
            return NULL;
        }
        void *mem = realloc(o->mem, size);
        if (!mem) {
            pthread_mutex_unlock(&c->lock);
            return NULL;
        }
        o->mem = mem;
        o->cap = size;
        void *frame = o->frame;
        o->frame = NULL;
        void *dec = c->dec;
        int video = c->video;
        int w = (int)o->width, h = (int)o->height;
        pthread_mutex_unlock(&c->lock);
        pthread_mutex_lock(&c->desk);
        int r = video ? desktop.copy(dec, frame, mem, w, h, 0) : desktop.sound(dec, frame, mem, (int)size);
        pthread_mutex_unlock(&c->desk);
        desktop.free_frame(dec, frame);
        pthread_mutex_lock(&c->lock);
        if (r < 0) {
            o->size = 0;
            pthread_mutex_unlock(&c->lock);
            return NULL;
        }
        o->size = video ? size : (size_t)r;
    }
    if (out_size) *out_size = o->size;
    uint8_t *result = o->mem;
    pthread_mutex_unlock(&c->lock);
    return result;
}

static int64_t deadline_of(int64_t timeoutUs) {
    if (timeoutUs < 0) return 0;
    if (timeoutUs == 0) return -1;
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (int64_t)now.tv_sec * 1000000000 + now.tv_nsec + timeoutUs * 1000;
}

static int wait_until(struct AMediaCodec *c, int64_t deadline) {
    if (deadline < 0) return 0;
    if (deadline == 0) {
        pthread_cond_wait(&c->cond, &c->lock);
        return 1;
    }
    struct timespec until;
    until.tv_sec = (long)(deadline / 1000000000);
    until.tv_nsec = (long)(deadline % 1000000000);
    return pthread_cond_timedwait_monotonic_np(&c->cond, &c->lock, &until) == 0;
}

ssize_t kd_codec_dequeue_input_buffer(AMediaCodec *codec, int64_t timeoutUs) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    int64_t deadline = deadline_of(timeoutUs);
    for (;;) {
        pthread_mutex_lock(&c->lock);
        if (c->state != 2 || c->broken) {
            pthread_mutex_unlock(&c->lock);
            return AMEDIA_ERROR_INVALID_OPERATION;
        }
        if (c->free_in_count > 0) {
            int idx = c->free_in[0];
            for (int i = 1; i < c->free_in_count; i++) c->free_in[i - 1] = c->free_in[i];
            c->free_in_count--;
            c->in[idx].state = IN_TAKEN;
            pthread_mutex_unlock(&c->lock);
            return idx;
        }
        pthread_mutex_unlock(&c->lock);
        if (pump(c)) continue;
        pthread_mutex_lock(&c->lock);
        if (c->free_in_count > 0 || c->state != 2 || c->broken) {
            pthread_mutex_unlock(&c->lock);
            continue;
        }
        int woke = wait_until(c, deadline);
        pthread_mutex_unlock(&c->lock);
        if (!woke) return AMEDIACODEC_INFO_TRY_AGAIN_LATER;
    }
}

media_status_t kd_codec_queue_input_buffer(AMediaCodec *codec, size_t idx, off_t offset, size_t size,
                                           uint64_t time, uint32_t flags) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c || idx >= MOST_IN) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    if (c->state != 2) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    struct in_slot *s = &c->in[idx];
    if (s->state == IN_QUEUED) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    if (offset < 0 || (size_t)offset + size > s->cap) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_PARAMETER;
    }
    s->offset = (size_t)offset;
    s->size = size;
    s->pts = (int64_t)time;
    s->flags = flags;
    s->state = IN_QUEUED;
    c->work_in[c->work_in_count++] = (int)idx;
    c->wake = 1;
    pthread_cond_broadcast(&c->cond);
    int async = c->async;
    pthread_mutex_unlock(&c->lock);
    if (!async) pump(c);
    return AMEDIA_OK;
}

media_status_t kd_codec_queue_secure_input_buffer(AMediaCodec *codec, size_t idx, off_t offset,
                                                  AMediaCodecCryptoInfo *crypto, uint64_t time,
                                                  uint32_t flags) {
    (void)idx;
    (void)offset;
    (void)crypto;
    (void)time;
    (void)flags;
    if (!handle_get(codec, KIND_CODEC)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

ssize_t kd_codec_dequeue_output_buffer(AMediaCodec *codec, AMediaCodecBufferInfo *info, int64_t timeoutUs) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    if (!info) return AMEDIA_ERROR_INVALID_PARAMETER;
    int64_t deadline = deadline_of(timeoutUs);
    for (;;) {
        pthread_mutex_lock(&c->lock);
        if (c->state != 2 || c->broken) {
            pthread_mutex_unlock(&c->lock);
            return AMEDIA_ERROR_INVALID_OPERATION;
        }
        if (c->format_changed) {
            c->format_changed = 0;
            pthread_mutex_unlock(&c->lock);
            return AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED;
        }
        if (c->ready_out_count > 0) {
            int idx = c->ready_out[0];
            for (int i = 1; i < c->ready_out_count; i++) c->ready_out[i - 1] = c->ready_out[i];
            c->ready_out_count--;
            struct out_slot *o = &c->out[idx];
            o->state = OUT_TAKEN;
            info->offset = 0;
            info->size = (int32_t)output_size(c, o);
            info->presentationTimeUs = o->pts;
            info->flags = o->eos ? AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM : 0;
            pthread_mutex_unlock(&c->lock);
            return idx;
        }
        pthread_mutex_unlock(&c->lock);
        if (pump(c)) continue;
        pthread_mutex_lock(&c->lock);
        if (c->format_changed || c->ready_out_count > 0 || c->state != 2 || c->broken) {
            pthread_mutex_unlock(&c->lock);
            continue;
        }
        int woke = wait_until(c, deadline);
        pthread_mutex_unlock(&c->lock);
        if (!woke) return AMEDIACODEC_INFO_TRY_AGAIN_LATER;
    }
}

AMediaFormat *kd_codec_get_output_format(AMediaCodec *codec) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return NULL;
    pthread_mutex_lock(&c->lock);
    AMediaFormat *m = c->outfmt ? kd_format_copy(c->outfmt) : c->asked ? kd_format_copy(c->asked) : NULL;
    pthread_mutex_unlock(&c->lock);
    return m;
}

AMediaFormat *kd_codec_get_input_format(AMediaCodec *codec) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return NULL;
    pthread_mutex_lock(&c->lock);
    AMediaFormat *m = c->asked ? kd_format_copy(c->asked) : NULL;
    pthread_mutex_unlock(&c->lock);
    return m;
}

AMediaFormat *kd_codec_get_buffer_format(AMediaCodec *codec, size_t idx) {
    (void)idx;
    return kd_codec_get_output_format(codec);
}

// Gives a buffer back; its picture is shown at the time `at`, or at once for 0.
static media_status_t release(AMediaCodec *codec, size_t idx, bool render, int64_t at) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c || idx >= MOST_OUT) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    struct out_slot *o = &c->out[idx];
    if (o->state == OUT_FREE) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    struct timed t = {
        .frame = o->frame, .pts = o->pts, .at = at, .width = (int)o->width, .height = (int)o->height};
    o->frame = NULL;
    o->state = OUT_FREE;
    o->eos = 0;
    o->size = 0;
    c->free_out[c->free_out_count++] = (int)idx;
    c->wake = 1;
    pthread_cond_broadcast(&c->cond);
    struct window *surface = render && c->video ? c->surface : NULL;
    void *dec = c->dec;
    int64_t wait = at ? at - now_ns() : 0;
    // A time more than a second away is no time of this clock: Android shows such a picture at once too.
    if (t.frame && surface && wait > SOON && wait < 1000000000 && c->timed_count < MOST_TIMED) {
        if (!c->clock_started) c->clock_started = pthread_create(&c->clock, NULL, clock_loop, c) == 0;
        if (c->clock_started) {
            int place = c->timed_count++;
            for (; place > 0 && c->timed[place - 1].at > at; place--) c->timed[place] = c->timed[place - 1];
            c->timed[place] = t;
            pthread_cond_broadcast(&c->clock_cond);
            t.frame = NULL;
        }
    }
    pthread_mutex_unlock(&c->lock);
    if (t.frame) show_and_free(c, dec, surface, &t);
    return AMEDIA_OK;
}

media_status_t kd_codec_release_output_buffer(AMediaCodec *codec, size_t idx, bool render) {
    return release(codec, idx, render, 0);
}

media_status_t kd_codec_release_output_buffer_at_time(AMediaCodec *codec, size_t idx, int64_t timestampNs) {
    return release(codec, idx, true, timestampNs);
}

media_status_t kd_codec_set_output_surface(AMediaCodec *codec, ANativeWindow *surface) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    if (c->state == 0) {
        pthread_mutex_unlock(&c->lock);
        return AMEDIA_ERROR_INVALID_OPERATION;
    }
    drop_timed(c);
    c->surface = surface;
    connect_surface(surface);
    if (c->outfmt) {
        kd_format_delete(c->outfmt);
        c->outfmt = NULL;
    }
    pthread_mutex_unlock(&c->lock);
    return AMEDIA_OK;
}

media_status_t kd_codec_set_parameters(AMediaCodec *codec, const AMediaFormat *params) {
    (void)params;
    if (!handle_get(codec, KIND_CODEC)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_OK;
}

media_status_t kd_codec_get_name(AMediaCodec *codec, char **out_name) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    if (!out_name) return AMEDIA_ERROR_INVALID_PARAMETER;
    *out_name = text_copy(c->name);
    return *out_name ? AMEDIA_OK : AMEDIA_ERROR_UNKNOWN;
}

void kd_codec_release_name(AMediaCodec *codec, char *name) {
    (void)codec;
    free(name);
}

media_status_t kd_codec_set_async_notify(AMediaCodec *codec, AMediaCodecOnAsyncNotifyCallback callback,
                                         void *userdata) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    c->cb = callback;
    c->cb_user = userdata;
    c->async = callback.onAsyncInputAvailable != NULL || callback.onAsyncOutputAvailable != NULL ||
               callback.onAsyncFormatChanged != NULL || callback.onAsyncError != NULL;
    if (c->async && c->state == 2) {
        c->announce = 1;
        c->wake = 1;
        pthread_cond_broadcast(&c->cond);
    }
    pthread_mutex_unlock(&c->lock);
    return AMEDIA_OK;
}

media_status_t kd_codec_set_on_frame_rendered(AMediaCodec *codec,
                                              AMediaCodecOnFrameRenderedCallback callback, void *userdata) {
    struct AMediaCodec *c = handle_get(codec, KIND_CODEC);
    if (!c) return AMEDIA_ERROR_INVALID_OBJECT;
    pthread_mutex_lock(&c->lock);
    c->rendered = callback;
    c->rendered_user = userdata;
    pthread_mutex_unlock(&c->lock);
    return AMEDIA_OK;
}

media_status_t kd_codec_create_input_surface(AMediaCodec *codec, ANativeWindow **surface) {
    (void)surface;
    if (!handle_get(codec, KIND_CODEC)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

media_status_t kd_codec_create_persistent_input_surface(ANativeWindow **surface) {
    (void)surface;
    return AMEDIA_ERROR_UNSUPPORTED;
}

media_status_t kd_codec_set_input_surface(AMediaCodec *codec, ANativeWindow *surface) {
    (void)surface;
    if (!handle_get(codec, KIND_CODEC)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

media_status_t kd_codec_signal_end_of_input(AMediaCodec *codec) {
    if (!handle_get(codec, KIND_CODEC)) return AMEDIA_ERROR_INVALID_OBJECT;
    return AMEDIA_ERROR_UNSUPPORTED;
}

void kd_codec_release_crypto(AMediaCodec *codec) {
    (void)codec;
}

bool kd_action_is_recoverable(int32_t code) { return code == 2; }
bool kd_action_is_transient(int32_t code) { return code == 1; }
