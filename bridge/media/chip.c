// The graphics chip's side of the decoders: VA-API's decoder and its copier, what the chip can decode, and
// a decoded surface into a window's buffer without the processor touching the picture (M5.3).
#define _GNU_SOURCE
#include "media.h"
#include "internal.h"

#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>

#include <drm_fourcc.h>
#include <libavcodec/avcodec.h>
#include <libavutil/hwcontext.h>
#include <libavutil/hwcontext_vaapi.h>
#include <va/va.h>
#include <va/va_drmcommon.h>
#include <va/va_vpp.h>

#define EXPORT __attribute__((visibility("default")))

// The chip's decoder and its copier, made once, on the first question about them.
static AVBufferRef *chip;
static VADisplay va;
static VAConfigID vcfg = VA_INVALID_ID;
static VAContextID vctx = VA_INVALID_ID;
static pthread_mutex_t vm = PTHREAD_MUTEX_INITIALIZER;
static int tried;

// The window buffers the chip has been told about, by the number of their memory.
static struct { int64_t id; VASurfaceID s; } seen[48];
static int turn;

static int graphics(void) {
    pthread_mutex_lock(&vm);
    if (!tried) {
        tried = 1;
        av_log_set_level(AV_LOG_ERROR);
        if (av_hwdevice_ctx_create(&chip, AV_HWDEVICE_TYPE_VAAPI, "/dev/dri/renderD128", NULL, 0) >= 0) {
            va = ((AVVAAPIDeviceContext *)((AVHWDeviceContext *)chip->data)->hwctx)->display;
            if (vaCreateConfig(va, VAProfileNone, VAEntrypointVideoProc, NULL, 0, &vcfg) ||
                vaCreateContext(va, vcfg, 0, 0, 0, NULL, 0, &vctx))
                vctx = VA_INVALID_ID;
        } else {
            chip = NULL;
        }
    }
    pthread_mutex_unlock(&vm);
    return chip != NULL;
}

// The VA-API profile a mime is decoded with on the chip, or VAProfileNone.
static VAProfile profile_of(const char *mime) {
    static const struct { const char *mime; VAProfile p; } t[] = {
        {"video/avc", VAProfileH264High},
        {"video/hevc", VAProfileHEVCMain},
        {"video/x-vnd.on2.vp8", VAProfileVP8Version0_3},
        {"video/x-vnd.on2.vp9", VAProfileVP9Profile0},
        {"video/av01", VAProfileAV1Profile0},
        {"video/mpeg2", VAProfileMPEG2Main},
        {"video/mjpeg", VAProfileJPEGBaseline},
    };
    for (size_t i = 0; i < sizeof t / sizeof *t; i++)
        if (!strcasecmp(t[i].mime, mime)) return t[i].p;
    return VAProfileNone;
}

// The mime of a VA-API profile, or NULL for another codec's.
static const char *mime_of_profile(VAProfile p) {
    if (p == VAProfileH264Main || p == VAProfileH264High || p == VAProfileH264ConstrainedBaseline ||
        p == VAProfileH264MultiviewHigh || p == VAProfileH264StereoHigh)
        return "video/avc";
    if (p == VAProfileHEVCMain || p == VAProfileHEVCMain10) return "video/hevc";
    if (p == VAProfileVP8Version0_3) return "video/x-vnd.on2.vp8";
    if (p == VAProfileVP9Profile0 || p == VAProfileVP9Profile1 || p == VAProfileVP9Profile2 ||
        p == VAProfileVP9Profile3)
        return "video/x-vnd.on2.vp9";
    if (p == VAProfileAV1Profile0 || p == VAProfileAV1Profile1) return "video/av01";
    if (p == VAProfileJPEGBaseline) return "video/mjpeg";
    if (p == VAProfileMPEG2Simple || p == VAProfileMPEG2Main) return "video/mpeg2";
    return NULL;
}

EXPORT int kd_media_chip(const char *mime) {
    if (!graphics()) return 0;
    VAProfile p = profile_of(mime);
    if (p == VAProfileNone) return 0;
    VAEntrypoint e[16];
    int n = 0;
    pthread_mutex_lock(&vm);
    if (vaQueryConfigEntrypoints(va, p, e, &n)) n = 0;
    pthread_mutex_unlock(&vm);
    while (n--)
        if (e[n] == VAEntrypointVLD) return 1;
    return 0;
}

EXPORT int kd_media_profiles(const char *mime, int *out, int most) {
    if (!graphics()) return 0;
    VAProfile p = profile_of(mime);
    if (p == VAProfileNone) return 0;
    VAProfile all[128];
    int n = 0, count = 0;
    pthread_mutex_lock(&vm);
    if (vaQueryConfigProfiles(va, all, &n)) n = 0;
    pthread_mutex_unlock(&vm);
    for (int i = 0; i < n && count < most; i++) {
        if (mime_of_profile(all[i]) == NULL || strcmp(mime_of_profile(all[i]), mime)) continue;
        // Only a profile the chip can decode, not one it merely knows.
        VAEntrypoint e[16];
        int m = 0;
        pthread_mutex_lock(&vm);
        if (vaQueryConfigEntrypoints(va, all[i], e, &m)) m = 0;
        pthread_mutex_unlock(&vm);
        while (m--)
            if (e[m] == VAEntrypointVLD) {
                out[count++] = (int)all[i];
                break;
            }
    }
    return count;
}

EXPORT int kd_media_limits(const char *mime, int64_t *out) {
    out[0] = out[1] = out[2] = 0;
    if (!graphics()) return 0;
    VAProfile p = profile_of(mime);
    if (p == VAProfileNone) return 0;
    VAConfigAttrib a[2] = {{.type = VAConfigAttribMaxPictureWidth}, {.type = VAConfigAttribMaxPictureHeight}};
    pthread_mutex_lock(&vm);
    VAStatus e = vaGetConfigAttributes(va, p, VAEntrypointVLD, a, 2);
    pthread_mutex_unlock(&vm);
    if (e != VA_STATUS_SUCCESS) return 0;
    if (a[0].value != VA_ATTRIB_NOT_SUPPORTED) out[0] = a[0].value;
    if (a[1].value != VA_ATTRIB_NOT_SUPPORTED) out[1] = a[1].value;
    return out[0] != 0 || out[1] != 0;
}

// Runs the copier once. The caller holds the chip's lock.
static VAStatus run_copier(VAProcPipelineParameterBuffer *q, VASurfaceID into) {
    VABufferID bid = VA_INVALID_ID;
    VAStatus e = vaCreateBuffer(va, vctx, VAProcPipelineParameterBufferType, sizeof *q, 1, q, &bid);
    if (e == VA_STATUS_SUCCESS) e = vaBeginPicture(va, vctx, into);
    if (e == VA_STATUS_SUCCESS) {
        e = vaRenderPicture(va, vctx, &bid, 1);
        VAStatus g = vaEndPicture(va, vctx);
        if (e == VA_STATUS_SUCCESS) e = g;
    }
    if (e == VA_STATUS_SUCCESS) e = vaSyncSurface(va, into);
    if (bid != VA_INVALID_ID) vaDestroyBuffer(va, bid);
    return e;
}

static VAProcColorStandardType standard(int space) {
    return space == SWS_CS_BT2020   ? VAProcColorStandardBT2020
           : space == SWS_CS_ITU709 ? VAProcColorStandardBT709
                                    : VAProcColorStandardBT601;
}

// A surface over a window buffer's memory (DRM prime), without a copy. VA_INVALID_ID if it cannot be made.
// The caller holds the chip's lock, or is alone with it.
static VASurfaceID over_buffer(const int64_t *b) {
    if (b[6] != DRM_FORMAT_XBGR8888 && b[6] != DRM_FORMAT_ABGR8888) return VA_INVALID_ID;
    VADRMPRIMESurfaceDescriptor p = {0};
    p.fourcc = b[6] == DRM_FORMAT_XBGR8888 ? VA_FOURCC_RGBX : VA_FOURCC_RGBA;
    p.width = (uint32_t)b[3];
    p.height = (uint32_t)b[4];
    p.num_objects = 1;
    p.num_layers = 1;
    p.objects[0].fd = (int)b[2];
    p.objects[0].size = (uint32_t)(b[7] | (int64_t)((uint64_t)b[8] << 32));
    p.objects[0].drm_format_modifier = (uint64_t)(b[9] | (int64_t)((uint64_t)b[10] << 32));
    p.layers[0].drm_format = (uint32_t)b[6];
    p.layers[0].num_planes = 1;
    p.layers[0].pitch[0] = (uint32_t)b[5];
    p.layers[0].offset[0] = 0;
    VASurfaceAttrib a[2] = {
        {VASurfaceAttribMemoryType, VA_SURFACE_ATTRIB_SETTABLE,
         {VAGenericValueTypeInteger, {.i = VA_SURFACE_ATTRIB_MEM_TYPE_DRM_PRIME_2}}},
        {VASurfaceAttribExternalBufferDescriptor, VA_SURFACE_ATTRIB_SETTABLE,
         {VAGenericValueTypePointer, {.p = &p}}},
    };
    VASurfaceID dst = VA_INVALID_ID;
    VAStatus e = vaCreateSurfaces(va, VA_RT_FORMAT_RGB32, (unsigned)b[3], (unsigned)b[4], &dst, 1, a, 2);
    return e == VA_STATUS_SUCCESS ? dst : VA_INVALID_ID;
}

// The same, remembered: a window has few buffers, and they come round. The caller holds the chip's lock.
static VASurfaceID window_surface(const int64_t *b) {
    int64_t id = b[0] | (int64_t)((uint64_t)b[1] << 32);
    for (int i = 0; i < 48; i++)
        if (seen[i].id == id && id) return seen[i].s;
    VASurfaceID made = over_buffer(b);
    if (made == VA_INVALID_ID) return made;
    int i = turn++ % 48;
    if (seen[i].id) vaDestroySurfaces(va, &seen[i].s, 1);
    seen[i].id = id;
    seen[i].s = made;
    return made;
}

// The decoded surface into the window's buffer, on the chip: the buffer's memory is made a surface of its
// own and the copier writes the picture there, changing the colours and the size as it goes. The caller holds
// the chip's lock.
int kd_chip_show(void *frame, const int64_t *b) {
    AVFrame *f = frame;
    if (vctx == VA_INVALID_ID) return -1;
    if (b[6] != DRM_FORMAT_XBGR8888 && b[6] != DRM_FORMAT_ABGR8888) return -2;
    VASurfaceID dst = window_surface(b);
    if (dst == VA_INVALID_ID) return -3;
    VARectangle from = {f->crop_left, f->crop_top, f->width - f->crop_left - f->crop_right,
                        f->height - f->crop_top - f->crop_bottom};
    VARectangle to = {0, 0, (int16_t)b[3], (int16_t)b[4]};
    VAProcPipelineParameterBuffer q = {0};
    q.surface = (VASurfaceID)(uintptr_t)f->data[3];
    q.surface_region = &from;
    q.output_region = &to;
    q.surface_color_standard = standard(kd_space(f));
    q.output_color_standard = VAProcColorStandardSRGB;
    q.output_background_color = 0xff000000;
    q.input_color_properties.color_range = f->color_range == AVCOL_RANGE_JPEG ? VA_SOURCE_RANGE_FULL
                                                                              : VA_SOURCE_RANGE_REDUCED;
    q.output_color_properties.color_range = VA_SOURCE_RANGE_FULL;
    return run_copier(&q, dst) == VA_STATUS_SUCCESS ? 0 : -4;
}

// The same for others: they keep it and destroy it with vaDestroySurfaces.
VASurfaceID kd_chip_buffer_surface(const int64_t *b) {
    return graphics() ? over_buffer(b) : VA_INVALID_ID;
}

// The copier from one surface to another: colours and size as it goes. 0 if done.
int kd_chip_vpp(VASurfaceID src, int sw, int sh, VASurfaceID dst, int dw, int dh, int full_range,
                int colorspace) {
    if (!graphics() || vctx == VA_INVALID_ID) return -1;
    VARectangle from = {0, 0, (int16_t)sw, (int16_t)sh};
    VARectangle to = {0, 0, (int16_t)dw, (int16_t)dh};
    VAProcPipelineParameterBuffer q = {0};
    q.surface = src;
    q.surface_region = &from;
    q.output_region = &to;
    q.surface_color_standard = standard(colorspace);
    q.output_color_standard = VAProcColorStandardBT709;
    q.input_color_properties.color_range = full_range ? VA_SOURCE_RANGE_FULL : VA_SOURCE_RANGE_REDUCED;
    q.output_color_properties.color_range = VA_SOURCE_RANGE_REDUCED;
    pthread_mutex_lock(&vm);
    VAStatus e = run_copier(&q, dst);
    pthread_mutex_unlock(&vm);
    return e == VA_STATUS_SUCCESS ? 0 : -4;
}

// Can the copier turn and mirror a picture? Not every chip's can. The caller holds the chip's lock.
static int can_turn(unsigned rotation, int mirrored) {
    VAProcPipelineCaps caps = {0};
    if (!rotation && !mirrored) return 1;
    if (vaQueryVideoProcPipelineCaps(va, vctx, NULL, 0, &caps)) return 0;
    return (caps.rotation_flags & 1u << rotation) &&
           (!mirrored || (caps.mirror_flags & VA_MIRROR_HORIZONTAL));
}

// Part of a surface into another surface or a window's buffer (docs/camera.md). 0 if done.
int kd_chip_draw(const AVFrame *f, const struct kd_draw *how) {
    if (!graphics() || vctx == VA_INVALID_ID) return -1;
    // The chip turns first and mirrors then; a camera's picture is mirrored first.
    int degrees = how->mirrored ? (360 - how->turn) % 360 : how->turn;
    unsigned rotation = degrees == 90    ? VA_ROTATION_90
                        : degrees == 180 ? VA_ROTATION_180
                        : degrees == 270 ? VA_ROTATION_270
                                         : VA_ROTATION_NONE;
    VARectangle from = {(int16_t)how->x, (int16_t)how->y, (uint16_t)how->across, (uint16_t)how->down};
    VARectangle to = {(int16_t)how->side, (int16_t)how->edge, (uint16_t)(how->width - 2 * how->side),
                      (uint16_t)(how->height - 2 * how->edge)};
    VAProcPipelineParameterBuffer q = {0};
    q.surface = (VASurfaceID)(uintptr_t)f->data[3];
    q.surface_region = &from;
    q.output_region = &to;
    q.rotation_state = rotation;
    q.mirror_state = how->mirrored ? VA_MIRROR_HORIZONTAL : VA_MIRROR_NONE;
    q.surface_color_standard = standard(kd_space(f));
    // Android's word for a camera's YUV is JFIF: the older colours, in the full range.
    q.output_color_standard = how->yuv ? VAProcColorStandardBT601 : VAProcColorStandardSRGB;
    q.output_background_color = 0xff000000;
    q.input_color_properties.color_range = f->color_range == AVCOL_RANGE_JPEG ? VA_SOURCE_RANGE_FULL
                                                                              : VA_SOURCE_RANGE_REDUCED;
    q.output_color_properties.color_range = VA_SOURCE_RANGE_FULL;
    pthread_mutex_lock(&vm);
    VASurfaceID dst = how->buffer ? window_surface(how->buffer) : how->surface;
    int done = dst == VA_INVALID_ID                     ? -3
               : !can_turn(rotation, how->mirrored)     ? -2
               : run_copier(&q, dst) == VA_STATUS_SUCCESS ? 0
                                                          : -4;
    pthread_mutex_unlock(&vm);
    return done;
}

// 1 if the chip has an encoder (VA-API EncSliceLP or EncSlice) for this mime, else 0.
int kd_chip_can_encode(const char *mime) {
    if (!graphics()) return 0;
    VAProfile p = profile_of(mime);
    if (p == VAProfileNone) return 0;
    VAEntrypoint e[16];
    int n = 0;
    pthread_mutex_lock(&vm);
    if (vaQueryConfigEntrypoints(va, p, e, &n)) n = 0;
    pthread_mutex_unlock(&vm);
    while (n--)
        if (e[n] == VAEntrypointEncSliceLP || e[n] == VAEntrypointEncSlice) return 1;
    return 0;
}

// The chip's display and copier, for the decoder's own use.
VADisplay kd_chip_display(void) {
    return graphics() ? va : NULL;
}

AVBufferRef *kd_chip_device(void) {
    return graphics() ? chip : NULL;
}

void kd_chip_lock(void) {
    pthread_mutex_lock(&vm);
}

void kd_chip_unlock(void) {
    pthread_mutex_unlock(&vm);
}
