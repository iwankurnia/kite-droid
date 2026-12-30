/* KiteOS side of Android's camera and screen sharing: pictures from a PipeWire connection the door handed over, copied into Android's buffers. */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <linux/dma-buf.h>
#include <drm_fourcc.h>
#include <pipewire/pipewire.h>
#include <spa/param/video/format-utils.h>
#include <spa/utils/result.h>
#include <spa/param/video/type-info.h>
#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>
#include <libswscale/swscale.h>
#define E __attribute__((visibility("default")))
struct view { struct pw_thread_loop *l; struct pw_context *x; struct pw_core *c; struct pw_registry *g; struct pw_stream *s; struct spa_hook hc, hg, hs; struct pw_buffer *cur; uint32_t node; int w, h, fmt, dead, n, users; int64_t ns, us, shown; AVFrame *f; AVCodecContext *jpg; struct SwsContext *sws[8]; pthread_mutex_t m; pthread_cond_t new_; };
static int av(uint32_t f) { switch (f) { case SPA_VIDEO_FORMAT_YUY2: return AV_PIX_FMT_YUYV422; case SPA_VIDEO_FORMAT_UYVY: return AV_PIX_FMT_UYVY422; case SPA_VIDEO_FORMAT_NV12: return AV_PIX_FMT_NV12; case SPA_VIDEO_FORMAT_I420: return AV_PIX_FMT_YUV420P; case SPA_VIDEO_FORMAT_BGRx: return AV_PIX_FMT_BGR0; case SPA_VIDEO_FORMAT_BGRA: return AV_PIX_FMT_BGR0; case SPA_VIDEO_FORMAT_RGBx: return AV_PIX_FMT_RGB0; case SPA_VIDEO_FORMAT_RGBA: return AV_PIX_FMT_RGB0; case SPA_VIDEO_FORMAT_xRGB: return AV_PIX_FMT_0RGB; case SPA_VIDEO_FORMAT_xBGR: return AV_PIX_FMT_0BGR; case SPA_VIDEO_FORMAT_RGB: return AV_PIX_FMT_RGB24; case SPA_VIDEO_FORMAT_BGR: return AV_PIX_FMT_BGR24; } return -1; }
static int64_t now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ll + t.tv_nsec; }
static void changed(void *u, uint32_t id, const struct spa_pod *p) {
    struct view *v = u; uint32_t t, k; if (!p || id != SPA_PARAM_Format || spa_format_parse(p, &t, &k) < 0) return; struct spa_video_info_raw r = {0}; struct spa_video_info_mjpg j = {0};
    if (k == SPA_MEDIA_SUBTYPE_raw) { spa_format_video_raw_parse(p, &r); v->w = r.size.width; v->h = r.size.height; v->fmt = av(r.format); } else { spa_format_video_mjpg_parse(p, &j); v->w = j.size.width; v->h = j.size.height; v->fmt = -2; if (!v->jpg) { v->jpg = avcodec_alloc_context3(avcodec_find_decoder(AV_CODEC_ID_MJPEG)); v->jpg->thread_count = 1; avcodec_open2(v->jpg, v->jpg->codec, 0); } }
    uint8_t b[512]; struct spa_pod_builder B = SPA_POD_BUILDER_INIT(b, sizeof b); const struct spa_pod *q = spa_pod_builder_add_object(&B, SPA_TYPE_OBJECT_ParamBuffers, SPA_PARAM_Buffers, SPA_PARAM_BUFFERS_buffers, SPA_POD_CHOICE_RANGE_Int(4, 2, 8), SPA_PARAM_BUFFERS_dataType, SPA_POD_CHOICE_FLAGS_Int(1 << SPA_DATA_MemFd | 1 << SPA_DATA_MemPtr)); pw_stream_update_params(v->s, &q, 1);
}
static void process(void *u) {
    struct view *v = u; struct pw_buffer *b = 0, *n; while ((n = pw_stream_dequeue_buffer(v->s))) { if (b) pw_stream_queue_buffer(v->s, b); b = n; } if (!b) return; struct spa_buffer *s = b->buffer; if (!s->datas[0].data || !s->datas[0].chunk->size || s->datas[0].chunk->flags & SPA_CHUNK_FLAG_CORRUPTED) { pw_stream_queue_buffer(v->s, b); return; }
    pthread_mutex_lock(&v->m); AVFrame *f = v->f; int ok = 0;
    if (v->fmt == -2) { AVPacket *p = av_packet_alloc(); if (av_new_packet(p, s->datas[0].chunk->size) >= 0) { memcpy(p->data, (uint8_t *)s->datas[0].data + s->datas[0].chunk->offset, p->size); av_frame_unref(f); ok = avcodec_send_packet(v->jpg, p) >= 0 && avcodec_receive_frame(v->jpg, f) >= 0; } av_packet_free(&p); }
    else if (v->fmt >= 0) { uint8_t *at = (uint8_t *)s->datas[0].data + s->datas[0].chunk->offset; int st = s->datas[0].chunk->stride; av_image_fill_arrays(f->data, f->linesize, at, v->fmt, v->w, v->h, 1); if (st > 0) { int was = f->linesize[0]; for (int i = 1; i < 4; i++) f->linesize[i] = (int64_t)f->linesize[i] * st / was; f->linesize[0] = st; uint8_t *z = at; if (v->fmt == AV_PIX_FMT_NV12) f->data[1] = z + st * v->h; if (v->fmt == AV_PIX_FMT_YUV420P) { f->data[1] = z + st * v->h; f->data[2] = f->data[1] + f->linesize[1] * ((v->h + 1) / 2); } }
        for (uint32_t i = 1; i < s->n_datas && i < 3; i++) if (s->datas[i].data) { f->data[i] = (uint8_t *)s->datas[i].data + s->datas[i].chunk->offset; if (s->datas[i].chunk->stride > 0) f->linesize[i] = s->datas[i].chunk->stride; } f->width = v->w; f->height = v->h; f->format = v->fmt; ok = 1; }
    struct pw_buffer *old = v->cur; if (v->fmt >= 0) v->cur = b; else pw_stream_queue_buffer(v->s, b); if (old) pw_stream_queue_buffer(v->s, old); if (ok) { v->n++; v->ns = now(); pthread_cond_broadcast(&v->new_); } pthread_mutex_unlock(&v->m);
}
static void state(void *u, enum pw_stream_state a, enum pw_stream_state b, const char *e) { struct view *v = u; if (b == PW_STREAM_STATE_ERROR || (b == PW_STREAM_STATE_UNCONNECTED && a > b)) { fprintf(stderr, "camera or screen: state %d to %d: %s\n", a, b, e ? e : "-"); pthread_mutex_lock(&v->m); v->dead = 1; pthread_cond_broadcast(&v->new_); pthread_mutex_unlock(&v->m); } }
static void taken(void *u, struct pw_buffer *b) { struct view *v = u; pthread_mutex_lock(&v->m); if (v->cur == b) { v->cur = 0; memset(v->f->data, 0, sizeof v->f->data); } pthread_mutex_unlock(&v->m); }
static const struct pw_stream_events events = {PW_VERSION_STREAM_EVENTS, .param_changed = changed, .process = process, .state_changed = state, .remove_buffer = taken};
static void gone(void *u, uint32_t id, int seq, int res, const char *m) { struct view *v = u; if (id == PW_ID_CORE && res == -EPIPE) { pthread_mutex_lock(&v->m); v->dead = 1; pthread_cond_broadcast(&v->new_); pthread_mutex_unlock(&v->m); } else fprintf(stderr, "camera or screen: object %u, %d: %s\n", id, res, m); }
static void done(void *u, uint32_t id, int seq) { struct view *v = u; if (id == PW_ID_CORE) pw_thread_loop_signal(v->l, 0); }
static const struct pw_core_events cores = {PW_VERSION_CORE_EVENTS, .error = gone, .done = done};
static void global(void *u, uint32_t id, uint32_t p, const char *t, uint32_t ver, const struct spa_dict *d) { struct view *v = u; const char *c = d ? spa_dict_lookup(d, PW_KEY_MEDIA_CLASS) : 0; if (v->node == PW_ID_ANY && c && !strcmp(c, "Video/Source")) v->node = id; }
/* the camera was unplugged, or the screen's sharing ended without a word */
static void global_gone(void *u, uint32_t id) { struct view *v = u; if (id != v->node) return; pthread_mutex_lock(&v->m); v->dead = 1; pthread_cond_broadcast(&v->new_); pthread_mutex_unlock(&v->m); }
static const struct pw_registry_events globals = {PW_VERSION_REGISTRY_EVENTS, .global = global, .global_remove = global_gone};
E void kv_close(struct view *v) {
    if (!v) return; if (v->l) { pw_thread_loop_lock(v->l); if (v->s) { spa_hook_remove(&v->hs); pw_stream_destroy(v->s); } if (v->g) pw_proxy_destroy((void *)v->g); if (v->c) { spa_hook_remove(&v->hc); pw_core_disconnect(v->c); } if (v->x) pw_context_destroy(v->x); pw_thread_loop_unlock(v->l); pw_thread_loop_stop(v->l); pw_thread_loop_destroy(v->l); }
    if (v->fmt >= 0) memset(v->f->data, 0, sizeof v->f->data); av_frame_free(&v->f); avcodec_free_context(&v->jpg); for (int i = 0; i < 8; i++) sws_freeContext(v->sws[i]); av_free(v);
}
/* NODE below zero: the first camera there is. FPS 0: whatever comes. */
E struct view *kv_open(int fd, long node, int w, int h, int fps) {
    static int once; if (!once++) pw_init(0, 0); struct view *v = av_mallocz(sizeof *v); v->f = av_frame_alloc(); v->fmt = -1; v->node = node < 0 ? PW_ID_ANY : node; pthread_mutex_init(&v->m, 0); pthread_condattr_t a; pthread_condattr_init(&a); pthread_condattr_setclock(&a, CLOCK_MONOTONIC); pthread_cond_init(&v->new_, &a);
    v->l = pw_thread_loop_new("camera", 0); v->x = pw_context_new(pw_thread_loop_get_loop(v->l), pw_properties_new(PW_KEY_CONFIG_NAME, "client.conf", NULL), 0); pw_thread_loop_start(v->l); pw_thread_loop_lock(v->l); v->c = pw_context_connect_fd(v->x, fd, 0, 0); if (!v->c) { fprintf(stderr, "camera or screen: no connection\n"); pw_thread_loop_unlock(v->l); kv_close(v); return 0; }
    pw_core_add_listener(v->c, &v->hc, &cores, v); v->g = pw_core_get_registry(v->c, PW_VERSION_REGISTRY, 0); pw_registry_add_listener(v->g, &v->hg, &globals, v); if (v->node == PW_ID_ANY) { pw_core_sync(v->c, PW_ID_CORE, 0); pw_thread_loop_timed_wait(v->l, 2); if (v->node == PW_ID_ANY) { fprintf(stderr, "camera: none there\n"); pw_thread_loop_unlock(v->l); kv_close(v); return 0; } }
    v->s = pw_stream_new(v->c, node < 0 ? "Camera" : "Screen", pw_properties_new(PW_KEY_MEDIA_TYPE, "Video", PW_KEY_MEDIA_CATEGORY, "Capture", PW_KEY_MEDIA_ROLE, node < 0 ? "Camera" : "Screen", PW_KEY_APP_NAME, getenv("APPNAME") && *getenv("APPNAME") ? getenv("APPNAME") : "Android app", NULL)); pw_stream_add_listener(v->s, &v->hs, &events, v);
    uint8_t b[4096]; struct spa_pod_builder B = SPA_POD_BUILDER_INIT(b, sizeof b); const struct spa_pod *p[2]; int n = 0; struct spa_rectangle want = SPA_RECTANGLE(w ? w : 1280, h ? h : 720), lo = SPA_RECTANGLE(1, 1), hi = SPA_RECTANGLE(8192, 8192); struct spa_fraction rate = SPA_FRACTION(fps ? fps : 30, 1), z = SPA_FRACTION(0, 1), top = SPA_FRACTION(fps ? fps : 240, 1);
    p[n++] = spa_pod_builder_add_object(&B, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat, SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_video), SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_raw), SPA_FORMAT_VIDEO_format, SPA_POD_CHOICE_ENUM_Id(12, SPA_VIDEO_FORMAT_NV12, SPA_VIDEO_FORMAT_NV12, SPA_VIDEO_FORMAT_YUY2, SPA_VIDEO_FORMAT_I420, SPA_VIDEO_FORMAT_UYVY, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_RGBx, SPA_VIDEO_FORMAT_BGRA, SPA_VIDEO_FORMAT_RGBA, SPA_VIDEO_FORMAT_xRGB, SPA_VIDEO_FORMAT_xBGR, SPA_VIDEO_FORMAT_RGB), SPA_FORMAT_VIDEO_size, SPA_POD_CHOICE_RANGE_Rectangle(&want, &lo, &hi), SPA_FORMAT_VIDEO_framerate, SPA_POD_CHOICE_RANGE_Fraction(&rate, &z, &top));
    if (node >= 0) { /* KiteOS holds a shared screen to a top rate only when the asker names one */
        struct spa_fraction one = SPA_FRACTION(1, 1); n = 0; p[n++] = spa_pod_builder_add_object(&B, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat, SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_video), SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_raw), SPA_FORMAT_VIDEO_format, SPA_POD_CHOICE_ENUM_Id(9, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_BGRx, SPA_VIDEO_FORMAT_RGBx, SPA_VIDEO_FORMAT_BGRA, SPA_VIDEO_FORMAT_RGBA, SPA_VIDEO_FORMAT_xRGB, SPA_VIDEO_FORMAT_xBGR, SPA_VIDEO_FORMAT_RGB, SPA_VIDEO_FORMAT_BGR),
            SPA_FORMAT_VIDEO_size, SPA_POD_CHOICE_RANGE_Rectangle(&want, &lo, &hi), SPA_FORMAT_VIDEO_framerate, SPA_POD_CHOICE_RANGE_Fraction(&z, &z, &top), SPA_FORMAT_VIDEO_maxFramerate, SPA_POD_CHOICE_RANGE_Fraction(&rate, &one, &top));
    }
    if (node < 0) p[n++] = spa_pod_builder_add_object(&B, SPA_TYPE_OBJECT_Format, SPA_PARAM_EnumFormat, SPA_FORMAT_mediaType, SPA_POD_Id(SPA_MEDIA_TYPE_video), SPA_FORMAT_mediaSubtype, SPA_POD_Id(SPA_MEDIA_SUBTYPE_mjpg), SPA_FORMAT_VIDEO_size, SPA_POD_CHOICE_RANGE_Rectangle(&want, &lo, &hi), SPA_FORMAT_VIDEO_framerate, SPA_POD_CHOICE_RANGE_Fraction(&rate, &z, &top));
    int r = pw_stream_connect(v->s, PW_DIRECTION_INPUT, v->node, PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS | PW_STREAM_FLAG_NO_CONVERT, p, n); pw_thread_loop_unlock(v->l); if (r < 0) { fprintf(stderr, "camera or screen: connect: %s\n", spa_strerror(r)); kv_close(v); return 0; } return v;
}
/* waits for a picture newer than SEEN; its number, 0 when none came in time, below zero when the camera or share has ended */
E int kv_next(struct view *v, int seen, int ms) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); t.tv_nsec += ms % 1000 * 1000000ll; t.tv_sec += ms / 1000 + t.tv_nsec / 1000000000; t.tv_nsec %= 1000000000; pthread_mutex_lock(&v->m); while (v->n <= seen && !v->dead && !pthread_cond_timedwait(&v->new_, &v->m, &t)); int n = v->dead ? -1 : v->n > seen ? v->n : 0; pthread_mutex_unlock(&v->m); return n; }
E int64_t kv_about(struct view *v, int what) { return what == 0 ? v->w : what == 1 ? v->h : what == 2 ? v->ns : what == 3 ? v->n : what == 4 ? v->fmt : what == 5 ? (v->shown ? v->us / v->shown : 0) : v->shown; }
/* The newest picture into OUT (planes O, line lengths L) of W x H: cut to its shape, or (FIT) whole with black around it. */
static int put(struct view *v, uint8_t **o, int *l, int w, int h, int to, int fit) {
    AVFrame *f = v->f; if (!f->data[0] || !f->width) return -5; int sw = f->width, sh = f->height, x = 0, y = 0, dw = w, dh = h, dx = 0, dy = 0; int64_t t0 = now();
    if (fit) { if ((int64_t)sw * h > (int64_t)w * sh) dh = (int64_t)w * sh / sw & ~1; else dw = (int64_t)h * sw / sh & ~1; dx = (w - dw) / 2 & ~1; dy = (h - dh) / 2 & ~1; } else if ((int64_t)sw * h > (int64_t)w * sh) { int c = (int64_t)sh * w / h & ~1; x = (sw - c) / 2 & ~1; sw = c; } else { int c = (int64_t)sw * h / w & ~1; y = (sh - c) / 2 & ~1; sh = c; }
    const uint8_t *s[4] = {f->data[0], f->data[1], f->data[2], 0}; int fm = f->format; if (x || y) { int pl = fm == AV_PIX_FMT_NV12 || fm == AV_PIX_FMT_YUV420P || fm == AV_PIX_FMT_YUVJ420P || fm == AV_PIX_FMT_YUVJ422P || fm == AV_PIX_FMT_YUV422P; int bpp = pl ? 1 : fm == AV_PIX_FMT_YUYV422 || fm == AV_PIX_FMT_UYVY422 ? 2 : fm == AV_PIX_FMT_RGB24 || fm == AV_PIX_FMT_BGR24 ? 3 : 4; s[0] += y * f->linesize[0] + x * bpp; if (fm == AV_PIX_FMT_NV12) s[1] += y / 2 * f->linesize[1] + x; else if (pl) { int vy = fm == AV_PIX_FMT_YUVJ422P || fm == AV_PIX_FMT_YUV422P ? y : y / 2; s[1] += vy * f->linesize[1] + x / 2; s[2] += vy * f->linesize[2] + x / 2; } }
    if (fit && (dx || dy)) { if (to == AV_PIX_FMT_NV12) { for (int i = 0; i < h; i++) memset(o[0] + i * l[0], 16, w); for (int i = 0; i < h / 2; i++) memset(o[1] + i * l[1], 128, w); } else for (int i = 0; i < h; i++) for (int k = 0; k < w; k++) ((uint32_t *)(o[0] + i * l[0]))[k] = 0xff000000; }
    uint8_t *q[4] = {o[0] + dy * l[0] + dx * (to == AV_PIX_FMT_NV12 ? 1 : 4), o[1] ? o[1] + dy / 2 * l[1] + dx : 0, o[2]}; unsigned k = (w * 31 + h * 7 + to) % 8; int same = sw == dw && sh == dh;
    v->sws[k] = sws_getCachedContext(v->sws[k], sw, sh, fm, dw, dh, to, same ? SWS_POINT : fit ? SWS_BILINEAR | SWS_ACCURATE_RND | SWS_FULL_CHR_H_INT | SWS_FULL_CHR_H_INP : SWS_FAST_BILINEAR, 0, 0, 0); if (!v->sws[k]) return -6; sws_scale(v->sws[k], s, f->linesize, 0, sh, q, l); v->us += (now() - t0) / 1000; v->shown++; return 0;
}
E int kv_show(struct view *v, const int64_t *b, int fit) {
    uint8_t *m = mmap(0, b[6], PROT_READ | PROT_WRITE, MAP_SHARED, b[1], 0); if (m == MAP_FAILED) return -6; struct dma_buf_sync y = {DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE}; ioctl(b[1], DMA_BUF_IOCTL_SYNC, &y); int nv = b[5] == DRM_FORMAT_NV12; uint8_t *o[4] = {m, nv ? m + b[4] * b[3] : 0}; int l[4] = {b[4], nv ? b[4] : 0};
    pthread_mutex_lock(&v->m); int r = put(v, o, l, b[2], b[3], nv ? AV_PIX_FMT_NV12 : b[5] == DRM_FORMAT_XBGR8888 ? AV_PIX_FMT_RGB0 : AV_PIX_FMT_RGBA, fit); pthread_mutex_unlock(&v->m); y.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE; ioctl(b[1], DMA_BUF_IOCTL_SYNC, &y); munmap(m, b[6]); return r;
}
/* plain memory: kind 0 NV12, 1 RGBA, 2 NV21, 3 YV12 (lines of 16) */
E int kv_copy(struct view *v, uint8_t *out, int w, int h, int kind) {
    static const int to[] = {AV_PIX_FMT_NV12, AV_PIX_FMT_RGBA, AV_PIX_FMT_NV21, AV_PIX_FMT_YUV420P}; int st = kind == 3 ? (w + 15) & ~15 : kind == 1 ? w * 4 : w, c = kind == 3 ? (st / 2 + 15) & ~15 : kind == 1 ? 0 : w; uint8_t *o[4] = {out, kind == 1 ? 0 : kind == 3 ? out + st * h + c * h / 2 : out + st * h, kind == 3 ? out + st * h : 0}; int l[4] = {st, c, kind == 3 ? c : 0};
    pthread_mutex_lock(&v->m); int r = put(v, o, l, w, h, to[kind], 0); pthread_mutex_unlock(&v->m); return r;
}
