/* KiteOS side of Android's video and music: decoders (on the graphics chip where it can), pictures into Android's buffers, and a file reader. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <linux/dma-buf.h>
#include <drm_fourcc.h>
#include <libavcodec/avcodec.h>
#include <libavcodec/bsf.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_vaapi.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>
#include <libavutil/pixdesc.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>
#include <va/va.h>
#include <va/va_drmcommon.h>
#include <va/va_vpp.h>
#define E __attribute__((visibility("default")))
static AVBufferRef *chip; static VADisplay va; static VAConfigID vcfg = VA_INVALID_ID; static VAContextID vctx = VA_INVALID_ID; static pthread_mutex_t vm = PTHREAD_MUTEX_INITIALIZER; static int tried;
static struct { int64_t id; VASurfaceID s; } seen[48]; static int turn;
static int graphics(void) {
    pthread_mutex_lock(&vm); if (!tried) { tried = 1; av_log_set_level(AV_LOG_ERROR); if (av_hwdevice_ctx_create(&chip, AV_HWDEVICE_TYPE_VAAPI, "/dev/dri/renderD128", 0, 0) >= 0) { va = ((AVVAAPIDeviceContext *)((AVHWDeviceContext *)chip->data)->hwctx)->display; if (vaCreateConfig(va, VAProfileNone, VAEntrypointVideoProc, 0, 0, &vcfg) || vaCreateContext(va, vcfg, 0, 0, 0, 0, 0, &vctx)) vctx = VA_INVALID_ID; } else chip = 0; }
    pthread_mutex_unlock(&vm); return chip != 0;
}
struct dec { AVCodecContext *c; SwrContext *swr; struct SwsContext *sws; int hw, wantfmt, soft; AVPacket *p; int last_rate, last_ch, last_fmt; int64_t soft_shown, chip_shown; };
static enum AVPixelFormat choose(AVCodecContext *c, const enum AVPixelFormat *f) { struct dec *d = c->opaque; for (int i = 0; f[i] != AV_PIX_FMT_NONE; i++) if (f[i] == AV_PIX_FMT_VAAPI && c->hw_device_ctx) { d->hw = 1; return f[i]; } d->hw = 0; for (int i = 0; f[i] != AV_PIX_FMT_NONE; i++) if (!(av_pix_fmt_desc_get(f[i])->flags & AV_PIX_FMT_FLAG_HWACCEL)) return f[i]; return AV_PIX_FMT_NONE; }
static enum AVCodecID idof(const char *m) {
    static const struct { const char *m; int id; } t[] = {{"video/avc", AV_CODEC_ID_H264}, {"video/hevc", AV_CODEC_ID_HEVC}, {"video/x-vnd.on2.vp8", AV_CODEC_ID_VP8}, {"video/x-vnd.on2.vp9", AV_CODEC_ID_VP9}, {"video/av01", AV_CODEC_ID_AV1}, {"video/mp4v-es", AV_CODEC_ID_MPEG4}, {"video/3gpp", AV_CODEC_ID_H263}, {"video/mpeg2", AV_CODEC_ID_MPEG2VIDEO}, {"video/mjpeg", AV_CODEC_ID_MJPEG},
        {"audio/mp4a-latm", AV_CODEC_ID_AAC}, {"audio/mpeg", AV_CODEC_ID_MP3}, {"audio/vorbis", AV_CODEC_ID_VORBIS}, {"audio/opus", AV_CODEC_ID_OPUS}, {"audio/flac", AV_CODEC_ID_FLAC}, {"audio/alac", AV_CODEC_ID_ALAC}, {"audio/ac3", AV_CODEC_ID_AC3}, {"audio/eac3", AV_CODEC_ID_EAC3}, {"audio/3gpp", AV_CODEC_ID_AMR_NB}, {"audio/amr-wb", AV_CODEC_ID_AMR_WB}, {"audio/raw", AV_CODEC_ID_PCM_S16LE}, {"audio/g711-alaw", AV_CODEC_ID_PCM_ALAW}, {"audio/g711-mlaw", AV_CODEC_ID_PCM_MULAW}};
    for (unsigned i = 0; i < sizeof t / sizeof *t; i++) if (!strcasecmp(t[i].m, m)) return t[i].id; return AV_CODEC_ID_NONE;
}
static const char *mimeof(int id) { static const char *n[] = {"video/avc", "video/hevc", "video/x-vnd.on2.vp8", "video/x-vnd.on2.vp9", "video/av01", "video/mp4v-es", "video/3gpp", "video/mpeg2", "video/mjpeg", "audio/mp4a-latm", "audio/mpeg", "audio/vorbis", "audio/opus", "audio/flac", "audio/alac", "audio/ac3", "audio/eac3", "audio/3gpp", "audio/amr-wb", "audio/raw", "audio/g711-alaw", "audio/g711-mlaw"}; for (unsigned i = 0; i < sizeof n / sizeof *n; i++) if (idof(n[i]) == (enum AVCodecID)id) return n[i]; return 0; }
/* can the graphics chip decode this? 1 yes, 0 no */
E int km_chip(const char *mime) {
    if (!graphics()) return 0; static const struct { int id; VAProfile p; } t[] = {{AV_CODEC_ID_H264, VAProfileH264High}, {AV_CODEC_ID_HEVC, VAProfileHEVCMain}, {AV_CODEC_ID_VP8, VAProfileVP8Version0_3}, {AV_CODEC_ID_VP9, VAProfileVP9Profile0}, {AV_CODEC_ID_AV1, VAProfileAV1Profile0}, {AV_CODEC_ID_MPEG2VIDEO, VAProfileMPEG2Main}}; int id = idof(mime);
    for (unsigned i = 0; i < sizeof t / sizeof *t; i++) if (t[i].id == id) { VAEntrypoint e[16]; int n = 0; pthread_mutex_lock(&vm); if (vaQueryConfigEntrypoints(va, t[i].p, e, &n)) n = 0; pthread_mutex_unlock(&vm); while (n--) if (e[n] == VAEntrypointVLD) return 1; } return 0;
}
/* o: extra data, its size, width or rate, height or channels, use the chip, wanted sound format (2 = 16 bit, 4 = float) */
E struct dec *km_open(const char *mime, const int64_t *o) {
    int id = idof(mime), hw = o[4] && km_chip(mime); const AVCodec *k = id == AV_CODEC_ID_AV1 ? avcodec_find_decoder_by_name(hw ? "av1" : "libdav1d") : avcodec_find_decoder(id); if (!k) return 0;
    struct dec *d = av_mallocz(sizeof *d); d->c = avcodec_alloc_context3(k); d->c->opaque = d; d->p = av_packet_alloc(); d->wantfmt = o[5] == 4 ? 4 : 2; d->c->pkt_timebase = (AVRational){1, 1000000}; d->soft = !hw;
    if (o[1] > 0) { d->c->extradata = av_mallocz(o[1] + AV_INPUT_BUFFER_PADDING_SIZE); memcpy(d->c->extradata, (void *)o[0], o[1]); d->c->extradata_size = o[1]; }
    if (k->type == AVMEDIA_TYPE_VIDEO) { d->c->width = o[2]; d->c->height = o[3]; d->c->get_format = choose; if (hw) { d->c->hw_device_ctx = av_buffer_ref(chip); d->c->extra_hw_frames = 6; d->c->thread_count = 1; } else { d->c->thread_count = 4; d->c->thread_type = FF_THREAD_SLICE | FF_THREAD_FRAME; } }
    else { d->c->sample_rate = o[2]; av_channel_layout_default(&d->c->ch_layout, o[3] > 0 ? o[3] : 2); d->c->thread_count = 1; }
    int r = avcodec_open2(d->c, k, 0); if (r < 0) { fprintf(stderr, "decoder %s: %s\n", mime, av_err2str(r)); avcodec_free_context(&d->c); av_packet_free(&d->p); av_free(d); return 0; } return d;
}
E int km_send(struct dec *d, const void *data, int n, int64_t pts, int end) { if (end && n <= 0) return avcodec_send_packet(d->c, 0) == AVERROR(EAGAIN) ? -11 : 0; int r = av_new_packet(d->p, n); if (r < 0) return -12; memcpy(d->p->data, data, n); d->p->pts = pts; d->p->dts = AV_NOPTS_VALUE; r = avcodec_send_packet(d->c, d->p); av_packet_unref(d->p); return r == AVERROR(EAGAIN) ? -11 : r < 0 ? -5 : 0; }
/* i: result (0 a frame, 1 nothing yet, 2 the end, 3 broken), time, width or rate, height or channels, samples, full range, colours, transfer, on the chip */
E AVFrame *km_get(struct dec *d, int64_t *i) {
    AVFrame *f = av_frame_alloc(); int r = avcodec_receive_frame(d->c, f); if (r < 0) { av_frame_free(&f); i[0] = r == AVERROR(EAGAIN) ? 1 : r == AVERROR_EOF ? 2 : 3; return 0; }
    i[0] = 0; i[1] = f->pts == AV_NOPTS_VALUE ? f->best_effort_timestamp : f->pts; int v = d->c->codec_type == AVMEDIA_TYPE_VIDEO; i[2] = v ? f->width : f->sample_rate; i[3] = v ? f->height : f->ch_layout.nb_channels; i[4] = f->nb_samples; i[5] = f->color_range == AVCOL_RANGE_JPEG; i[6] = f->colorspace; i[7] = f->color_trc; i[8] = f->format == AV_PIX_FMT_VAAPI; return f;
}
E void km_free(AVFrame *f) { av_frame_free(&f); }
E void km_flush(struct dec *d) { avcodec_flush_buffers(d->c); }
E void km_close(struct dec *d) { avcodec_free_context(&d->c); av_packet_free(&d->p); swr_free(&d->swr); sws_freeContext(d->sws); av_free(d); }
/* sound as the app wants it, channels side by side; returns bytes */
E int km_sound(struct dec *d, AVFrame *f, void *out) {
    int ch = f->ch_layout.nb_channels, of = d->wantfmt == 4 ? AV_SAMPLE_FMT_FLT : AV_SAMPLE_FMT_S16, b = av_get_bytes_per_sample(of) * ch;
    if (f->format == of) { memcpy(out, f->data[0], (size_t)f->nb_samples * b); return f->nb_samples * b; }
    if (!d->swr || d->last_rate != f->sample_rate || d->last_ch != ch || d->last_fmt != f->format) { swr_free(&d->swr); if (swr_alloc_set_opts2(&d->swr, &f->ch_layout, of, f->sample_rate, &f->ch_layout, f->format, f->sample_rate, 0, 0) < 0 || swr_init(d->swr) < 0) return 0; d->last_rate = f->sample_rate; d->last_ch = ch; d->last_fmt = f->format; }
    uint8_t *o[1] = {out}; int n = swr_convert(d->swr, o, f->nb_samples, (const uint8_t **)f->extended_data, f->nb_samples); return n < 0 ? 0 : n * b;
}
static int space(const AVFrame *f) { return f->colorspace == AVCOL_SPC_BT2020_NCL ? SWS_CS_BT2020 : f->colorspace == AVCOL_SPC_BT709 || f->colorspace == AVCOL_SPC_UNSPECIFIED && f->height >= 720 ? SWS_CS_ITU709 : SWS_CS_ITU601; }
/* b: number of the picture memory, file, width, height, bytes a line, kind, size. The graphics chip copies and changes the colours; the processor never touches the picture. */
static int on_chip(AVFrame *f, const int64_t *b) {
    if (vctx == VA_INVALID_ID) return -1; VASurfaceID dst = VA_INVALID_ID; for (int i = 0; i < 48; i++) if (seen[i].id == b[0] && b[0]) dst = seen[i].s;
    if (dst == VA_INVALID_ID) {
        VADRMPRIMESurfaceDescriptor p = {.fourcc = b[5] == DRM_FORMAT_XBGR8888 ? VA_FOURCC_RGBX : VA_FOURCC_RGBA, .width = b[2], .height = b[3], .num_objects = 1, .num_layers = 1}; if (b[5] != DRM_FORMAT_XBGR8888 && b[5] != DRM_FORMAT_ABGR8888) return -2; p.objects[0].fd = b[1]; p.objects[0].size = b[6]; p.objects[0].drm_format_modifier = DRM_FORMAT_MOD_LINEAR; p.layers[0].drm_format = b[5]; p.layers[0].num_planes = 1; p.layers[0].pitch[0] = b[4];
        VASurfaceAttrib a[2] = {{VASurfaceAttribMemoryType, VA_SURFACE_ATTRIB_SETTABLE, {VAGenericValueTypeInteger, {.i = VA_SURFACE_ATTRIB_MEM_TYPE_DRM_PRIME_2}}}, {VASurfaceAttribExternalBufferDescriptor, VA_SURFACE_ATTRIB_SETTABLE, {VAGenericValueTypePointer, {.p = &p}}}};
        VAStatus e = vaCreateSurfaces(va, VA_RT_FORMAT_RGB32, b[2], b[3], &dst, 1, a, 2); if (e) { static int said; if (!said++) fprintf(stderr, "picture on the chip: %s\n", vaErrorStr(e)); return -3; } int i = turn++ % 48; if (seen[i].id) vaDestroySurfaces(va, &seen[i].s, 1); seen[i].id = b[0]; seen[i].s = dst;
    }
    VARectangle from = {f->crop_left, f->crop_top, f->width - f->crop_left - f->crop_right, f->height - f->crop_top - f->crop_bottom}, to = {0, 0, b[2], b[3]}; int c = space(f);
    VAProcPipelineParameterBuffer q = {.surface = (VASurfaceID)(uintptr_t)f->data[3], .surface_region = &from, .output_region = &to, .surface_color_standard = c == SWS_CS_BT2020 ? VAProcColorStandardBT2020 : c == SWS_CS_ITU709 ? VAProcColorStandardBT709 : VAProcColorStandardBT601, .output_color_standard = VAProcColorStandardSRGB, .output_background_color = 0xff000000}; q.input_color_properties.color_range = f->color_range == AVCOL_RANGE_JPEG ? VA_SOURCE_RANGE_FULL : VA_SOURCE_RANGE_REDUCED; q.output_color_properties.color_range = VA_SOURCE_RANGE_FULL;
    VABufferID id; VAStatus e = vaCreateBuffer(va, vctx, VAProcPipelineParameterBufferType, sizeof q, 1, &q, &id); if (!e) e = vaBeginPicture(va, vctx, dst); if (!e) { e = vaRenderPicture(va, vctx, &id, 1); VAStatus g = vaEndPicture(va, vctx); if (!e) e = g; } vaDestroyBuffer(va, id); if (e) { static int said; if (!said++) fprintf(stderr, "copy on the chip: %s\n", vaErrorStr(e)); } return e ? -4 : 0;
}
E int km_show(struct dec *d, AVFrame *f, const int64_t *b) {
    if (f->format == AV_PIX_FMT_VAAPI) { pthread_mutex_lock(&vm); int r = on_chip(f, b); pthread_mutex_unlock(&vm); if (!r) { d->chip_shown++; return 0; } }
    AVFrame *s = f, *t = 0; if (f->format == AV_PIX_FMT_VAAPI) { t = av_frame_alloc(); if (av_hwframe_transfer_data(t, f, 0) < 0) { av_frame_free(&t); return -5; } av_frame_copy_props(t, f); s = t; }
    uint8_t *m = mmap(0, b[6], PROT_READ | PROT_WRITE, MAP_SHARED, b[1], 0); int r = -6; if (m != MAP_FAILED) {
        struct dma_buf_sync y = {DMA_BUF_SYNC_START | DMA_BUF_SYNC_WRITE}; ioctl(b[1], DMA_BUF_IOCTL_SYNC, &y); d->sws = sws_getCachedContext(d->sws, s->width, s->height, s->format, b[2], b[3], b[5] == DRM_FORMAT_XBGR8888 ? AV_PIX_FMT_RGB0 : AV_PIX_FMT_RGBA, SWS_FAST_BILINEAR, 0, 0, 0);
        if (d->sws) { sws_setColorspaceDetails(d->sws, sws_getCoefficients(space(f)), f->color_range == AVCOL_RANGE_JPEG, sws_getCoefficients(SWS_CS_DEFAULT), 1, 0, 1 << 16, 1 << 16); uint8_t *o[4] = {m}; int l[4] = {b[4]}; sws_scale(d->sws, (const uint8_t *const *)s->data, s->linesize, 0, s->height, o, l); r = 0; } y.flags = DMA_BUF_SYNC_END | DMA_BUF_SYNC_WRITE; ioctl(b[1], DMA_BUF_IOCTL_SYNC, &y); munmap(m, b[6]); }
    av_frame_free(&t); d->soft_shown++; return r;
}
E int64_t km_shown(struct dec *d, int chip_) { return chip_ ? d->chip_shown : d->soft_shown; }
/* the picture as plain NV12 (kind 0) or RGBA (kind 1) of w x h for apps that read it themselves */
E int km_copy(struct dec *d, AVFrame *f, uint8_t *out, int w, int h, int kind) {
    AVFrame *s = f, *t = 0; if (f->format == AV_PIX_FMT_VAAPI) { t = av_frame_alloc(); if (av_hwframe_transfer_data(t, f, 0) < 0) { av_frame_free(&t); return -5; } av_frame_copy_props(t, f); s = t; }
    d->sws = sws_getCachedContext(d->sws, s->width, s->height, s->format, w, h, kind ? AV_PIX_FMT_RGBA : AV_PIX_FMT_NV12, SWS_BILINEAR, 0, 0, 0); int r = -6; if (d->sws) { if (kind) sws_setColorspaceDetails(d->sws, sws_getCoefficients(space(f)), f->color_range == AVCOL_RANGE_JPEG, sws_getCoefficients(SWS_CS_DEFAULT), 1, 0, 1 << 16, 1 << 16); uint8_t *o[4] = {out, kind ? 0 : out + w * h}; int l[4] = {kind ? w * 4 : w, w}; sws_scale(d->sws, (const uint8_t *const *)s->data, s->linesize, 0, s->height, o, l); r = 0; } av_frame_free(&t); return r;
}
/* ---- reading files ---- */
struct in { AVFormatContext *f; AVIOContext *io; int fd; int64_t base, len, at; AVPacket *p; AVBSFContext *bsf[32]; int have, picked[32]; };
static int in_read(void *u, uint8_t *b, int n) { struct in *i = u; if (i->at + n > i->len) n = i->len - i->at; if (n <= 0) return AVERROR_EOF; ssize_t r = pread(i->fd, b, n, i->base + i->at); if (r <= 0) return AVERROR_EOF; i->at += r; return r; }
static int64_t in_seek(void *u, int64_t o, int w) { struct in *i = u; w &= ~AVSEEK_FORCE; if (w == AVSEEK_SIZE) return i->len; i->at = w == SEEK_CUR ? i->at + o : w == SEEK_END ? i->len + o : o; return i->at; }
E void km_in_close(struct in *i) { if (!i) return; for (int k = 0; k < 32; k++) av_bsf_free(&i->bsf[k]); av_packet_free(&i->p); avformat_close_input(&i->f); if (i->io) { av_freep(&i->io->buffer); avio_context_free(&i->io); } close(i->fd); av_free(i); }
E struct in *km_in_open(int fd, int64_t off, int64_t len) {
    struct in *i = av_mallocz(sizeof *i); av_log_set_level(AV_LOG_ERROR); i->fd = fcntl(fd, F_DUPFD_CLOEXEC, 3); int64_t end = lseek(i->fd, 0, SEEK_END); i->base = off; i->len = len <= 0 || len > end - off ? end - off : len; i->p = av_packet_alloc(); i->io = avio_alloc_context(av_malloc(32768), 32768, 0, i, in_read, 0, in_seek); i->f = avformat_alloc_context(); i->f->pb = i->io;
    if (avformat_open_input(&i->f, 0, 0, 0) < 0 || avformat_find_stream_info(i->f, 0) < 0) { km_in_close(i); return 0; }
    for (unsigned k = 0; k < i->f->nb_streams && k < 32; k++) { AVCodecParameters *q = i->f->streams[k]->codecpar; const char *n = (q->codec_id == AV_CODEC_ID_H264 && q->extradata_size && q->extradata[0] == 1) ? "h264_mp4toannexb" : (q->codec_id == AV_CODEC_ID_HEVC && q->extradata_size && q->extradata[0] == 1) ? "hevc_mp4toannexb" : 0; if (n && av_bsf_alloc(av_bsf_get_by_name(n), &i->bsf[k]) >= 0) { avcodec_parameters_copy(i->bsf[k]->par_in, q); i->bsf[k]->time_base_in = i->f->streams[k]->time_base; av_bsf_init(i->bsf[k]); } } return i;
}
/* t = track: v[0] kind (1 picture, 2 sound, 0 other), width or rate, height or channels, length in µs, turned by, frames a second x1000, bit rate, extra data size, is a cover picture; mime gets the kind's name */
E int km_in_track(struct in *i, int t, int64_t *v, char *mime, uint8_t *extra) {
    if (t < 0) { v[0] = i->f->nb_streams; v[1] = i->f->duration == AV_NOPTS_VALUE ? -1 : i->f->duration; v[2] = i->f->bit_rate; snprintf(mime, 64, "%s", i->f->iformat->name); return 0; } if (t >= (int)i->f->nb_streams) return -1;
    AVStream *s = i->f->streams[t]; AVCodecParameters *q = t < 32 && i->bsf[t] ? i->bsf[t]->par_out : s->codecpar; const char *m = mimeof(q->codec_id); if (!m && q->codec_type == AVMEDIA_TYPE_AUDIO && q->codec_id >= 0x10000 && q->codec_id < 0x11000) m = "audio/raw"; snprintf(mime, 64, "%s", m ? m : "application/octet-stream"); int video = q->codec_type == AVMEDIA_TYPE_VIDEO;
    v[0] = video ? 1 : q->codec_type == AVMEDIA_TYPE_AUDIO ? 2 : 0; v[1] = video ? q->width : q->sample_rate; v[2] = video ? q->height : q->ch_layout.nb_channels; v[3] = s->duration == AV_NOPTS_VALUE ? i->f->duration : av_rescale_q(s->duration, s->time_base, AV_TIME_BASE_Q); v[4] = 0;
    const AVPacketSideData *sd = av_packet_side_data_get(q->coded_side_data, q->nb_coded_side_data, AV_PKT_DATA_DISPLAYMATRIX); if (sd) { extern double av_display_rotation_get(const int32_t *); v[4] = ((int)(-av_display_rotation_get((int32_t *)sd->data)) % 360 + 360) % 360; }
    v[5] = s->avg_frame_rate.den ? (int64_t)s->avg_frame_rate.num * 1000 / s->avg_frame_rate.den : 0; v[6] = q->bit_rate; v[7] = q->extradata_size; v[8] = !!(s->disposition & AV_DISPOSITION_ATTACHED_PIC); if (extra) memcpy(extra, q->extradata, q->extradata_size); return 0;
}
E void km_in_pick(struct in *i, int t, int on) { if (t >= 0 && t < 32) i->picked[t] = on; }
/* next sample of the picked tracks: v = track, time, key frame, size; returns 0, or -1 at the end */
E int km_in_next(struct in *i, int64_t *v) {
    for (;;) { av_packet_unref(i->p); i->have = 0; if (av_read_frame(i->f, i->p) < 0) return -1; int t = i->p->stream_index; if (t >= 32 || !i->picked[t]) continue; if (i->bsf[t]) { if (av_bsf_send_packet(i->bsf[t], i->p) < 0 || av_bsf_receive_packet(i->bsf[t], i->p) < 0) continue; i->p->stream_index = t; }
        int64_t p = i->p->pts == AV_NOPTS_VALUE ? i->p->dts : i->p->pts; v[0] = t; v[1] = p == AV_NOPTS_VALUE ? 0 : av_rescale_q(p, i->f->streams[t]->time_base, AV_TIME_BASE_Q); v[2] = i->p->flags & AV_PKT_FLAG_KEY; v[3] = i->p->size; i->have = 1; return 0; }
}
E int km_in_data(struct in *i, uint8_t *out, int room) { if (!i->have || i->p->size > room) return -1; memcpy(out, i->p->data, i->p->size); return i->p->size; }
/* how: 0 key frame before, 1 key frame after, 2 the nearest */
E int km_in_seek(struct in *i, int64_t us, int how) { i->have = 0; int r = avformat_seek_file(i->f, -1, how == 1 ? us : INT64_MIN, us, how == 0 ? us : INT64_MAX, 0); if (r < 0) r = avformat_seek_file(i->f, -1, INT64_MIN, us, INT64_MAX, 0); for (int k = 0; k < 32; k++) if (i->bsf[k]) av_bsf_flush(i->bsf[k]); return r; }
E int km_in_tag(struct in *i, const char *n, char *out, int room) { const AVDictionaryEntry *e = av_dict_get(i->f->metadata, n, 0, 0); for (unsigned k = 0; !e && k < i->f->nb_streams; k++) e = av_dict_get(i->f->streams[k]->metadata, n, 0, 0); if (!e) return -1; return snprintf(out, room, "%s", e->value); }
E int km_in_cover(struct in *i, uint8_t *out, int room) { for (unsigned k = 0; k < i->f->nb_streams; k++) { AVStream *s = i->f->streams[k]; if (s->disposition & AV_DISPOSITION_ATTACHED_PIC) { if (out && s->attached_pic.size <= room) memcpy(out, s->attached_pic.data, s->attached_pic.size); return s->attached_pic.size; } } return -1; }
