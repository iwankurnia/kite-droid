// The app's side of a camera (docs/camera.md, M6.2): the words it says to the helper (view_shared.h), and the
// pictures that the helper shares, drawn into the app's buffers: on the chip where there is one, else on the
// processor. Android's side: runtime/native/camera.c.
//
// One thread of the app's calls kd_camera_next, draws what came and frees it. kd_camera_ask may be called
// from any thread: a packet is sent whole.
#define _GNU_SOURCE
#include "media.h"
#include "internal.h"
#include "../view_shared.h"

#include <errno.h>
#include <linux/dma-buf.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <unistd.h>

#include <drm_fourcc.h>
#include <libavutil/imgutils.h>
#include <libavutil/pixdesc.h>

#define EXPORT __attribute__((visibility("default")))

enum { MOST_STREAMS = 3, POOLS = 4 };

struct stream {
    uint32_t number;  // 0: free
    int width, height, format;
    int64_t size;  // of a place
    uint8_t *memory;
    AVBufferRef *chip;  // surfaces to bring pictures up to; NULL: none yet, or none to be had
    int chip_tried;
    AVCodecContext *jpeg;
};

struct connection {
    int fd;
    struct stream streams[MOST_STREAMS];
    AVBufferRef *pools[POOLS];  // NV12 surfaces of the sizes the app reads
    int next_pool;
    struct SwsContext *sws;
    uint8_t *turned;
    size_t turned_size;
    int64_t chip_drawn, soft_drawn;
    int told;
};

// A picture, from the message until kd_camera_free.
struct picture {
    struct connection *c;
    uint32_t stream;
    int place;
    AVFrame *memory;  // the shared memory itself, or a JPEG picture that the processor took apart
    AVFrame *surface;
};

EXPORT void *kd_camera_connect(int fd) {
    struct connection *c = calloc(1, sizeof *c);
    if (c) c->fd = fd;
    return c;
}

// 0, or an errno.
EXPORT int kd_camera_ask(void *connection, int what, int stream, int camera, int width, int height,
                         int rate) {
    struct connection *c = connection;
    struct view_asked asked = {(uint32_t)what, (uint32_t)stream, camera, width, height, rate};
    return send(c->fd, &asked, sizeof asked, MSG_NOSIGNAL | MSG_DONTWAIT) == sizeof asked ? 0 : errno;
}

static void forget(struct stream *s) {
    if (s->memory) munmap(s->memory, (size_t)s->size * VIEW_PLACES);
    av_buffer_unref(&s->chip);
    avcodec_free_context(&s->jpeg);
    *s = (struct stream){0};
}

// After the last kd_camera_next: the thread that called it has ended.
EXPORT void kd_camera_close(void *connection) {
    struct connection *c = connection;
    if (!c) return;
    for (int i = 0; i < MOST_STREAMS; i++) forget(&c->streams[i]);
    for (int i = 0; i < POOLS; i++) av_buffer_unref(&c->pools[i]);
    sws_freeContext(c->sws);
    free(c->turned);
    close(c->fd);
    free(c);
}

static struct stream *stream_of(struct connection *c, uint32_t number) {
    for (int i = 0; i < MOST_STREAMS; i++)
        if (c->streams[i].number == number) return &c->streams[i];
    return NULL;
}

static void opened(struct connection *c, const struct view_told *told, int memory) {
    struct stream *s = stream_of(c, told->stream);
    if (s) forget(s);
    if (told->error || memory < 0) return;
    s = stream_of(c, 0);
    if (!s || told->count != VIEW_PLACES) return;
    void *at = mmap(NULL, (size_t)told->size * VIEW_PLACES, PROT_READ, MAP_SHARED, memory, 0);
    if (at == MAP_FAILED) return;
    *s = (struct stream){.number = told->stream, .width = told->width, .height = told->height,
                         .format = told->format, .size = told->size, .memory = at};
}

static enum AVPixelFormat pixels(int format) {
    switch (format) {
        case VIEW_NV12: return AV_PIX_FMT_NV12;
        case VIEW_I420: return AV_PIX_FMT_YUV420P;
        case VIEW_YUY2: return AV_PIX_FMT_YUYV422;
        case VIEW_UYVY: return AV_PIX_FMT_UYVY422;
        case VIEW_RGBX: return AV_PIX_FMT_RGB0;
        case VIEW_BGRX: return AV_PIX_FMT_BGR0;
        default: return AV_PIX_FMT_NONE;
    }
}

static AVBufferRef *surfaces(enum AVPixelFormat kind, int width, int height, int count) {
    AVBufferRef *ref = kd_chip_device() ? av_hwframe_ctx_alloc(kd_chip_device()) : NULL;
    if (!ref) return NULL;
    AVHWFramesContext *f = (AVHWFramesContext *)ref->data;
    f->format = AV_PIX_FMT_VAAPI;
    f->sw_format = kind;
    f->width = width;
    f->height = height;
    f->initial_pool_size = count;
    if (av_hwframe_ctx_init(ref) < 0) av_buffer_unref(&ref);
    return ref;
}

static enum AVPixelFormat prefer_chip(AVCodecContext *c, const enum AVPixelFormat *offered) {
    (void)c;
    for (int i = 0; offered[i] != AV_PIX_FMT_NONE; i++)
        if (offered[i] == AV_PIX_FMT_VAAPI) return offered[i];
    return offered[0];
}

static AVCodecContext *jpeg_decoder(void) {
    AVCodecContext *c = avcodec_alloc_context3(avcodec_find_decoder(AV_CODEC_ID_MJPEG));
    if (!c) return NULL;
    c->thread_count = 1;
    if (kd_media_chip("video/mjpeg")) {
        c->hw_device_ctx = av_buffer_ref(kd_chip_device());
        c->extra_hw_frames = 2;
        c->get_format = prefer_chip;
    }
    if (avcodec_open2(c, c->codec, NULL) < 0) avcodec_free_context(&c);
    return c;
}

// A JPEG picture taken apart, on the chip if it can. NULL for one that is broken: webcams send such.
static AVFrame *unpack(struct stream *s, const uint8_t *data, int64_t size) {
    AVPacket *p = av_packet_alloc();
    AVFrame *f = av_frame_alloc();
    if (!s->jpeg) s->jpeg = jpeg_decoder();
    // Copied: the decoder wants room after the end, and the shared memory is not ours to write to.
    int good = p && f && s->jpeg && size > 0 && size <= s->size && av_new_packet(p, (int)size) == 0;
    if (good) {
        memcpy(p->data, data, (size_t)size);
        good = avcodec_send_packet(s->jpeg, p) == 0 && avcodec_receive_frame(s->jpeg, f) == 0;
    }
    av_packet_free(&p);
    if (!good) av_frame_free(&f);
    return f;
}

static struct picture *taken(struct connection *c, const struct view_told *told) {
    struct stream *s = stream_of(c, told->stream);
    if (!s || told->place < 0 || told->place >= VIEW_PLACES) return NULL;
    struct picture *p = calloc(1, sizeof *p);
    if (!p) return NULL;
    *p = (struct picture){.c = c, .stream = told->stream, .place = told->place};
    uint8_t *at = s->memory + s->size * told->place;
    if (s->format == VIEW_MJPG) {
        AVFrame *f = unpack(s, at, told->size);
        if (f && f->format == AV_PIX_FMT_VAAPI) {
            p->surface = f;
        } else {
            p->memory = f;
        }
    } else if ((p->memory = av_frame_alloc())) {
        int64_t where[3];
        int line[3];
        view_layout(s->format, s->width, s->height, where, line);
        AVFrame *f = p->memory;
        f->width = s->width;
        f->height = s->height;
        f->format = pixels(s->format);
        for (int i = 0; i < 3; i++) {
            f->data[i] = line[i] ? at + where[i] : NULL;
            f->linesize[i] = line[i];
        }
        f->color_range = told->full_range ? AVCOL_RANGE_JPEG : AVCOL_RANGE_MPEG;
        f->colorspace = told->bt709 ? AVCOL_SPC_BT709 : AVCOL_SPC_SMPTE170M;
    }
    if (p->memory || p->surface) return p;
    kd_camera_free(p);
    return NULL;
}

// Takes one message, without waiting for it. 1: `into` has it; 0: there is none; -1: the helper has gone.
// into = {what, stream, error, camera, facing, width, height, count, time in ns, picture, then
// VIEW_MODES times width, height, rate}. A picture that cannot be used comes as 0.
EXPORT int kd_camera_next(void *connection, int64_t *into) {
    struct connection *c = connection;
    struct view_told told = {0};
    union {
        struct cmsghdr head;
        char room[CMSG_SPACE(sizeof(int))];
    } extra;
    struct iovec part = {&told, sizeof told};
    struct msghdr m = {.msg_iov = &part, .msg_iovlen = 1, .msg_control = &extra,
                       .msg_controllen = sizeof extra};
    ssize_t n;
    do {
        n = recvmsg(c->fd, &m, MSG_DONTWAIT | MSG_CMSG_CLOEXEC);
    } while (n < 0 && errno == EINTR);
    if (n < 0 && errno == EAGAIN) return 0;
    if (n < (ssize_t)VIEW_TOLD_HEAD) return -1;
    int memory = -1;
    struct cmsghdr *first = CMSG_FIRSTHDR(&m);
    if (first && first->cmsg_level == SOL_SOCKET && first->cmsg_type == SCM_RIGHTS)
        memcpy(&memory, CMSG_DATA(first), sizeof memory);
    struct picture *picture = NULL;
    if (told.what == TOLD_OPEN) opened(c, &told, memory);
    if (told.what == TOLD_OPEN && !told.error && !stream_of(c, told.stream)) told.error = ENOMEM;
    if (told.what == TOLD_CLOSED && stream_of(c, told.stream)) forget(stream_of(c, told.stream));
    if (told.what == TOLD_PICTURE && (picture = taken(c, &told))) {
        // The picture's own size: only the first message of a stream has one, and a JPEG may differ from it.
        const AVFrame *f = picture->memory ? picture->memory : picture->surface;
        told.width = f->width;
        told.height = f->height;
    }
    if (memory >= 0) close(memory);
    int64_t head[] = {told.what, told.stream, told.error, told.camera, told.facing, told.width, told.height,
                      told.count, told.ns, (int64_t)(intptr_t)picture};
    memcpy(into, head, sizeof head);
    into += sizeof head / sizeof *head;
    for (int i = 0; i < VIEW_MODES; i++) {
        *into++ = told.modes[i].width;
        *into++ = told.modes[i].height;
        *into++ = told.modes[i].rate;
    }
    return 1;
}

// The picture as a surface of the chip's, brought up at the first need. NULL without a chip.
static AVFrame *on_chip(struct picture *p) {
    if (p->surface || !p->memory) return p->surface;
    struct stream *s = stream_of(p->c, p->stream);
    if (!s) return NULL;
    if (!s->chip_tried) {
        s->chip_tried = 1;
        s->chip = surfaces(p->memory->format, p->memory->width, p->memory->height, 2);
    }
    if (!s->chip) return NULL;
    AVFrame *f = av_frame_alloc();
    // Mapping the chip's memory is four fifths of what this costs (0.9 ms for 720p), the copy one. Kept
    // mapped it would be cheaper, but VA-API forbids that while the chip reads it.
    if (!f || av_hwframe_get_buffer(s->chip, f, 0) < 0 || av_hwframe_transfer_data(f, p->memory, 0) < 0) {
        av_frame_free(&f);
        av_buffer_unref(&s->chip);  // not for every picture anew
        return NULL;
    }
    f->color_range = p->memory->color_range;
    f->colorspace = p->memory->colorspace;
    return p->surface = f;
}

// Surfaces that pictures of this size are made in before the app reads them.
static AVBufferRef *pool(struct connection *c, int width, int height) {
    for (int i = 0; i < POOLS; i++) {
        AVHWFramesContext *f = c->pools[i] ? (AVHWFramesContext *)c->pools[i]->data : NULL;
        if (f && f->width == width && f->height == height) return c->pools[i];
    }
    int at = c->next_pool++ % POOLS;
    av_buffer_unref(&c->pools[at]);
    return c->pools[at] = surfaces(AV_PIX_FMT_NV12, width, height, 1);
}

static void plane(uint8_t *into, int into_line, const uint8_t *from, int from_line, int bytes, int rows) {
    for (int i = 0; i < rows; i++)
        memcpy(into + (size_t)i * into_line, from + (ptrdiff_t)i * from_line, bytes);
}

static void sync_memory(const int64_t *b, uint64_t when) {
    struct dma_buf_sync y = {when | DMA_BUF_SYNC_WRITE};
    if (!b[11]) ioctl((int)b[2], DMA_BUF_IOCTL_SYNC, &y);
}

static uint8_t *map_buffer(const int64_t *b, size_t *size) {
    *size = (size_t)(b[7] | (int64_t)((uint64_t)b[8] << 32));
    uint8_t *at = mmap(NULL, *size, PROT_READ | PROT_WRITE, MAP_SHARED, (int)b[2], 0);
    return at == MAP_FAILED ? NULL : at;
}

static int64_t colours_at(const int64_t *b) {
    return b[5] * ((b[4] + 1) & ~1);
}

// Into a window's buffer, on the chip. 0 if done.
static int draw_on_chip(struct picture *p, struct kd_draw *how, const int64_t *b) {
    AVFrame *from = on_chip(p);
    if (!from) return -1;
    if (b[6] != DRM_FORMAT_NV12) {
        if (b[11]) return -1;
        how->buffer = b;
        return kd_chip_draw(from, how);
    }
    AVBufferRef *ref = pool(p->c, how->width, how->height);
    AVFrame *made = ref ? av_frame_alloc() : NULL, *read = made ? av_frame_alloc() : NULL;
    int r = -1;
    size_t size;
    if (read && av_hwframe_get_buffer(ref, made, 0) >= 0) {
        how->yuv = 1;
        how->surface = (VASurfaceID)(uintptr_t)made->data[3];
        r = kd_chip_draw(from, how);
        read->format = AV_PIX_FMT_NV12;
        // T21: the chip copies it into memory that the processor reads at its usual speed.
        if (!r) r = av_hwframe_transfer_data(read, made, 0);
        uint8_t *into = r ? NULL : map_buffer(b, &size);
        if (into) {
            plane(into, (int)b[5], read->data[0], read->linesize[0], how->width, how->height);
            plane(into + colours_at(b), (int)b[5], read->data[1], read->linesize[1], (how->width + 1) & ~1,
                  (how->height + 1) / 2);
            munmap(into, size);
        } else if (!r) {
            r = -1;
        }
    }
    av_frame_free(&read);
    av_frame_free(&made);
    return r;
}

static int chroma(enum AVPixelFormat format, int vertical) {
    const AVPixFmtDescriptor *d = av_pix_fmt_desc_get(format);
    return vertical ? 1 << d->log2_chroma_h : 1 << d->log2_chroma_w;
}

// The chip's picture in plain memory. Not its JPEG's surface itself (IMC3): Intel's driver hands out the
// planes of colour in the wrong order, or in NV12 pure nonsense, and calls both a success. Its copier reads
// it rightly, so that makes an ordinary surface of it first.
static AVFrame *read_back(struct picture *p) {
    const AVFrame *from = p->surface;
    AVBufferRef *ref = pool(p->c, from->width, from->height);
    AVFrame *made = ref ? av_frame_alloc() : NULL, *read = made ? av_frame_alloc() : NULL;
    int r = -1;
    if (read && av_hwframe_get_buffer(ref, made, 0) >= 0) {
        struct kd_draw all = {.width = from->width, .height = from->height, .across = from->width,
                              .down = from->height, .yuv = 1,
                              .surface = (VASurfaceID)(uintptr_t)made->data[3]};
        r = kd_chip_draw(from, &all);
        read->format = AV_PIX_FMT_NV12;
        if (!r) r = av_hwframe_transfer_data(read, made, 0);
        // What the copier makes of every picture (chip.c): a JPEG's own colours.
        read->color_range = AVCOL_RANGE_JPEG;
        read->colorspace = AVCOL_SPC_SMPTE170M;
    }
    av_frame_free(&made);
    if (r) av_frame_free(&read);
    return read;
}

// Into plain rows, on the processor. `kind`: RGBA, RGB0 or NV12.
static int draw_soft(struct picture *p, const struct kd_draw *how, enum AVPixelFormat kind, uint8_t *out[2],
                     int line) {
    struct connection *c = p->c;
    if (!p->memory && p->surface) p->memory = read_back(p);
    AVFrame *f = p->memory;
    if (!f) return -5;
    enum AVPixelFormat from = f->format;
    const AVPixFmtDescriptor *d = av_pix_fmt_desc_get(from);
    // The part begins where a pair of colours does.
    int x = how->x - how->x % chroma(from, 0), y = how->y - how->y % chroma(from, 1);
    const uint8_t *at[4] = {0};
    for (int i = 0; i < 4 && f->data[i]; i++) {
        // Bytes from one pixel to the next, or from one pair of colours to the next.
        int apart = av_image_get_linesize(from, 64, i) * (i ? chroma(from, 0) : 1) / 64;
        int px = i ? x / chroma(from, 0) * apart : x * apart;
        at[i] = f->data[i] + (ptrdiff_t)(i ? y / chroma(from, 1) : y) * f->linesize[i] + px;
    }
    int aside = how->turn == 90 || how->turn == 270;
    int w = aside ? how->height : how->width, h = aside ? how->width : how->height;
    int turned = (how->turn || how->mirrored) && kind != AV_PIX_FMT_NV12;
    uint8_t *to[4] = {out[0], out[1], NULL, NULL};
    int lines[4] = {line, out[1] ? line : 0, 0, 0};
    if (turned) {
        size_t need = (size_t)w * 4 * (size_t)h;
        if (need > c->turned_size) {
            free(c->turned);
            c->turned = malloc(need);
            c->turned_size = c->turned ? need : 0;
        }
        if (!c->turned) return -12;
        to[0] = c->turned;
        lines[0] = w * 4;
    }
    c->sws = sws_getCachedContext(c->sws, how->across, how->down, from, w, h, kind, SWS_FAST_BILINEAR, NULL,
                                  NULL, NULL);
    if (!c->sws) return -6;
    int full = f->color_range == AVCOL_RANGE_JPEG || (d->flags & AV_PIX_FMT_FLAG_RGB);
    sws_setColorspaceDetails(c->sws, sws_getCoefficients(kd_space(f)), full,
                             sws_getCoefficients(SWS_CS_ITU601), 1, 0, 1 << 16, 1 << 16);
    sws_scale(c->sws, at, f->linesize, 0, how->down, to, lines);
    if (!turned) return 0;
    for (int row = 0; row < how->height; row++) {
        uint32_t *into = (uint32_t *)(void *)(out[0] + (size_t)row * line);
        for (int i = 0; i < how->width; i++) {
            int sx = how->turn == 90    ? row
                     : how->turn == 180 ? w - 1 - i
                     : how->turn == 270 ? w - 1 - row
                                        : i;
            int sy = how->turn == 90    ? h - 1 - i
                     : how->turn == 180 ? h - 1 - row
                     : how->turn == 270 ? i
                                        : row;
            if (how->mirrored) sx = w - 1 - sx;
            into[i] = ((uint32_t *)(void *)c->turned)[(size_t)sy * w + sx];
        }
    }
    return 0;
}

// how = {x, y, across, down: the part, in millionths of the picture's size; turn: 0, 90, 180 or 270 degrees
// clockwise; bit 0: mirrored, before it is turned; bit 1: all of the part is shown, with black around it, and
// nothing of it turned or cut (a shared screen, into an RGBA buffer)}
static int part_of(const struct picture *p, const int *how, int width, int height, struct kd_draw *draw) {
    const AVFrame *f = p->surface ? p->surface : p->memory;
    const int whole = 1000000;
    if (!f || width < 1 || height < 1) return 0;
    for (int i = 0; i < 4; i++)
        if (how[i] < 0 || how[i] > whole) return 0;
    *draw = (struct kd_draw){.turn = how[4], .mirrored = how[5] & 1, .width = width, .height = height};
    draw->x = (int)((int64_t)f->width * how[0] / whole);
    draw->y = (int)((int64_t)f->height * how[1] / whole);
    draw->across = (int)((int64_t)f->width * how[2] / whole);
    draw->down = (int)((int64_t)f->height * how[3] / whole);
    if (draw->x + draw->across > f->width) draw->across = f->width - draw->x;
    if (draw->y + draw->down > f->height) draw->down = f->height - draw->y;
    if (draw->across < 16 || draw->down < 16) return 0;
    if (how[5] & 2) {
        if ((int64_t)draw->across * height > (int64_t)width * draw->down) {
            draw->edge = (height - (int)((int64_t)width * draw->down / draw->across)) / 2;
        } else {
            draw->side = (width - (int)((int64_t)height * draw->across / draw->down)) / 2;
        }
    }
    return 1;
}

// The picture into a window's buffer: b as for kd_media_show, or with NV12 as its kind for memory with the
// brightness first and the colours after it. 0 if done.
EXPORT int kd_camera_draw(void *picture, const int *how, const int64_t *b) {
    struct picture *p = picture;
    struct kd_draw draw;
    int nv12 = b[6] == DRM_FORMAT_NV12;
    if (!nv12 && b[6] != DRM_FORMAT_XBGR8888 && b[6] != DRM_FORMAT_ABGR8888) return -2;
    if (!part_of(p, how, (int)b[3], (int)b[4], &draw)) return -2;
    int r = draw_on_chip(p, &draw, b);
    if (!r) {
        p->c->chip_drawn++;
        return 0;
    }
    if (kd_chip_device() && !b[11] && !p->c->told) {
        p->c->told = 1;
        fprintf(stderr, "camera: the graphics chip did not draw the picture: %d\n", r);
    }
    size_t size;
    uint8_t *at = map_buffer(b, &size);
    if (!at) return -6;
    uint8_t *out[2] = {at, nv12 ? at + colours_at(b) : NULL};
    sync_memory(b, DMA_BUF_SYNC_START);
    if (draw.side || draw.edge) {
        // Black first, then the picture in the middle of it.
        for (int y = 0; y < draw.height; y++) {
            uint32_t *row = (uint32_t *)(void *)(at + (size_t)y * (size_t)b[5]);
            for (int x = 0; x < draw.width; x++) row[x] = 0xff000000u;
        }
        out[0] += (size_t)draw.edge * (size_t)b[5] + (size_t)draw.side * 4;
        draw.width -= 2 * draw.side;
        draw.height -= 2 * draw.edge;
    }
    r = draw_soft(p, &draw, nv12 ? AV_PIX_FMT_NV12 : AV_PIX_FMT_RGBA, out, (int)b[5]);
    sync_memory(b, DMA_BUF_SYNC_END);
    munmap(at, size);
    p->c->soft_drawn++;
    return r;
}

// The picture into the app's own memory, for a photo or the old camera's callbacks. kind: 0 NV12, 1 RGBA.
// Rows as long as the picture is wide (an even number for NV12). 0 if done.
EXPORT int kd_camera_copy(void *picture, const int *how, void *into, int width, int height, int kind) {
    struct kd_draw draw;
    if (!part_of(picture, how, width, height, &draw)) return -2;
    int line = kind ? width * 4 : (width + 1) & ~1;
    uint8_t *out[2] = {into, kind ? NULL : (uint8_t *)into + (size_t)line * (size_t)((height + 1) & ~1)};
    return draw_soft(picture, &draw, kind ? AV_PIX_FMT_RGBA : AV_PIX_FMT_NV12, out, line);
}

// How many pictures the chip (1) or the processor (0) has drawn into buffers.
EXPORT int64_t kd_camera_drawn(void *connection, int chip) {
    struct connection *c = connection;
    return chip ? c->chip_drawn : c->soft_drawn;
}

// Gives the picture's place back to the helper.
EXPORT void kd_camera_free(void *picture) {
    struct picture *p = picture;
    if (!p) return;
    av_frame_free(&p->memory);
    av_frame_free(&p->surface);
    kd_camera_ask(p->c, ASK_RETURN, (int)p->stream, p->place, 0, 0, 0);
    free(p);
}
