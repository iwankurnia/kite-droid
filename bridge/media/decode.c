// The decoders: FFmpeg's own on the processor, dav1d for AV1, VA-API on the chip where it can (M5.3).
#define _GNU_SOURCE
#include "media.h"
#include "internal.h"

#include <stdio.h>
#include <string.h>
#include <strings.h>

#include <libavcodec/avcodec.h>
#include <libavutil/channel_layout.h>
#include <libavutil/hwcontext.h>
#include <libavutil/pixdesc.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>

#define EXPORT __attribute__((visibility("default")))

static enum AVCodecID idof(const char *m) {
    static const struct { const char *m; int id; } t[] = {
        {"video/avc", AV_CODEC_ID_H264},
        {"video/hevc", AV_CODEC_ID_HEVC},
        {"video/x-vnd.on2.vp8", AV_CODEC_ID_VP8},
        {"video/x-vnd.on2.vp9", AV_CODEC_ID_VP9},
        {"video/av01", AV_CODEC_ID_AV1},
        {"video/mp4v-es", AV_CODEC_ID_MPEG4},
        {"video/3gpp", AV_CODEC_ID_H263},
        {"video/mpeg2", AV_CODEC_ID_MPEG2VIDEO},
        {"video/mjpeg", AV_CODEC_ID_MJPEG},
        {"audio/mp4a-latm", AV_CODEC_ID_AAC},
        {"audio/mpeg", AV_CODEC_ID_MP3},
        {"audio/vorbis", AV_CODEC_ID_VORBIS},
        {"audio/opus", AV_CODEC_ID_OPUS},
        {"audio/flac", AV_CODEC_ID_FLAC},
        {"audio/alac", AV_CODEC_ID_ALAC},
        {"audio/ac3", AV_CODEC_ID_AC3},
        {"audio/eac3", AV_CODEC_ID_EAC3},
        {"audio/3gpp", AV_CODEC_ID_AMR_NB},
        {"audio/amr-wb", AV_CODEC_ID_AMR_WB},
        {"audio/raw", AV_CODEC_ID_PCM_S16LE},
        {"audio/g711-alaw", AV_CODEC_ID_PCM_ALAW},
        {"audio/g711-mlaw", AV_CODEC_ID_PCM_MULAW},
    };
    for (size_t i = 0; i < sizeof t / sizeof *t; i++)
        if (!strcasecmp(t[i].m, m)) return (enum AVCodecID)t[i].id;
    return AV_CODEC_ID_NONE;
}

// The mimes this build can decode, separated by spaces.
EXPORT int kd_media_codecs(char *out, int size) {
    static const char *all[] = {
        "video/avc", "video/hevc", "video/x-vnd.on2.vp8", "video/x-vnd.on2.vp9", "video/av01",
        "video/mp4v-es", "video/3gpp", "video/mpeg2", "video/mjpeg", "audio/mp4a-latm", "audio/mpeg",
        "audio/vorbis", "audio/opus", "audio/flac", "audio/alac", "audio/ac3", "audio/eac3", "audio/3gpp",
        "audio/amr-wb", "audio/raw", "audio/g711-alaw", "audio/g711-mlaw",
    };
    int n = 0;
    for (size_t i = 0; i < sizeof all / sizeof *all; i++) {
        enum AVCodecID id = idof(all[i]);
        const AVCodec *k = id == AV_CODEC_ID_AV1 ? avcodec_find_decoder_by_name("libdav1d")
                                                 : avcodec_find_decoder(id);
        if (!k) continue;
        int len = (int)strlen(all[i]);
        if (n + len + 2 > size) break;
        if (n) out[n++] = ' ';
        memcpy(out + n, all[i], (size_t)len);
        n += len;
    }
    if (n < size) out[n] = 0;
    return n;
}

static enum AVPixelFormat choose(AVCodecContext *c, const enum AVPixelFormat *f) {
    struct dec *d = c->opaque;
    for (int i = 0; f[i] != AV_PIX_FMT_NONE; i++)
        if (f[i] == AV_PIX_FMT_VAAPI && c->hw_device_ctx) {
            d->hw = 1;
            return f[i];
        }
    d->hw = 0;
    for (int i = 0; f[i] != AV_PIX_FMT_NONE; i++)
        if (!(av_pix_fmt_desc_get(f[i])->flags & AV_PIX_FMT_FLAG_HWACCEL)) return f[i];
    return AV_PIX_FMT_NONE;
}

EXPORT void *kd_media_open(const char *mime, const int64_t *o, char *why, int size) {
    enum AVCodecID id = idof(mime);
    if (id == AV_CODEC_ID_NONE) {
        snprintf(why, (size_t)size, "no decoder for %s", mime);
        return NULL;
    }
    int hw = o[4] && kd_media_chip(mime);
    const AVCodec *k = id == AV_CODEC_ID_AV1 ? avcodec_find_decoder_by_name(hw ? "av1" : "libdav1d")
                                             : avcodec_find_decoder(id);
    if (!k) {
        snprintf(why, (size_t)size, "no decoder for %s in this build", mime);
        return NULL;
    }
    struct dec *d = av_mallocz(sizeof *d);
    if (!d) {
        snprintf(why, (size_t)size, "no memory");
        return NULL;
    }
    d->c = avcodec_alloc_context3(k);
    d->p = av_packet_alloc();
    if (!d->c || !d->p) {
        snprintf(why, (size_t)size, "no memory");
        kd_media_close(d);
        return NULL;
    }
    d->c->opaque = d;
    d->wantfmt = o[5] == 4 ? 4 : 2;
    d->c->pkt_timebase = (AVRational){1, 1000000};
    d->soft = !hw;
    d->video = k->type == AVMEDIA_TYPE_VIDEO;
    if (o[1] > 0) {
        d->c->extradata = av_mallocz((size_t)o[1] + AV_INPUT_BUFFER_PADDING_SIZE);
        if (!d->c->extradata) {
            snprintf(why, (size_t)size, "no memory");
            kd_media_close(d);
            return NULL;
        }
        memcpy(d->c->extradata, (const void *)(intptr_t)o[0], (size_t)o[1]);
        d->c->extradata_size = (int)o[1];
    }
    if (d->video) {
        d->c->width = (int)o[2];
        d->c->height = (int)o[3];
        d->c->get_format = choose;
        if (hw) {
            d->c->hw_device_ctx = av_buffer_ref(kd_chip_device());
            d->c->extra_hw_frames = 6;
            d->c->thread_count = 1;
        } else {
            d->c->thread_count = 4;
            d->c->thread_type = FF_THREAD_SLICE | FF_THREAD_FRAME;
        }
    } else {
        d->c->sample_rate = (int)o[2];
        av_channel_layout_default(&d->c->ch_layout, o[3] > 0 ? (int)o[3] : 2);
        d->c->thread_count = 1;
    }
    int r = avcodec_open2(d->c, k, NULL);
    if (r < 0) {
        snprintf(why, (size_t)size, "cannot open %s: %s", mime, av_err2str(r));
        kd_media_close(d);
        return NULL;
    }
    return d;
}

EXPORT void kd_media_close(void *dec) {
    struct dec *d = dec;
    if (!d) return;
    avcodec_free_context(&d->c);
    av_packet_free(&d->p);
    swr_free(&d->swr);
    sws_freeContext(d->sws);
    av_free(d);
}

EXPORT int kd_media_start(void *dec) {
    (void)dec;
    return 0;
}

EXPORT int kd_media_flush(void *dec) {
    struct dec *d = dec;
    avcodec_flush_buffers(d->c);
    return 0;
}

EXPORT int kd_media_send(void *dec, const void *data, int n, int64_t pts, int end) {
    struct dec *d = dec;
    if (end && n <= 0) {
        int r = avcodec_send_packet(d->c, NULL);
        return r == AVERROR(EAGAIN) ? -11 : r < 0 && r != AVERROR_EOF ? -5 : 0;
    }
    int r = av_new_packet(d->p, n);
    if (r < 0) return -12;
    memcpy(d->p->data, data, (size_t)n);
    d->p->pts = pts;
    d->p->dts = AV_NOPTS_VALUE;
    r = avcodec_send_packet(d->c, d->p);
    av_packet_unref(d->p);
    return r == AVERROR(EAGAIN) ? -11 : r < 0 ? -5 : 0;
}

EXPORT void *kd_media_get(void *dec, int64_t *i) {
    struct dec *d = dec;
    AVFrame *f = av_frame_alloc();
    if (!f) {
        i[0] = 3;
        return NULL;
    }
    int r = avcodec_receive_frame(d->c, f);
    if (r < 0) {
        av_frame_free(&f);
        i[0] = r == AVERROR(EAGAIN) ? 1 : r == AVERROR_EOF ? 2 : 3;
        return NULL;
    }
    i[0] = 0;
    i[1] = f->pts == AV_NOPTS_VALUE ? f->best_effort_timestamp : f->pts;
    if (d->video && f->format != AV_PIX_FMT_VAAPI) av_frame_apply_cropping(f, 0);
    i[2] = d->video ? f->width : f->sample_rate;
    i[3] = d->video ? f->height : f->ch_layout.nb_channels;
    i[4] = f->nb_samples;
    i[5] = f->color_range == AVCOL_RANGE_JPEG;
    i[6] = f->colorspace;
    i[7] = f->color_trc;
    i[8] = f->format == AV_PIX_FMT_VAAPI;
    i[9] = (f->flags & AV_FRAME_FLAG_KEY) != 0;
    return f;
}

EXPORT void kd_media_free_frame(void *dec, void *frame) {
    (void)dec;
    AVFrame *f = frame;
    av_frame_free(&f);
}

EXPORT int kd_media_sound(void *dec, void *frame, void *out, int room) {
    struct dec *d = dec;
    AVFrame *f = frame;
    int ch = f->ch_layout.nb_channels;
    enum AVSampleFormat of = d->wantfmt == 4 ? AV_SAMPLE_FMT_FLT : AV_SAMPLE_FMT_S16;
    int b = av_get_bytes_per_sample(of) * ch;
    if (f->nb_samples * b > room) return -1;
    if (f->format == of) {
        memcpy(out, f->data[0], (size_t)f->nb_samples * (size_t)b);
        return f->nb_samples * b;
    }
    if (!d->swr || d->last_rate != f->sample_rate || d->last_ch != ch || d->last_fmt != f->format) {
        swr_free(&d->swr);
        if (swr_alloc_set_opts2(&d->swr, &f->ch_layout, of, f->sample_rate, &f->ch_layout,
                                (enum AVSampleFormat)f->format, f->sample_rate, 0, NULL) < 0 ||
            swr_init(d->swr) < 0)
            return 0;
        d->last_rate = f->sample_rate;
        d->last_ch = ch;
        d->last_fmt = f->format;
    }
    uint8_t *o[1] = {out};
    int n = swr_convert(d->swr, o, f->nb_samples, (const uint8_t **)f->extended_data, f->nb_samples);
    return n < 0 ? 0 : n * b;
}

EXPORT int64_t kd_media_shown(void *dec, int chip) {
    struct dec *d = dec;
    return chip ? d->chip_shown : d->soft_shown;
}
