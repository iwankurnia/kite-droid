// Pictures out of a decoded frame: into the app's byte buffers (NV12, I420 or RGBA) and into a window's
// buffer, on the chip where the frame is on the chip (M5.3).
#define _GNU_SOURCE
#include "media.h"
#include "internal.h"

#include <linux/dma-buf.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <drm_fourcc.h>
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext.h>
#include <libswscale/swscale.h>

#define EXPORT __attribute__((visibility("default")))

int kd_space(const AVFrame *f) {
    return f->colorspace == AVCOL_SPC_BT2020_NCL ? SWS_CS_BT2020
           : f->colorspace == AVCOL_SPC_BT709 ||
                     (f->colorspace == AVCOL_SPC_UNSPECIFIED && f->height >= 720)
               ? SWS_CS_ITU709
               : SWS_CS_ITU601;
}

// The frame as the processor can read it: a chip surface is brought down to memory first.
static AVFrame *to_software(AVFrame *f) {
    if (f->format != AV_PIX_FMT_VAAPI) return f;
    AVFrame *t = av_frame_alloc();
    if (!t) return NULL;
    if (av_hwframe_transfer_data(t, f, 0) < 0) {
        av_frame_free(&t);
        return NULL;
    }
    av_frame_copy_props(t, f);
    t->crop_top = f->crop_top;
    t->crop_bottom = f->crop_bottom;
    t->crop_left = f->crop_left;
    t->crop_right = f->crop_right;
    av_frame_apply_cropping(t, 0);
    return t;
}

// kind: 0 NV12 (Y then the two colours side by side), 1 RGBA, 2 I420 (Y, U, V one after the other). NV12 and
// I420 have lines and heights rounded up to even ones: their colours come in pairs.
EXPORT int kd_media_copy(void *dec, void *frame, void *out, int w, int h, int kind) {
    struct dec *d = dec;
    AVFrame *f = frame;
    AVFrame *s = to_software(f);
    if (!s) return -5;
    enum AVPixelFormat want =
        kind == 1 ? AV_PIX_FMT_RGBA : kind == 2 ? AV_PIX_FMT_YUV420P : AV_PIX_FMT_NV12;
    d->sws = sws_getCachedContext(d->sws, s->width, s->height, (enum AVPixelFormat)s->format, w, h, want,
                                  SWS_BILINEAR, NULL, NULL, NULL);
    int r = -6;
    if (d->sws) {
        if (kind == 1)
            sws_setColorspaceDetails(d->sws, sws_getCoefficients(kd_space(f)),
                                     f->color_range == AVCOL_RANGE_JPEG,
                                     sws_getCoefficients(SWS_CS_DEFAULT), 1, 0, 1 << 16, 1 << 16);
        int line = (w + 1) & ~1;
        size_t plane = (size_t)line * (size_t)((h + 1) & ~1);
        uint8_t *o[4] = {out, NULL, NULL, NULL};
        int l[4] = {kind == 1 ? w * 4 : line, 0, 0, 0};
        if (kind == 0) {
            o[1] = (uint8_t *)out + plane;
            l[1] = line;
        }
        if (kind == 2) {
            o[1] = (uint8_t *)out + plane;
            o[2] = (uint8_t *)out + plane * 5 / 4;
            l[1] = line / 2;
            l[2] = line / 2;
        }
        sws_scale(d->sws, (const uint8_t *const *)s->data, s->linesize, 0, s->height, o, l);
        r = 0;
    }
    if (s != f) av_frame_free(&s);
    return r;
}

// b = {id low, id high, file, width, height, bytes a line, kind, size low, size high, modifier low,
// modifier high, plain}.
EXPORT int kd_media_show(void *dec, void *frame, const int64_t *b) {
    struct dec *d = dec;
    AVFrame *f = frame;
    if (f->format == AV_PIX_FMT_VAAPI) {
        kd_chip_lock();
        int r = kd_chip_show(f, b);
        kd_chip_unlock();
        if (!r) {
            d->chip_shown++;
            return 0;
        }
        if (!d->chip_told) {
            d->chip_told = 1;
            fprintf(stderr, "decoder: the graphics chip did not draw into the window: %d\n", r);
        }
    }
    AVFrame *s = to_software(f);
    if (!s) return -5;
    int64_t size = b[7] | (int64_t)((uint64_t)b[8] << 32);
    uint8_t *m = mmap(NULL, (size_t)size, PROT_READ | PROT_WRITE, MAP_SHARED, (int)b[2], 0);
    int r = -6;
    if (m != MAP_FAILED) {
        if (!b[11]) {
            struct dma_buf_sync y = {DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE};
            ioctl((int)b[2], DMA_BUF_IOCTL_SYNC, &y);
        }
        enum AVPixelFormat want = b[6] == DRM_FORMAT_XBGR8888 ? AV_PIX_FMT_RGB0 : AV_PIX_FMT_RGBA;
        d->sws = sws_getCachedContext(d->sws, s->width, s->height, (enum AVPixelFormat)s->format, (int)b[3],
                                      (int)b[4], want, SWS_FAST_BILINEAR, NULL, NULL, NULL);
        if (d->sws) {
            sws_setColorspaceDetails(d->sws, sws_getCoefficients(kd_space(f)),
                                     f->color_range == AVCOL_RANGE_JPEG,
                                     sws_getCoefficients(SWS_CS_DEFAULT), 1, 0, 1 << 16, 1 << 16);
            uint8_t *o[4] = {m, NULL, NULL, NULL};
            int l[4] = {(int)b[5], 0, 0, 0};
            sws_scale(d->sws, (const uint8_t *const *)s->data, s->linesize, 0, s->height, o, l);
            r = 0;
        }
        if (!b[11]) {
            struct dma_buf_sync y = {DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE};
            ioctl((int)b[2], DMA_BUF_IOCTL_SYNC, &y);
        }
        munmap(m, (size_t)size);
    }
    if (s != f) av_frame_free(&s);
    d->soft_shown++;
    return r;
}
