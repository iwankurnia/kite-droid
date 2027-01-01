// The encoders and the muxer (M5.6): Opus through libopus, AAC through FFmpeg's own encoder, H.264 and HEVC
// on the graphics chip through VA-API, and films and songs written by FFmpeg's muxers. Android's side:
// runtime/native/encode.c, Encoder.java, Muxer.java, Recorder.java.
#define _GNU_SOURCE
#include "media.h"
#include "internal.h"

#include <errno.h>
#include <stdbool.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libavutil/display.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_vaapi.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>
#include <libswresample/swresample.h>
#include <va/va.h>
#include <va/va_drmcommon.h>

#define EXPORT __attribute__((visibility("default")))

// One packet waiting for the app.
struct packet {
    uint8_t *data;
    int size;
    int64_t pts;
    int64_t duration;
    int key;
    struct packet *next;
};

// One encoder: FFmpeg's context, the sound's buffer and converter, the chip's surface, and the packets.
struct encoder {
    char mime[32];
    int audio;
    int width, height;
    int rate, channels;
    int out_rate;
    int64_t bitrate;
    int fps;
    int use_chip;
    int gop;
    int profile;
    AVCodecContext *c;
    AVFrame *frame;
    AVPacket *pkt;
    struct SwrContext *swr;
    // Sound: interleaved 16 bit samples at out_rate, waiting for a whole frame.
    int16_t *pcm;
    int pcm_frames;
    int pcm_cap;
    int frame_size;
    int64_t next_pts;
    int64_t next_us;
    // Picture: the chip's NV12 surface and the window buffers it has been told about.
    VASurfaceID nv12;
    int aw, ah;
    struct { int64_t id; VASurfaceID s; } seen[16];
    int seen_count, seen_turn;
    // The codec data (avcC's insides, AudioSpecificConfig, OpusHead) and the packets.
    uint8_t *extra;
    int extra_size;
    struct packet *head, *tail;
    int started, ended, flushed, broken;
    int64_t frames;
};

static void fail(struct encoder *e, const char *why) {
    if (!e->broken) {
        e->broken = 1;
        fprintf(stderr, "encoder %s: %s\n", e->mime, why);
    }
}

static void queue_packet(struct encoder *e, AVPacket *p) {
    struct packet *q = calloc(1, sizeof *q);
    if (!q) {
        fail(e, "no memory for a packet");
        return;
    }
    q->data = malloc(p->size > 0 ? p->size : 1);
    if (!q->data) {
        free(q);
        fail(e, "no memory for a packet");
        return;
    }
    if (p->size > 0) memcpy(q->data, p->data, p->size);
    q->size = p->size;
    if (e->audio) {
        // The encoder's time base is samples; the app's is microseconds.
        q->pts = av_rescale_q(p->pts, (AVRational){1, e->out_rate}, (AVRational){1, 1000000});
        int64_t d = p->duration > 0 ? p->duration : e->frame_size;
        q->duration = av_rescale_q(d, (AVRational){1, e->out_rate}, (AVRational){1, 1000000});
    } else {
        q->pts = p->pts;
        q->duration = p->duration > 0 ? p->duration : 1000000 / (e->fps > 0 ? e->fps : 30);
    }
    q->key = (p->flags & AV_PKT_FLAG_KEY) != 0;
    if (e->tail) e->tail->next = q;
    else e->head = q;
    e->tail = q;
}

// Takes every packet the encoder has ready into the queue.
static void drain(struct encoder *e) {
    if (!e->c || e->broken) return;
    while (true) {
        int r = avcodec_receive_packet(e->c, e->pkt);
        if (r == 0) {
            queue_packet(e, e->pkt);
            av_packet_unref(e->pkt);
            continue;
        }
        if (r == AVERROR_EOF) e->flushed = 1;
        else if (r != AVERROR(EAGAIN)) fail(e, "the encoder stopped");
        break;
    }
}

// Gives the encoder one frame, waiting for room if it is full.
static int send_frame(struct encoder *e, AVFrame *f) {
    for (int tries = 0; tries < 100; tries++) {
        int r = avcodec_send_frame(e->c, f);
        if (r == 0) {
            drain(e);
            return 0;
        }
        if (r == AVERROR(EAGAIN)) {
            drain(e);
            continue;
        }
        fail(e, "the encoder refused a frame");
        return -5;
    }
    return -11;
}

// ---- the encoders ----

EXPORT int kd_media_encode_chip(const char *mime) {
    if (!mime || !strncasecmp(mime, "audio/", 6)) return 0;
    return kd_chip_can_encode(mime);
}

EXPORT int kd_media_encoders(char *out, int size) {
    char list[128] = "audio/opus audio/mp4a-latm";
    if (kd_chip_can_encode("video/avc")) strcat(list, " video/avc");
    if (kd_chip_can_encode("video/hevc")) strcat(list, " video/hevc");
    int n = (int)strlen(list);
    if (out && size > 0) {
        int copy = n < size - 1 ? n : size - 1;
        memcpy(out, list, copy);
        out[copy] = 0;
    }
    return n;
}

static int open_audio(struct encoder *e, const char *mime, const int64_t *opts, char *why, int size) {
    const AVCodec *codec;
    int opus = !strcmp(mime, "audio/opus");
    e->audio = 1;
    e->rate = opts[0] > 0 ? (int)opts[0] : 48000;
    e->channels = opts[1] > 0 ? (int)opts[1] : 1;
    e->bitrate = opts[2] > 0 ? opts[2] : (opus ? 64000 : 96000);
    if (e->channels < 1 || e->channels > 8) {
        snprintf(why, size, "no encoder for %d channels", e->channels);
        return 0;
    }
    codec = avcodec_find_encoder_by_name(opus ? "libopus" : "aac");
    if (!codec) {
        snprintf(why, size, "no %s encoder is built in", mime);
        return 0;
    }
    e->out_rate = opus ? 48000 : e->rate;
    e->c = avcodec_alloc_context3(codec);
    if (!e->c) {
        snprintf(why, size, "no memory");
        return 0;
    }
    e->c->sample_rate = e->out_rate;
    av_channel_layout_default(&e->c->ch_layout, e->channels);
    e->c->sample_fmt = opus ? AV_SAMPLE_FMT_S16 : AV_SAMPLE_FMT_FLTP;
    e->c->bit_rate = e->bitrate;
    e->c->time_base = (AVRational){1, e->out_rate};
    e->c->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    int r = avcodec_open2(e->c, codec, NULL);
    if (r < 0) {
        snprintf(why, size, "the %s encoder would not start (%d)", mime, r);
        return 0;
    }
    e->frame_size = e->c->frame_size > 0 ? e->c->frame_size : 1024;
    AVChannelLayout layout;
    av_channel_layout_default(&layout, e->channels);
    r = swr_alloc_set_opts2(&e->swr, &layout, AV_SAMPLE_FMT_S16, e->out_rate, &layout,
                            AV_SAMPLE_FMT_S16, e->rate, 0, NULL);
    if (r >= 0) r = swr_init(e->swr);
    av_channel_layout_uninit(&layout);
    if (r < 0) {
        snprintf(why, size, "the sound converter would not start (%d)", r);
        return 0;
    }
    if (e->c->extradata && e->c->extradata_size > 0) {
        e->extra = malloc((size_t)e->c->extradata_size);
        if (e->extra) {
            memcpy(e->extra, e->c->extradata, (size_t)e->c->extradata_size);
            e->extra_size = e->c->extradata_size;
        }
    }
    e->pkt = av_packet_alloc();
    return e->pkt != NULL;
}

static int open_video(struct encoder *e, const char *mime, const int64_t *opts, char *why, int size) {
    int hevc = !strcmp(mime, "video/hevc");
    e->width = (int)opts[0];
    e->height = (int)opts[1];
    e->fps = opts[3] > 0 ? (int)opts[3] : 30;
    e->use_chip = opts[4] != 0;
    e->gop = opts[5] > 0 ? (int)opts[5] : e->fps;
    e->profile = (int)opts[6];
    if (e->width <= 0 || e->height <= 0 || e->width > 16384 || e->height > 16384 || e->width & 1 ||
        e->height & 1) {
        snprintf(why, size, "no pictures of %d x %d", e->width, e->height);
        return 0;
    }
    if (!e->use_chip) {
        snprintf(why, size, "no %s encoder on the processor (no GPL encoder)", mime);
        return 0;
    }
    if (!kd_chip_can_encode(mime)) {
        snprintf(why, size, "the graphics chip has no %s encoder", mime);
        return 0;
    }
    const AVCodec *codec = avcodec_find_encoder_by_name(hevc ? "hevc_vaapi" : "h264_vaapi");
    if (!codec) {
        snprintf(why, size, "no %s encoder is built in", mime);
        return 0;
    }
    e->bitrate = opts[2] > 0 ? opts[2] : (int64_t)e->width * e->height * e->fps / 8;
    if (e->bitrate < 200000) e->bitrate = 200000;
    e->c = avcodec_alloc_context3(codec);
    if (!e->c) {
        snprintf(why, size, "no memory");
        return 0;
    }
    e->c->width = e->width;
    e->c->height = e->height;
    e->c->pix_fmt = AV_PIX_FMT_VAAPI;
    e->c->time_base = (AVRational){1, 1000000};
    e->c->framerate = (AVRational){e->fps, 1};
    e->c->bit_rate = e->bitrate;
    e->c->gop_size = e->gop;
    e->c->max_b_frames = 0;
    e->c->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    if (hevc) {
        e->c->profile = e->profile == 2 ? AV_PROFILE_HEVC_MAIN_10 : AV_PROFILE_HEVC_MAIN;
    } else {
        e->c->profile = e->profile == 1 ? AV_PROFILE_H264_CONSTRAINED_BASELINE : AV_PROFILE_H264_HIGH;
    }
    AVBufferRef *device = kd_chip_device();
    if (!device) {
        snprintf(why, size, "the graphics chip is not there");
        return 0;
    }
    e->c->hw_device_ctx = av_buffer_ref(device);
    AVBufferRef *frames = av_hwframe_ctx_alloc(device);
    if (!frames) {
        snprintf(why, size, "no memory for the chip's surfaces");
        return 0;
    }
    AVHWFramesContext *fc = (AVHWFramesContext *)frames->data;
    fc->format = AV_PIX_FMT_VAAPI;
    fc->sw_format = AV_PIX_FMT_NV12;
    fc->width = e->width;
    fc->height = e->height;
    fc->initial_pool_size = 0;
    int r = av_hwframe_ctx_init(frames);
    if (r < 0) {
        av_buffer_unref(&frames);
        snprintf(why, size, "the chip's surfaces would not start (%d)", r);
        return 0;
    }
    e->c->hw_frames_ctx = frames;
    av_opt_set_int(e->c->priv_data, "async_depth", 1, 0);
    // Which rate control the chip has for this profile. With only constant QP (this chip's H.264), the
    // bitrate is not used: the quality is set by the QP instead.
    VADisplay display = kd_chip_display();
    VAProfile vp = hevc ? VAProfileHEVCMain : VAProfileH264High;
    static const VAEntrypoint eps[] = {VAEntrypointEncSlice, VAEntrypointEncPicture, VAEntrypointEncSliceLP};
    uint32_t rc = 0;
    kd_chip_lock();
    for (int i = 0; i < 3; i++) {
        VAConfigAttrib a = {.type = VAConfigAttribRateControl};
        if (vaGetConfigAttributes(display, vp, eps[i], &a, 1) == VA_STATUS_SUCCESS &&
            a.value != VA_ATTRIB_NOT_SUPPORTED)
            rc |= a.value;
    }
    kd_chip_unlock();
    if (!(rc & (VA_RC_CBR | VA_RC_VBR))) {
        av_opt_set_int(e->c->priv_data, "rc_mode", 1, 0);  // CQP
        av_opt_set_int(e->c->priv_data, "qp", 23, 0);
        e->c->bit_rate = 0;
    }
    r = avcodec_open2(e->c, codec, NULL);
    if (r < 0) {
        snprintf(why, size, "the %s encoder would not start (%d)", mime, r);
        return 0;
    }
    if (e->c->extradata && e->c->extradata_size > 0) {
        e->extra = malloc((size_t)e->c->extradata_size);
        if (e->extra) {
            memcpy(e->extra, e->c->extradata, (size_t)e->c->extradata_size);
            e->extra_size = e->c->extradata_size;
        }
    }
    e->aw = (e->width + 15) & ~15;
    e->ah = (e->height + 15) & ~15;
    kd_chip_lock();
    VAStatus s = vaCreateSurfaces(display, VA_RT_FORMAT_YUV420, (unsigned)e->aw, (unsigned)e->ah, &e->nv12,
                                  1, NULL, 0);
    kd_chip_unlock();
    if (s != VA_STATUS_SUCCESS) {
        snprintf(why, size, "the chip would not make a surface (%d)", s);
        return 0;
    }
    e->pkt = av_packet_alloc();
    return e->pkt != NULL;
}

EXPORT void *kd_media_enc_open(const char *mime, const int64_t *opts, char *why, int size) {
    if (why && size > 0) why[0] = 0;
    if (!mime) {
        if (why) snprintf(why, size, "no mime type");
        return NULL;
    }
    struct encoder *e = calloc(1, sizeof *e);
    if (!e) {
        if (why) snprintf(why, size, "no memory");
        return NULL;
    }
    snprintf(e->mime, sizeof e->mime, "%s", mime);
    int ok;
    if (!strcmp(mime, "audio/opus") || !strcmp(mime, "audio/mp4a-latm")) {
        ok = open_audio(e, mime, opts, why, size);
    } else if (!strcmp(mime, "video/avc") || !strcmp(mime, "video/hevc")) {
        ok = open_video(e, mime, opts, why, size);
    } else {
        if (why) snprintf(why, size, "no encoder for %s", mime);
        ok = 0;
    }
    if (!ok) {
        kd_media_enc_close(e);
        return NULL;
    }
    return e;
}

EXPORT void kd_media_enc_close(void *handle) {
    struct encoder *e = handle;
    if (!e) return;
    if (e->nv12 != VA_INVALID_ID && e->nv12 != 0) {
        VADisplay display = kd_chip_display();
        if (display) {
            kd_chip_lock();
            vaDestroySurfaces(display, &e->nv12, 1);
            kd_chip_unlock();
        }
    }
    for (int i = 0; i < e->seen_count; i++) {
        VADisplay display = kd_chip_display();
        if (display && e->seen[i].s != VA_INVALID_ID) {
            kd_chip_lock();
            vaDestroySurfaces(display, &e->seen[i].s, 1);
            kd_chip_unlock();
        }
    }
    while (e->head) {
        struct packet *q = e->head;
        e->head = q->next;
        free(q->data);
        free(q);
    }
    if (e->pkt) av_packet_free(&e->pkt);
    if (e->frame) av_frame_free(&e->frame);
    if (e->c) avcodec_free_context(&e->c);
    if (e->swr) swr_free(&e->swr);
    free(e->pcm);
    free(e->extra);
    free(e);
}

EXPORT int kd_media_enc_start(void *handle) {
    struct encoder *e = handle;
    if (!e || e->broken) return -5;
    e->started = 1;
    return 0;
}

// ---- sound ----

static int append_pcm(struct encoder *e, const int16_t *samples, int frames) {
    if (frames <= 0) return 0;
    if (e->pcm_frames + frames > e->pcm_cap) {
        int cap = e->pcm_cap ? e->pcm_cap : 4096;
        while (cap < e->pcm_frames + frames) cap *= 2;
        int16_t *grown = realloc(e->pcm, (size_t)cap * e->channels * sizeof(int16_t));
        if (!grown) return -12;
        e->pcm = grown;
        e->pcm_cap = cap;
    }
    memcpy(e->pcm + (size_t)e->pcm_frames * e->channels, samples, (size_t)frames * e->channels * 2);
    e->pcm_frames += frames;
    return 0;
}

// Sends one frame of the sound: nb samples a channel from the PCM buffer's start.
static int send_audio(struct encoder *e, int nb) {
    AVFrame *f = av_frame_alloc();
    if (!f) return -12;
    f->format = e->c->sample_fmt;
    f->sample_rate = e->out_rate;
    av_channel_layout_copy(&f->ch_layout, &e->c->ch_layout);
    f->nb_samples = nb;
    f->pts = e->next_pts;
    int r = av_frame_get_buffer(f, 0);
    if (r < 0) {
        av_frame_free(&f);
        return -12;
    }
    const int16_t *src = e->pcm;
    if (e->c->sample_fmt == AV_SAMPLE_FMT_S16) {
        memcpy(f->data[0], src, (size_t)nb * e->channels * 2);
    } else {
        // 16 bit interleaved to float per channel.
        for (int ch = 0; ch < e->channels; ch++) {
            float *dst = (float *)f->data[ch];
            for (int i = 0; i < nb; i++) dst[i] = (float)src[(size_t)i * e->channels + ch] / 32768.0f;
        }
    }
    e->next_pts += nb;
    r = send_frame(e, f);
    av_frame_free(&f);
    return r;
}

static int send_sound(struct encoder *e, const void *data, int size, int end) {
    int in_frames = size / (e->channels * 2);
    if (in_frames > 0) {
        int room = swr_get_out_samples(e->swr, in_frames) + 64;
        int16_t *out = malloc((size_t)room * e->channels * 2);
        if (!out) return -12;
        const uint8_t *in[1] = {(const uint8_t *)data};
        uint8_t *into[1] = {(uint8_t *)out};
        int got = swr_convert(e->swr, into, room, in, in_frames);
        if (got < 0) {
            free(out);
            fail(e, "the sound converter stopped");
            return -5;
        }
        int r = append_pcm(e, out, got);
        free(out);
        if (r < 0) return r;
    }
    while (e->pcm_frames >= e->frame_size) {
        int r = send_audio(e, e->frame_size);
        if (r < 0) return r;
        e->pcm_frames -= e->frame_size;
        memmove(e->pcm, e->pcm + (size_t)e->frame_size * e->channels,
                (size_t)e->pcm_frames * e->channels * 2);
    }
    if (end && !e->ended) {
        e->ended = 1;
        if (e->pcm_frames > 0) {
            int r = send_audio(e, e->pcm_frames);
            if (r < 0) return r;
            e->pcm_frames = 0;
        }
        // Flush the encoder's own delay.
        for (int tries = 0; tries < 100; tries++) {
            int r = avcodec_send_frame(e->c, NULL);
            if (r == 0 || r == AVERROR_EOF) break;
            if (r == AVERROR(EAGAIN)) {
                drain(e);
                continue;
            }
            fail(e, "the encoder would not finish");
            return -5;
        }
        drain(e);
    }
    return 0;
}

// ---- picture ----

static int send_video_frame(struct encoder *e, AVFrame *f, int64_t pts_us) {
    f->pts = pts_us;
    int r = send_frame(e, f);
    if (r == 0) e->frames++;
    return r;
}

static int send_picture(struct encoder *e, const void *data, int size, int64_t pts_us) {
    int w = e->width, h = e->height;
    if (size < w * h * 3 / 2) {
        fail(e, "the picture is too small for NV12");
        return -5;
    }
    AVFrame *sw = av_frame_alloc();
    AVFrame *hw = av_frame_alloc();
    if (!sw || !hw) {
        av_frame_free(&sw);
        av_frame_free(&hw);
        return -12;
    }
    sw->format = AV_PIX_FMT_NV12;
    sw->width = w;
    sw->height = h;
    int r = av_frame_get_buffer(sw, 0);
    if (r < 0) {
        av_frame_free(&sw);
        av_frame_free(&hw);
        return -12;
    }
    const uint8_t *src = data;
    for (int y = 0; y < h; y++) memcpy(sw->data[0] + (size_t)y * sw->linesize[0], src + (size_t)y * w, w);
    for (int y = 0; y < h / 2; y++)
        memcpy(sw->data[1] + (size_t)y * sw->linesize[1], src + (size_t)w * h + (size_t)y * w, w);
    hw->format = AV_PIX_FMT_VAAPI;
    hw->width = w;
    hw->height = h;
    r = av_hwframe_get_buffer(e->c->hw_frames_ctx, hw, 0);
    if (r >= 0) r = av_hwframe_transfer_data(hw, sw, 0);
    av_frame_free(&sw);
    if (r < 0) {
        av_frame_free(&hw);
        fail(e, "the picture would not go to the chip");
        return -5;
    }
    r = send_video_frame(e, hw, pts_us);
    av_frame_free(&hw);
    return r;
}

// The chip's surface over a window buffer, made once and kept.
static VASurfaceID buffer_surface(struct encoder *e, const int64_t *b) {
    int64_t id = b[0] | (int64_t)((uint64_t)b[1] << 32);
    for (int i = 0; i < e->seen_count; i++)
        if (e->seen[i].id == id) return e->seen[i].s;
    VASurfaceID s = kd_chip_buffer_surface(b);
    if (s == VA_INVALID_ID) return VA_INVALID_ID;
    if (e->seen_count < 16) {
        e->seen[e->seen_count].id = id;
        e->seen[e->seen_count].s = s;
        e->seen_count++;
    } else {
        int i = e->seen_turn++ % 16;
        VADisplay display = kd_chip_display();
        if (display) {
            kd_chip_lock();
            vaDestroySurfaces(display, &e->seen[i].s, 1);
            kd_chip_unlock();
        }
        e->seen[i].id = id;
        e->seen[i].s = s;
    }
    return s;
}

EXPORT int kd_media_enc_rgba(void *handle, const void *rgba, int width, int height, int stride,
                             int64_t pts_us) {
    struct encoder *e = handle;
    if (!e || e->broken || e->audio) return -5;
    if (width <= 0 || height <= 0 || !rgba) return -5;
    struct SwsContext *sws = sws_getContext(width, height, AV_PIX_FMT_RGBA, e->width, e->height,
                                            AV_PIX_FMT_NV12, SWS_BILINEAR, NULL, NULL, NULL);
    if (!sws) {
        fail(e, "no converter for the picture");
        return -5;
    }
    int size = e->width * e->height * 3 / 2;
    uint8_t *nv12 = malloc((size_t)size);
    if (!nv12) {
        sws_freeContext(sws);
        return -12;
    }
    uint8_t *dst[4] = {nv12, nv12 + (size_t)e->width * e->height, NULL, NULL};
    int dst_stride[4] = {e->width, e->width, 0, 0};
    const uint8_t *src[4] = {rgba, NULL, NULL, NULL};
    int src_stride[4] = {stride, 0, 0, 0};
    sws_scale(sws, src, src_stride, 0, height, dst, dst_stride);
    sws_freeContext(sws);
    int r = send_picture(e, nv12, size, pts_us);
    free(nv12);
    return r;
}

EXPORT int kd_media_enc_surface(void *handle, const int64_t *b, int64_t pts_us) {
    struct encoder *e = handle;
    if (!e || e->broken || e->audio) return -5;
    VASurfaceID src = buffer_surface(e, b);
    if (src == VA_INVALID_ID) {
        fail(e, "the window's buffer would not become a surface");
        return -5;
    }
    // The buffer is the app's picture (full range RGB); the chip's copier makes it NV12 for the encoder.
    int r = kd_chip_vpp(src, (int)b[3], (int)b[4], e->nv12, e->width, e->height, 1, SWS_CS_ITU709);
    if (r != 0) {
        fail(e, "the chip's copier would not make the picture");
        return -5;
    }
    if (!e->frame) e->frame = av_frame_alloc();
    AVFrame *f = e->frame;
    if (!f) return -12;
    av_frame_unref(f);
    f->format = AV_PIX_FMT_VAAPI;
    f->width = e->width;
    f->height = e->height;
    f->data[3] = (uint8_t *)(uintptr_t)e->nv12;
    f->hw_frames_ctx = av_buffer_ref(e->c->hw_frames_ctx);
    r = send_video_frame(e, f, pts_us);
    av_frame_unref(f);
    return r;
}

EXPORT int kd_media_enc_send(void *handle, const void *data, int size, int64_t pts_us, int end) {
    struct encoder *e = handle;
    if (!e || e->broken) return -5;
    if (!e->started) e->started = 1;
    if (e->audio) return send_sound(e, data, size, end);
    if (size > 0 && data) {
        int r = send_picture(e, data, size, pts_us);
        if (r < 0) return r;
    }
    if (end && !e->ended) {
        e->ended = 1;
        for (int tries = 0; tries < 100; tries++) {
            int r = avcodec_send_frame(e->c, NULL);
            if (r == 0 || r == AVERROR_EOF) break;
            if (r == AVERROR(EAGAIN)) {
                drain(e);
                continue;
            }
            fail(e, "the encoder would not finish");
            return -5;
        }
        drain(e);
    }
    return 0;
}

EXPORT int kd_media_enc_get(void *handle, int64_t *info, void *out, int room) {
    struct encoder *e = handle;
    if (!info) return 0;
    info[0] = 1;
    info[1] = info[2] = info[3] = info[4] = info[5] = 0;
    if (!e) return 0;
    if (e->broken) {
        info[0] = 3;
        return 0;
    }
    if (!e->head) {
        if (e->flushed) info[0] = 2;
        return 0;
    }
    struct packet *q = e->head;
    if (q->size > room) {
        info[0] = 0;
        info[1] = q->size;
        return -12;
    }
    if (q->size > 0 && out) memcpy(out, q->data, (size_t)q->size);
    info[0] = 0;
    info[1] = q->pts;
    info[2] = q->key ? 1 : 0;
    info[3] = e->audio ? e->out_rate : e->width;
    info[4] = e->audio ? e->channels : e->height;
    info[5] = q->duration;
    e->head = q->next;
    if (!e->head) e->tail = NULL;
    int n = q->size;
    free(q->data);
    free(q);
    return n;
}

EXPORT int kd_media_enc_extra(void *handle, void *out, int room) {
    struct encoder *e = handle;
    if (!e || !e->extra || e->extra_size <= 0) return 0;
    int n = e->extra_size < room ? e->extra_size : room;
    if (out && n > 0) memcpy(out, e->extra, (size_t)n);
    return e->extra_size;
}

// ---- the muxer ----

struct muxer {
    AVFormatContext *fmt;
    AVIOContext *io;
    uint8_t *buf;
    int fd;
    int format;
    int started;
    int rotation;
    // One sample a track waits with, so its duration is the time to the next one.
    struct {
        uint8_t *data;
        int size;
        int64_t pts;
        int64_t duration;
        int key;
        int has;
    } pending[8];
};

static int mux_write(void *opaque, const uint8_t *buf, int size) {
    struct muxer *m = opaque;
    int done = 0;
    while (done < size) {
        ssize_t n = write(m->fd, buf + done, (size_t)(size - done));
        if (n < 0) {
            if (errno == EINTR) continue;
            return AVERROR(errno);
        }
        if (n == 0) return AVERROR(EIO);
        done += (int)n;
    }
    return size;
}

static int64_t mux_seek(void *opaque, int64_t offset, int whence) {
    struct muxer *m = opaque;
    if (whence & AVSEEK_SIZE) {
        struct stat st;
        return fstat(m->fd, &st) == 0 ? st.st_size : AVERROR(EIO);
    }
    whence &= ~AVSEEK_FORCE;
    off_t r = lseek(m->fd, (off_t)offset, whence);
    return r < 0 ? AVERROR(errno) : r;
}

EXPORT void *kd_media_mux_open(int fd, int format, char *why, int size) {
    static const char *names[] = {"mp4", "webm", "3gp", NULL, "ogg"};
    if (why && size > 0) why[0] = 0;
    if (format < 0 || format > 4 || !names[format]) {
        if (why) snprintf(why, size, "no muxer for format %d", format);
        return NULL;
    }
    struct muxer *m = calloc(1, sizeof *m);
    if (!m) {
        if (why) snprintf(why, size, "no memory");
        return NULL;
    }
    m->fd = dup(fd);
    if (m->fd < 0) {
        if (why) snprintf(why, size, "the file is not open");
        free(m);
        return NULL;
    }
    m->format = format;
    int r = avformat_alloc_output_context2(&m->fmt, NULL, names[format], NULL);
    if (r < 0 || !m->fmt) {
        if (why) snprintf(why, size, "no %s muxer is built in", names[format]);
        close(m->fd);
        free(m);
        return NULL;
    }
    m->buf = av_malloc(65536);
    if (!m->buf) {
        if (why) snprintf(why, size, "no memory");
        avformat_free_context(m->fmt);
        close(m->fd);
        free(m);
        return NULL;
    }
    m->io = avio_alloc_context(m->buf, 65536, 1, m, NULL, mux_write, mux_seek);
    if (!m->io) {
        if (why) snprintf(why, size, "no memory");
        av_free(m->buf);
        avformat_free_context(m->fmt);
        close(m->fd);
        free(m);
        return NULL;
    }
    m->fmt->pb = m->io;
    m->fmt->flags |= AVFMT_FLAG_CUSTOM_IO;
    return m;
}

EXPORT void kd_media_mux_close(void *handle) {
    struct muxer *m = handle;
    if (!m) return;
    for (int i = 0; i < 8; i++) free(m->pending[i].data);
    if (m->fmt) {
        if (m->fmt->pb) avio_context_free(&m->fmt->pb);
        avformat_free_context(m->fmt);
    }
    if (m->fd >= 0) close(m->fd);
    free(m);
}

EXPORT int kd_media_mux_track(void *handle, const char *mime, const int64_t *opts, const void *extra,
                              int extra_size, char *why, int size) {
    struct muxer *m = handle;
    if (why && size > 0) why[0] = 0;
    if (!m || m->started) {
        if (why) snprintf(why, size, "the muxer is not ready for tracks");
        return -1;
    }
    enum AVCodecID id;
    enum AVMediaType type;
    if (!strcmp(mime, "video/avc")) {
        id = AV_CODEC_ID_H264;
        type = AVMEDIA_TYPE_VIDEO;
    } else if (!strcmp(mime, "video/hevc")) {
        id = AV_CODEC_ID_HEVC;
        type = AVMEDIA_TYPE_VIDEO;
    } else if (!strcmp(mime, "audio/mp4a-latm")) {
        id = AV_CODEC_ID_AAC;
        type = AVMEDIA_TYPE_AUDIO;
    } else if (!strcmp(mime, "audio/opus")) {
        id = AV_CODEC_ID_OPUS;
        type = AVMEDIA_TYPE_AUDIO;
    } else {
        if (why) snprintf(why, size, "no muxer for %s", mime);
        return -1;
    }
    AVStream *st = avformat_new_stream(m->fmt, NULL);
    if (!st) {
        if (why) snprintf(why, size, "no memory for a track");
        return -1;
    }
    st->time_base = (AVRational){1, 1000000};
    st->codecpar->codec_type = type;
    st->codecpar->codec_id = id;
    if (type == AVMEDIA_TYPE_VIDEO) {
        st->codecpar->width = (int)opts[0];
        st->codecpar->height = (int)opts[1];
        st->codecpar->bit_rate = opts[3];
        int rotation = (int)opts[2];
        if (rotation != 0) {
            AVPacketSideData *sd = av_packet_side_data_new(&st->codecpar->coded_side_data,
                                                           &st->codecpar->nb_coded_side_data,
                                                           AV_PKT_DATA_DISPLAYMATRIX,
                                                           9 * sizeof(int32_t), 0);
            if (sd) av_display_rotation_set((int32_t *)sd->data, (double)rotation);
        }
    } else {
        st->codecpar->sample_rate = (int)opts[0];
        av_channel_layout_default(&st->codecpar->ch_layout, (int)opts[1]);
        st->codecpar->bit_rate = opts[3];
        st->codecpar->frame_size = !strcmp(mime, "audio/opus") ? 960 : 1024;
    }
    if (extra && extra_size > 0) {
        st->codecpar->extradata = av_mallocz((size_t)extra_size + AV_INPUT_BUFFER_PADDING_SIZE);
        if (!st->codecpar->extradata) {
            if (why) snprintf(why, size, "no memory for the codec data");
            return -1;
        }
        memcpy(st->codecpar->extradata, extra, (size_t)extra_size);
        st->codecpar->extradata_size = extra_size;
    }
    return st->index;
}

EXPORT int kd_media_mux_start(void *handle, char *why, int size) {
    struct muxer *m = handle;
    if (why && size > 0) why[0] = 0;
    if (!m || m->started) {
        if (why) snprintf(why, size, "the muxer is not ready");
        return -1;
    }
    int r = avformat_write_header(m->fmt, NULL);
    if (r < 0) {
        if (why) snprintf(why, size, "the muxer would not start (%d)", r);
        return -1;
    }
    m->started = 1;
    return 0;
}

// Writes one sample with its duration, in microseconds.
static int write_one(struct muxer *m, int t, const void *data, int size, int64_t pts_us, int64_t duration_us,
                     int key) {
    AVStream *st = m->fmt->streams[t];
    AVPacket *p = av_packet_alloc();
    if (!p) return -1;
    if (av_new_packet(p, size) < 0) {
        av_packet_free(&p);
        return -1;
    }
    if (size > 0 && data) memcpy(p->data, data, (size_t)size);
    p->stream_index = t;
    p->pts = p->dts = av_rescale_q(pts_us, (AVRational){1, 1000000}, st->time_base);
    p->duration = av_rescale_q(duration_us > 0 ? duration_us : 1000, (AVRational){1, 1000000},
                               st->time_base);
    p->flags = key ? AV_PKT_FLAG_KEY : 0;
    int r = av_interleaved_write_frame(m->fmt, p);
    av_packet_free(&p);
    return r < 0 ? -1 : 0;
}

EXPORT int kd_media_mux_write(void *handle, int t, const void *data, int size, int64_t pts_us, int key) {
    struct muxer *m = handle;
    if (!m || !m->started || t < 0 || t >= (int)m->fmt->nb_streams || t >= 8) return -1;
    if (m->pending[t].has) {
        int64_t duration = pts_us - m->pending[t].pts;
        if (duration <= 0) duration = m->pending[t].duration > 0 ? m->pending[t].duration : 1000;
        m->pending[t].duration = duration;
        int r = write_one(m, t, m->pending[t].data, m->pending[t].size, m->pending[t].pts, duration,
                          m->pending[t].key);
        if (r != 0) return r;
        m->pending[t].has = 0;
    }
    uint8_t *copy = malloc(size > 0 ? (size_t)size : 1);
    if (!copy) return -1;
    if (size > 0 && data) memcpy(copy, data, (size_t)size);
    free(m->pending[t].data);
    m->pending[t].data = copy;
    m->pending[t].size = size;
    m->pending[t].pts = pts_us;
    m->pending[t].key = key;
    m->pending[t].has = 1;
    return 0;
}

EXPORT int kd_media_mux_stop(void *handle, char *why, int size) {
    struct muxer *m = handle;
    if (why && size > 0) why[0] = 0;
    if (!m || !m->started) return -1;
    for (int t = 0; t < 8 && t < (int)m->fmt->nb_streams; t++) {
        if (!m->pending[t].has) continue;
        int64_t duration = m->pending[t].duration > 0 ? m->pending[t].duration : 1000;
        write_one(m, t, m->pending[t].data, m->pending[t].size, m->pending[t].pts, duration,
                  m->pending[t].key);
        m->pending[t].has = 0;
    }
    int r = av_write_trailer(m->fmt);
    m->started = 0;
    if (r < 0) {
        if (why) snprintf(why, size, "the muxer would not finish (%d)", r);
        return -1;
    }
    return 0;
}
