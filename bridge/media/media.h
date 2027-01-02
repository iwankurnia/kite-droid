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

// The reader: films and music files taken apart (M5.4). Android's side: runtime/native/extractor.c.
// kd_media_in_open: opens a source. kind 0: a path; kind 1: an open file descriptor (fd) from offset, for
// length bytes (0 = to the end). NULL and why on failure.
void *kd_media_in_open(int kind, const char *path, int64_t fd, int64_t offset, int64_t length, char *why,
                       int size);
void kd_media_in_close(void *in);
// kd_media_in_info: out[0] = tracks (pictures attached to a song are not tracks), out[1] = duration in us,
// out[2] = bitrate, out[3] = start time in us. Returns 1 if open.
int kd_media_in_info(void *in, int64_t *out);
// kd_media_in_track: track t's facts. out[0] = kind (1 video, 2 audio, 3 subtitle, 0 other), out[1] = width
// or sample rate, out[2] = height or channels, out[3] = rotation in degrees, out[4] = frame rate in
// thousandths of a frame a second, out[5] = duration in us, out[6] = bitrate, out[7] = codec data size
// (copied into extra, up to extra_size), out[8] = the Vorbis headers' three lengths (id, comment, setup),
// out[9] = Android's PCM encoding for audio/raw. mime is the Android mime type. 0 if done.
int kd_media_in_track(void *in, int t, int64_t *out, char *mime, int mime_size, void *extra, int extra_size);
// kd_media_in_pick: selects (on = 1) or unselects (0) track t.
int kd_media_in_pick(void *in, int t, int on);
// kd_media_in_seek: moves to us. mode 0 = the sync sample before it, 1 = the one after, 2 = the closest.
int kd_media_in_seek(void *in, int64_t us, int mode);
// kd_media_in_next: reads the next sample of the picked tracks. out[0] = track, out[1] = time in us,
// out[2] = size, out[3] = flags (1 = key frame), out[4] = decode time in us. Returns 1 if a sample came, 0
// at the end. H.264 and HEVC samples are given with start codes (Annex B), as Android's decoders want them.
int kd_media_in_next(void *in, int64_t *out);
// kd_media_in_data: the bytes of the sample kd_media_in_next read, into out; returns the size copied.
int kd_media_in_data(void *in, void *out, int size);
// kd_media_in_tag: a tag of the file by its name (title, artist, album, ...), into out; returns its length,
// or -1 if the file has no such tag.
int kd_media_in_tag(void *in, const char *name, char *out, int size);
// kd_media_in_cover: the picture attached to a song: its size (0 if none); its bytes into out if out is not
// NULL, up to size.
int kd_media_in_cover(void *in, void *out, int size);
// kd_media_in_format: the container's name ("mov,mp4,m4a,3gp,3g2,mj2"), into out; returns its length.
int kd_media_in_format(void *in, char *out, int size);

// The encoders (M5.6). Android's side: runtime/native/encode.c, Encoder.java, Muxer.java, Recorder.java.
// kd_media_encode_chip: 1 if the graphics chip can encode this mime (VA-API encode entrypoint), else 0.
int kd_media_encode_chip(const char *mime);
// kd_media_encoders: the mimes we can encode, separated by spaces; returns the length.
int kd_media_encoders(char *out, int size);
// kd_media_enc_open: an encoder for mime. opts[0] = width or sample rate, opts[1] = height or channels,
// opts[2] = bit rate in bits a second (0 = a good default), opts[3] = frame rate (video), opts[4] = use the
// chip (1) or not (0), opts[5] = key frame interval in frames (0 = one second's worth), opts[6] = profile
// (0 = default). NULL if there is no encoder: why says why.
void *kd_media_enc_open(const char *mime, const int64_t *opts, char *why, int size);
void kd_media_enc_close(void *enc);
int kd_media_enc_start(void *enc);
// kd_media_enc_send: sound as interleaved 16 bit samples, or a picture as NV12, at pts_us. end: the last.
// 0 taken, -11 try again, -5 broken, -12 no memory.
int kd_media_enc_send(void *enc, const void *data, int size, int64_t pts_us, int end);
// kd_media_enc_rgba: a picture drawn in plain memory (a Canvas), RGBA, turned into NV12 on the processor.
int kd_media_enc_rgba(void *enc, const void *rgba, int width, int height, int stride, int64_t pts_us);
// kd_media_enc_surface: a picture from a window buffer without a copy, as kd_media_show takes it:
// b = {id low, id high, file, width, height, bytes a line, fourcc, size low, size high, modifier low,
// modifier high, plain}. pts_us: when it is shown. 0 if taken.
int kd_media_enc_surface(void *enc, const int64_t *b, int64_t pts_us);
// kd_media_enc_get: info[0] = 0 a packet, 1 nothing yet, 2 the end, 3 broken; info[1] = time in us,
// info[2] = flags (1 = key frame), info[3] = width or sample rate, info[4] = height or channels.
// The packet's bytes are copied into out (up to room); returns their size, 0 if none.
int kd_media_enc_get(void *enc, int64_t *info, void *out, int room);
// kd_media_enc_extra: the codec data (H.264: SPS and PPS with start codes; AAC: AudioSpecificConfig;
// Opus: OpusHead), into out; returns its size (0 if none yet).
int kd_media_enc_extra(void *enc, void *out, int room);

// The muxer: films and songs written (M5.6). Android's side: runtime/native/encode.c, Muxer.java.
// kd_media_mux_open: a writer for a file descriptor (dup'd here). format 0 = MP4, 1 = WebM, 2 = 3GPP,
// 4 = OGG. NULL and why on failure.
void *kd_media_mux_open(int fd, int format, char *why, int size);
void kd_media_mux_close(void *mux);
// kd_media_mux_track: adds a track. mime is Android's; opts[0] = width or sample rate, opts[1] = height or
// channels, opts[2] = rotation degrees, opts[3] = bit rate. extra is the codec data (csd-0 and csd-1
// joined). Returns the track's number (0, 1, ...), or -1 and why.
int kd_media_mux_track(void *mux, const char *mime, const int64_t *opts, const void *extra, int extra_size,
                       char *why, int size);
int kd_media_mux_start(void *mux, char *why, int size);
// kd_media_mux_write: a sample of track t at pts_us; key: a key frame (video). Its duration is the time to
// the track's next sample. 0 if done.
int kd_media_mux_write(void *mux, int t, const void *data, int size, int64_t pts_us, int key);
int kd_media_mux_stop(void *mux, char *why, int size);

// A camera's pictures, as the helper shares them (M6.2). Android's side: runtime/native/camera.c. What each
// does is said at camera.c; `how` is the part of the picture, its turn and whether it is mirrored.
void *kd_camera_connect(int fd);
void kd_camera_close(void *connection);
int kd_camera_ask(void *connection, int what, int stream, int camera, int width, int height, int rate);
int kd_camera_next(void *connection, int64_t *into);
int kd_camera_draw(void *picture, const int *how, const int64_t *b);
int kd_camera_copy(void *picture, const int *how, void *into, int width, int height, int kind);
int64_t kd_camera_drawn(void *connection, int chip);
void kd_camera_free(void *picture);
