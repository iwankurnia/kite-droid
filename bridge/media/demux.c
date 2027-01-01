// The reader: films and music files taken apart by FFmpeg's demuxers (M5.4). The bytes come from our own
// AVIO over a file descriptor, so nothing here opens a path or a network: Android's side hands us an open
// file, and the app's own HTTP client has already put internet addresses in one.
#define _GNU_SOURCE
#include "media.h"

#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include <libavcodec/bsf.h>
#include <libavcodec/codec_desc.h>
#include <libavformat/avformat.h>
#include <libavutil/display.h>
#include <libavutil/dict.h>

#define EXPORT __attribute__((visibility("default")))
#define MOST 64

struct reader {
    AVFormatContext *fmt;
    AVIOContext *io;
    uint8_t *buf;
    int fd;
    int asks;  // fd is a socket on which to ask for the bytes
    int64_t base;
    int64_t size;
    int64_t pos;
    AVPacket *pkt;
    int have;
    int streams[MOST];
    int tracks;
    int picked[MOST];
};

// All of `size` bytes, or 0: the other side has closed the socket.
static int receive(int socket, void *into, size_t size) {
    size_t done = 0;
    while (done < size) {
        ssize_t n = recv(socket, (char *)into + done, size - done, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return 0;
        done += (size_t)n;
    }
    return 1;
}

// From Android's side, which has the bytes (media/Source.java).
static int ask(struct reader *r, uint8_t *into, int size) {
    struct __attribute__((packed)) {
        int64_t at;
        int32_t most;
    } asked = {r->pos, size};
    int32_t got;
    if (send(r->fd, &asked, sizeof asked, MSG_NOSIGNAL) != sizeof asked) return AVERROR_EOF;
    if (!receive(r->fd, &got, sizeof got)) return AVERROR_EOF;
    if (got < 0) return AVERROR(EIO);
    if (got == 0 || got > size || !receive(r->fd, into, (size_t)got)) return AVERROR_EOF;
    r->pos += got;
    return got;
}

static int read_packet(void *opaque, uint8_t *into, int size) {
    struct reader *r = opaque;
    if (r->asks) return r->size >= 0 && r->pos >= r->size ? AVERROR_EOF : ask(r, into, size);
    if (r->pos >= r->size) return AVERROR_EOF;
    int64_t left = r->size - r->pos;
    if (size > left) size = (int)left;
    ssize_t n = pread(r->fd, into, (size_t)size, (off_t)(r->base + r->pos));
    if (n < 0) return AVERROR(errno);
    if (n == 0) return AVERROR_EOF;
    r->pos += n;
    return (int)n;
}

static int64_t seek_to(void *opaque, int64_t offset, int whence) {
    struct reader *r = opaque;
    if (whence & AVSEEK_SIZE) return r->size >= 0 ? r->size : AVERROR(ENOSYS);
    whence &= ~AVSEEK_FORCE;
    int64_t to;
    if (whence == SEEK_SET) to = offset;
    else if (whence == SEEK_CUR) to = r->pos + offset;
    else if (whence == SEEK_END && r->size >= 0) to = r->size + offset;
    else return AVERROR(EINVAL);
    if (to < 0) to = 0;
    if (r->size >= 0 && to > r->size) to = r->size;
    r->pos = to;
    return to;
}

EXPORT void *kd_media_in_open(int kind, const char *path, int64_t fd, int64_t offset, int64_t length,
                              char *why, int size) {
    int open_fd = -1;
    av_log_set_level(AV_LOG_ERROR);
    if (kind == 0) {
        open_fd = open(path, O_RDONLY | O_CLOEXEC);
        if (open_fd < 0) {
            snprintf(why, (size_t)size, "cannot open %s: %s", path, strerror(errno));
            return NULL;
        }
    } else if (kind == 1 || kind == 2) {
        open_fd = fcntl((int)fd, F_DUPFD_CLOEXEC, 0);
        if (open_fd < 0) {
            snprintf(why, (size_t)size, "cannot use the file: %s", strerror(errno));
            return NULL;
        }
    } else {
        snprintf(why, (size_t)size, "no such kind of source: %d", kind);
        return NULL;
    }
    struct stat st;
    if (fstat(open_fd, &st) != 0 || !(kind == 2 ? S_ISSOCK(st.st_mode) : S_ISREG(st.st_mode))) {
        snprintf(why, (size_t)size, "not a file");
        close(open_fd);
        return NULL;
    }
    struct reader *r = av_mallocz(sizeof *r);
    if (!r) {
        snprintf(why, (size_t)size, "no memory");
        close(open_fd);
        return NULL;
    }
    r->fd = open_fd;
    r->asks = kind == 2;
    r->base = kind == 1 ? offset : 0;
    r->size = r->asks ? length : st.st_size - r->base;
    if (!r->asks && (r->base < 0 || r->size < 0)) {
        snprintf(why, (size_t)size, "the offset is past the end of the file");
        kd_media_in_close(r);
        return NULL;
    }
    if (kind == 1 && length > 0 && length < r->size) r->size = length;
    r->pkt = av_packet_alloc();
    r->buf = av_malloc(65536);
    if (!r->pkt || !r->buf) {
        snprintf(why, (size_t)size, "no memory");
        kd_media_in_close(r);
        return NULL;
    }
    r->io = avio_alloc_context(r->buf, 65536, 0, r, read_packet, NULL, seek_to);
    if (!r->io) {
        snprintf(why, (size_t)size, "no memory");
        kd_media_in_close(r);
        return NULL;
    }
    // Where there is no going back, `offset` is 0.
    if (r->asks && !offset) r->io->seekable = 0;
    r->fmt = avformat_alloc_context();
    if (!r->fmt) {
        snprintf(why, (size_t)size, "no memory");
        kd_media_in_close(r);
        return NULL;
    }
    r->fmt->pb = r->io;
    r->fmt->flags |= AVFMT_FLAG_CUSTOM_IO;
    if (r->asks && !offset) {
        // A live stream: it comes no faster than it plays, and somebody is waiting to hear it.
        r->fmt->max_analyze_duration = AV_TIME_BASE;
        r->fmt->probesize = 1 << 18;
    }
    const char *hint = kind == 0 ? path : "input";
    int e = avformat_open_input(&r->fmt, hint, NULL, NULL);
    if (e < 0) {
        char text[128];
        av_strerror(e, text, sizeof text);
        snprintf(why, (size_t)size, "cannot read it: %s", text);
        r->fmt = NULL;
        kd_media_in_close(r);
        return NULL;
    }
    e = avformat_find_stream_info(r->fmt, NULL);
    if (e < 0) {
        char text[128];
        av_strerror(e, text, sizeof text);
        snprintf(why, (size_t)size, "cannot read its streams: %s", text);
        kd_media_in_close(r);
        return NULL;
    }
    for (unsigned i = 0; i < r->fmt->nb_streams && r->tracks < MOST; i++) {
        AVStream *st = r->fmt->streams[i];
        if (st->disposition & AV_DISPOSITION_ATTACHED_PIC) continue;
        r->streams[r->tracks++] = (int)i;
    }
    return r;
}

EXPORT void kd_media_in_close(void *in) {
    struct reader *r = in;
    if (!r) return;
    if (r->fmt) avformat_close_input(&r->fmt);
    if (r->io) {
        av_freep(&r->io->buffer);
        avio_context_free(&r->io);
    } else if (r->buf) {
        av_freep(&r->buf);
    }
    if (r->pkt) av_packet_free(&r->pkt);
    if (r->fd >= 0) close(r->fd);
    av_free(r);
}

EXPORT int kd_media_in_info(void *in, int64_t *out) {
    struct reader *r = in;
    if (!r) return 0;
    out[0] = r->tracks;
    out[1] = r->fmt->duration != AV_NOPTS_VALUE ? r->fmt->duration : 0;
    out[2] = r->fmt->bit_rate;
    out[3] = r->fmt->start_time != AV_NOPTS_VALUE ? r->fmt->start_time : 0;
    return 1;
}

static const char *mime_of(enum AVCodecID id, int kind) {
    switch (id) {
    case AV_CODEC_ID_H264: return "video/avc";
    case AV_CODEC_ID_HEVC: return "video/hevc";
    case AV_CODEC_ID_VP8: return "video/x-vnd.on2.vp8";
    case AV_CODEC_ID_VP9: return "video/x-vnd.on2.vp9";
    case AV_CODEC_ID_AV1: return "video/av01";
    case AV_CODEC_ID_MPEG4: return "video/mp4v-es";
    case AV_CODEC_ID_H263: return "video/3gpp";
    case AV_CODEC_ID_MPEG2VIDEO: return "video/mpeg2";
    case AV_CODEC_ID_MJPEG: return "video/mjpeg";
    case AV_CODEC_ID_AAC: return "audio/mp4a-latm";
    case AV_CODEC_ID_MP3: return "audio/mpeg";
    case AV_CODEC_ID_VORBIS: return "audio/vorbis";
    case AV_CODEC_ID_OPUS: return "audio/opus";
    case AV_CODEC_ID_FLAC: return "audio/flac";
    case AV_CODEC_ID_ALAC: return "audio/alac";
    case AV_CODEC_ID_AC3: return "audio/ac3";
    case AV_CODEC_ID_EAC3: return "audio/eac3";
    case AV_CODEC_ID_AMR_NB: return "audio/3gpp";
    case AV_CODEC_ID_AMR_WB: return "audio/amr-wb";
    case AV_CODEC_ID_PCM_S16LE: return "audio/raw";
    case AV_CODEC_ID_PCM_S16BE: return "audio/raw";
    case AV_CODEC_ID_PCM_U8: return "audio/raw";
    case AV_CODEC_ID_PCM_S24LE: return "audio/raw";
    case AV_CODEC_ID_PCM_S32LE: return "audio/raw";
    case AV_CODEC_ID_PCM_F32LE: return "audio/raw";
    case AV_CODEC_ID_PCM_ALAW: return "audio/g711-alaw";
    case AV_CODEC_ID_PCM_MULAW: return "audio/g711-mlaw";
    case AV_CODEC_ID_SUBRIP: return "application/x-subrip";
    case AV_CODEC_ID_ASS: return "text/x-ssa";
    case AV_CODEC_ID_WEBVTT: return "text/vtt";
    case AV_CODEC_ID_MOV_TEXT: return "text/3gpp-tt";
    default: return kind == AVMEDIA_TYPE_VIDEO ? "video/unknown"
                  : kind == AVMEDIA_TYPE_AUDIO ? "audio/unknown"
                  : kind == AVMEDIA_TYPE_SUBTITLE ? "text/unknown"
                  : "application/unknown";
    }
}

// The codec data Android's side expects: "fLaC" and the stream info for FLAC; the three Vorbis headers
// split apart; everything else as the container gave it.
static int codec_data(AVStream *st, uint8_t **out) {
    AVCodecParameters *p = st->codecpar;
    int n = p->extradata_size;
    if (n <= 0 || !p->extradata) return 0;
    if (p->codec_id == AV_CODEC_ID_FLAC && n == 34) {
        uint8_t *f = av_mallocz(42 + AV_INPUT_BUFFER_PADDING_SIZE);
        if (!f) return 0;
        memcpy(f, "fLaC", 4);
        f[4] = 0x80;
        f[5] = 0;
        f[6] = 0;
        f[7] = 34;
        memcpy(f + 8, p->extradata, 34);
        *out = f;
        return 42;
    }
    uint8_t *c = av_mallocz(n + AV_INPUT_BUFFER_PADDING_SIZE);
    if (!c) return 0;
    memcpy(c, p->extradata, (size_t)n);
    *out = c;
    return n;
}

// The Vorbis headers inside the xiph lacing FFmpeg's Ogg demuxer gives: [2][len id][len comment] + three.
static int vorbis_headers(const uint8_t *e, int n, const uint8_t *at[3], int len[3]) {
    if (n < 3 || e[0] != 2) return 0;
    int i = 1, overall = 3;
    for (int k = 0; k < 2; k++) {
        len[k] = 0;
        while (i < n && e[i] == 0xff) {
            len[k] += 0xff;
            i++;
            overall += 0xff;
        }
        if (i >= n) return 0;
        len[k] += e[i];
        overall += e[i];
        i++;
    }
    len[2] = n - overall;
    if (len[2] < 0) return 0;
    at[0] = e + i;
    at[1] = at[0] + len[0];
    at[2] = at[1] + len[1];
    return 1;
}

EXPORT int kd_media_in_track(void *in, int t, int64_t *out, char *mime, int mime_size, void *extra,
                             int extra_size) {
    struct reader *r = in;
    if (!r || t < 0 || t >= r->tracks) return -1;
    AVStream *st = r->fmt->streams[r->streams[t]];
    AVCodecParameters *p = st->codecpar;
    memset(out, 0, 10 * sizeof *out);
    out[0] = p->codec_type == AVMEDIA_TYPE_VIDEO ? 1
             : p->codec_type == AVMEDIA_TYPE_AUDIO ? 2
             : p->codec_type == AVMEDIA_TYPE_SUBTITLE ? 3
             : 0;
    snprintf(mime, (size_t)mime_size, "%s", mime_of(p->codec_id, p->codec_type));
    if (out[0] == 1) {
        out[1] = p->width;
        out[2] = p->height;
        AVRational fr = av_guess_frame_rate(r->fmt, st, NULL);
        if (fr.num > 0 && fr.den > 0) out[4] = (int64_t)llround(1000.0 * fr.num / fr.den);
    } else if (out[0] == 2) {
        out[1] = p->sample_rate;
        out[2] = p->ch_layout.nb_channels;
    }
    const AVPacketSideData *side = av_packet_side_data_get(p->coded_side_data, p->nb_coded_side_data,
                                                          AV_PKT_DATA_DISPLAYMATRIX);
    if (side && side->size >= 9 * sizeof(int32_t)) {
        double turn = av_display_rotation_get((const int32_t *)side->data);
        if (!isnan(turn)) {
            int deg = (int)llround(-turn);
            deg = ((deg % 360) + 360) % 360;
            out[3] = deg;
        }
    }
    if (p->codec_id == AV_CODEC_ID_PCM_U8) out[9] = 3;
    else if (p->codec_id == AV_CODEC_ID_PCM_S16LE || p->codec_id == AV_CODEC_ID_PCM_S16BE) out[9] = 2;
    else if (p->codec_id == AV_CODEC_ID_PCM_S24LE) out[9] = 21;
    else if (p->codec_id == AV_CODEC_ID_PCM_S32LE) out[9] = 22;
    else if (p->codec_id == AV_CODEC_ID_PCM_F32LE) out[9] = 4;
    if (st->duration != AV_NOPTS_VALUE)
        out[5] = av_rescale_q(st->duration, st->time_base, AV_TIME_BASE_Q);
    out[6] = p->bit_rate > 0 ? p->bit_rate : r->fmt->bit_rate;
    uint8_t *data = NULL;
    int n = codec_data(st, &data);
    if (n > 0 && p->codec_id == AV_CODEC_ID_VORBIS) {
        const uint8_t *at[3];
        int len[3];
        if (vorbis_headers(data, n, at, len) && len[0] < 65536 && len[2] < 65536) {
            // No name of a maker and no comment: a decoder does not read them, and with a cover picture in
            // them they have no room here.
            static const uint8_t none[16] = {3, 'v', 'o', 'r', 'b', 'i', 's', 0, 0, 0, 0, 0, 0, 0, 0, 1};
            if (len[1] > 4096) {
                at[1] = none;
                len[1] = sizeof none;
            }
            // csd-0, csd-1 and csd-2: the identification, comment and setup headers, one each.
            int room = extra_size;
            int at_out = 0;
            int sizes[3] = {len[0], len[1], len[2]};
            out[7] = 0;
            for (int k = 0; k < 3; k++) {
                if (extra && at_out + sizes[k] <= room) {
                    memcpy((uint8_t *)extra + at_out, at[k], (size_t)sizes[k]);
                    at_out += sizes[k];
                }
                out[7] += sizes[k];
            }
            // The three lengths, so Android's side can split them again.
            out[8] = ((int64_t)len[0] << 32) | ((int64_t)len[1] << 16) | (int64_t)len[2];
            av_free(data);
            return 0;
        }
    }
    if (n > 0) {
        out[7] = n;
        if (extra && extra_size > 0) memcpy(extra, data, (size_t)(n < extra_size ? n : extra_size));
    }
    av_free(data);
    return 0;
}

EXPORT int kd_media_in_pick(void *in, int t, int on) {
    struct reader *r = in;
    if (!r || t < 0 || t >= r->tracks) return -1;
    r->picked[t] = on ? 1 : 0;
    return 0;
}

EXPORT int kd_media_in_seek(void *in, int64_t us, int mode) {
    struct reader *r = in;
    if (!r) return -1;
    int64_t ts = us;
    int64_t min = INT64_MIN, max = INT64_MAX;
    if (mode == 0) max = ts;
    else if (mode == 1) min = ts;
    int e = avformat_seek_file(r->fmt, -1, min, ts, max, 0);
    if (e < 0) e = av_seek_frame(r->fmt, -1, ts, mode == 0 ? AVSEEK_FLAG_BACKWARD : 0);
    av_packet_unref(r->pkt);
    r->have = 0;
    return e < 0 ? -1 : 0;
}

static int track_of(struct reader *r, int stream) {
    for (int t = 0; t < r->tracks; t++)
        if (r->streams[t] == stream) return t;
    return -1;
}

EXPORT int kd_media_in_next(void *in, int64_t *out) {
    struct reader *r = in;
    if (!r) return 0;
    av_packet_unref(r->pkt);
    r->have = 0;
    for (;;) {
        int e = av_read_frame(r->fmt, r->pkt);
        if (e < 0) return 0;
        int t = track_of(r, r->pkt->stream_index);
        if (t < 0 || !r->picked[t]) continue;
        AVStream *st = r->fmt->streams[r->pkt->stream_index];
        int64_t pts = r->pkt->pts != AV_NOPTS_VALUE ? r->pkt->pts : r->pkt->dts;
        int64_t dts = r->pkt->dts != AV_NOPTS_VALUE ? r->pkt->dts : pts;
        out[0] = t;
        out[1] = pts != AV_NOPTS_VALUE ? av_rescale_q(pts, st->time_base, AV_TIME_BASE_Q) : 0;
        out[2] = r->pkt->size;
        out[3] = (r->pkt->flags & AV_PKT_FLAG_KEY) ? 1 : 0;
        out[4] = dts != AV_NOPTS_VALUE ? av_rescale_q(dts, st->time_base, AV_TIME_BASE_Q) : 0;
        r->have = 1;
        return 1;
    }
}

EXPORT int kd_media_in_data(void *in, void *out, int size) {
    struct reader *r = in;
    if (!r || !r->have || !out || size <= 0) return 0;
    int n = r->pkt->size < size ? r->pkt->size : size;
    memcpy(out, r->pkt->data, (size_t)n);
    return n;
}

EXPORT int kd_media_in_tag(void *in, const char *name, char *out, int size) {
    struct reader *r = in;
    if (!r || !name) return -1;
    AVDictionaryEntry *e = av_dict_get(r->fmt->metadata, name, NULL, 0);
    if (!e) return -1;
    int n = (int)strlen(e->value);
    if (out && size > 0) {
        int k = n < size - 1 ? n : size - 1;
        memcpy(out, e->value, (size_t)k);
        out[k] = 0;
    }
    return n;
}

EXPORT int kd_media_in_cover(void *in, void *out, int size) {
    struct reader *r = in;
    if (!r) return 0;
    for (unsigned i = 0; i < r->fmt->nb_streams; i++) {
        AVStream *st = r->fmt->streams[i];
        if (!(st->disposition & AV_DISPOSITION_ATTACHED_PIC)) continue;
        int n = st->attached_pic.size;
        if (n <= 0) continue;
        if (out && size > 0) memcpy(out, st->attached_pic.data, (size_t)(n < size ? n : size));
        return n;
    }
    return 0;
}

EXPORT int kd_media_in_format(void *in, char *out, int size) {
    struct reader *r = in;
    if (!r || !r->fmt->iformat) return 0;
    int n = (int)strlen(r->fmt->iformat->name);
    if (out && size > 0) snprintf(out, (size_t)size, "%s", r->fmt->iformat->name);
    return n;
}
