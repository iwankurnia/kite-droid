// What the parts of the desktop's media side say to each other (M5.3).
#pragma once

#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext.h>
#include <libswscale/swscale.h>
#include <va/va.h>

// One decoder: FFmpeg's context, the sound's and the picture's converters, and what it has shown.
struct dec {
    AVCodecContext *c;
    struct SwrContext *swr;
    struct SwsContext *sws;
    int hw, wantfmt, soft;
    AVPacket *p;
    int last_rate, last_ch, last_fmt;
    int64_t soft_shown, chip_shown;
    int chip_told;
    int video;
};

// The colour space of a frame, as swscale names it (SWS_CS_*).
int kd_space(const AVFrame *f);
// The chip's copier: a decoded surface into a window's buffer. 0 if done.
int kd_chip_show(void *frame, const int64_t *b);
// The chip's surface over a window buffer (DRM prime), and the chip's copier from one surface to another.
VASurfaceID kd_chip_buffer_surface(const int64_t *b);
int kd_chip_vpp(VASurfaceID src, int sw, int sh, VASurfaceID dst, int dw, int dh, int full_range,
                int colorspace);

// What the copier is to draw: a part of the picture, mirrored first and then turned clockwise by so many
// degrees, filling `width` x `height` of a window's buffer (as kd_media_show takes it) or of a surface.
struct kd_draw {
    int x, y, across, down;
    int turn, mirrored;
    int width, height;
    int side, edge;  // black at the left and right, and at the top and bottom
    const int64_t *buffer;  // NULL: `surface`
    VASurfaceID surface;
    int yuv;
};
int kd_chip_draw(const AVFrame *f, const struct kd_draw *how);

// 1 if the chip has an encoder (VA-API EncSliceLP or EncSlice) for this mime, else 0.
int kd_chip_can_encode(const char *mime);
// The chip's display and device, made once; NULL without one.
VADisplay kd_chip_display(void);
AVBufferRef *kd_chip_device(void);
void kd_chip_lock(void);
void kd_chip_unlock(void);
