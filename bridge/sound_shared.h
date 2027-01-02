// What the two sides of sound say to each other (docs/sound.md): the app's side is sound.c, the desktop's
// speaker.c. The app is not trusted: speaker.c takes each value once and checks it.
#pragma once

#include <stddef.h>
#include <stdint.h>

#define GET(x) __atomic_load_n(&(x), __ATOMIC_SEQ_CST)
#define PUT(x, v) __atomic_store_n(&(x), v, __ATOMIC_SEQ_CST)

// One message is one packet on the app's socket. Only ASK_OPEN and ASK_RECORD are answered, with the shared
// memory. A recording goes the other way round: the desktop's side writes the ring and the app reads it.
enum { ASK_OPEN = 1, ASK_PLAY, ASK_PAUSE, ASK_CLOSE, ASK_RECORD };

struct sound_asked {
    uint32_t what;
    uint32_t stream;  // the app's own number for it, never 0
    int32_t rate, channels, format, frames;  // ASK_OPEN and ASK_RECORD alone
    int32_t talk;                            // ASK_RECORD: for talking to someone, not for keeping
};

struct sound_answer {
    uint32_t stream;
    int32_t error;  // 0, or an errno
};

// The start of the shared memory; the ring of `frames` frames follows at SOUND_RING.
struct sound_shared {
    // Written by the app. Frames are counted from the stream's start and never go back.
    _Alignas(64) int64_t written;
    int64_t skip;  // what comes before this frame is not to be played any more
    int32_t on, ending, waiting;
    float left, right;
    int64_t taken;  // of a recording: the frames the app has read
    // Written by the desktop's side.
    _Alignas(64) int64_t played;
    int64_t mark_frame, mark_ns;  // this frame is heard at this time
    uint32_t seq;                 // odd while the mark is being written
    uint32_t room;                // a futex: changes when something was played
    int32_t gaps, dead, asleep;
    int64_t recorded;  // of a recording: the frames written, never going back
};

#define SOUND_RING 4096

// Android's encodings: 2 s16, 3 u8, 4 float, 21 s24, 22 s32.
static inline int sound_bytes(int channels, int format) {
    return channels * (format == 4 || format == 22 ? 4 : format == 3 ? 1 : format == 21 ? 3 : 2);
}
