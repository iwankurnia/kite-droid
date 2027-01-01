// The desktop's media side: decoders on the chip (VA-API) or the processor (FFmpeg and dav1d), pictures into
// Android's buffers and byte buffers, sound as the app wants it (docs/media.md). Android's side: codec.c.
#pragma once

#include <stdint.h>

// kd_media_chip: 1 if the graphics chip can decode this mime (VA-API VLD entrypoint), else 0.
int kd_media_chip(const char *mime);
// kd_media_profiles: the chip's profiles for this mime (VA-API profile numbers), into out; returns count.
int kd_media_profiles(const char *mime, int *out, int most);
// kd_media_limits: what the chip says it can do for this mime: out[0] = max width, out[1] = max height,
// out[2] = max macroblocks a second (0 if it does not say). Returns 1 if the chip said anything.
int kd_media_limits(const char *mime, int64_t *out);
// kd_media_codecs: the mimes we can decode, separated by spaces; returns the length.
int kd_media_codecs(char *out, int size);

// kd_media_open: a decoder for mime. opts[0] = extra data, opts[1] = its size, opts[2] = width or sample
// rate, opts[3] = height or channels, opts[4] = use the chip (1) or not (0), opts[5] = sound format
// (2 = 16 bit, 4 = float). NULL if there is no decoder: why says why.
void *kd_media_open(const char *mime, const int64_t *opts, char *why, int size);
void kd_media_close(void *dec);
int kd_media_start(void *dec);
int kd_media_flush(void *dec);
// kd_media_send: 0 taken, -11 try again, -5 broken, -12 no memory. end: this is the last one.
int kd_media_send(void *dec, const void *data, int size, int64_t pts_us, int end);
// kd_media_get: info[0] = 0 a frame, 1 nothing yet, 2 the end, 3 broken; info[1] = time, info[2] = width
// or rate, info[3] = height or channels, info[4] = samples, info[5] = full range, info[6] = colours,
// info[7] = transfer, info[8] = on the chip, info[9] = key frame. NULL when there is no frame.
void *kd_media_get(void *dec, int64_t *info);
void kd_media_free_frame(void *dec, void *frame);
// kd_media_sound: the sound as interleaved 16 bit or float; returns the bytes written.
int kd_media_sound(void *dec, void *frame, void *out, int room);
// kd_media_copy: the picture as NV12 (kind 0) or RGBA (kind 1) of w x h; 0 if done.
int kd_media_copy(void *dec, void *frame, void *out, int w, int h, int kind);
// kd_media_show: the picture into a window's buffer without a copy on the chip. b = {id low, id high, file,
// width, height, bytes a line, kind, size low, size high, modifier low, modifier high, plain}. 0 if done.
int kd_media_show(void *dec, void *frame, const int64_t *b);
int64_t kd_media_shown(void *dec, int chip);
