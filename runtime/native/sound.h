// The app's side of sound: the desktop's libkd_sound.so called through the bridge (docs/sound.md).
#pragma once

#include <stddef.h>

// A stream on the app's PipeWire connection, a descriptor the door gave (PROTOCOL.md, `sound`). NULL and why
// if PipeWire would not take it. `name` and `icon` are what the desktop's volume control shows.
// `format` is Android's encoding: 2 s16, 3 u8, 4 float, 21 s24, 22 s32.
void *kd_audio_open(int connection, const char *name, const char *icon, int rate, int channels, int format,
                    int frames, char *why, size_t size);
// Frames taken, or -1. With `wait`, waits for room while the stream plays.
long kd_audio_write(void *stream, const void *data, long frames, int wait);
void kd_audio_start(void *stream);
void kd_audio_pause(void *stream);
void kd_audio_stop(void *stream);
void kd_audio_flush(void *stream);
void kd_audio_volume(void *stream, float left, float right);
long kd_audio_heard(void *stream);
long kd_audio_written(void *stream);
int kd_audio_gaps(void *stream);
void kd_audio_close(void *stream);
// A recording, from the microphone if the person allows it, else silence. `frames` is the room the desktop
// has ahead of the app; `talk` says that it is for talking to someone.
void *kd_audio_record_open(int connection, int rate, int channels, int format, int frames, int talk,
                           char *why, size_t size);
// Frames read, or -1. With `wait`, waits for them while the recording runs. Start, pause and close as above.
long kd_audio_read(void *stream, void *data, long frames, int wait);
// Why the last open failed, in this process.
const char *kd_audio_problem(void);
// The app's PipeWire connection, a descriptor the door gave (Media.connection() in Java). -1 until it comes.
void kd_audio_connection(int fd);
int kd_audio_connection_fd(void);
// The app's name and icon, as the desktop's volume control shows them.
void kd_audio_identity(const char *name, const char *icon);
const char *kd_audio_name(void);
const char *kd_audio_icon(void);
