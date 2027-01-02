// The render thread's clock. With no SurfaceFlinger to ask, HWUI takes a timer of its own
// (HardwareRenderer.nSetIsolatedProcess), and that timer gives each frame the largest number as its
// deadline. HWUI puts the frame a quarter of the way there, decades ahead; its sleep until then overflows to
// none at all, so the thread spins for ever and its animations never run (T93). The two functions that ask
// for a frame are replaced by one that gives a real deadline.
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "graphics.h"

enum { MONOTONIC = 1, NO_VSYNC = -1 };

// RenderThread::frameCallback(vsyncId, frameDeadline, frameTimeNanos, frameInterval).
typedef void frame_callback(void *thread, long vsync, long deadline, long time, long interval);

// Written once, before the render thread starts.
static frame_callback *tell_frame;

// DummyVsyncSource: a table of functions, then its RenderThread. The frame it asks for is put 16 ms from now:
// HWUI draws a quarter of the interval after the frame's time.
static void next_frame(void *const *source) {
    static const long interval = 16000000;
    struct timespec now;
    clock_gettime(MONOTONIC, &now);
    long time = now.tv_sec * 1000000000L + now.tv_nsec + interval - interval / 4;
    tell_frame(source[1], NO_VSYNC, time + interval, time, interval);
}

// An ELF file's program header (bridge_loader.c reads the same of a file it maps).
struct segment {
    uint32_t type, flags;
    uint64_t offset, address, physical, file_size, memory_size, alignment;
};
enum { LOADED = 1, RUNS = 1 };

// The three places, in the order of platform/symbols.py, and what was found of libhwui.
struct hwui {
    uint64_t at[3];
    uint64_t base;
    int found, held;
};

static int find_hwui(struct dl_phdr_info *library, size_t size, void *given) {
    struct hwui *hwui = given;
    (void)size;
    if (strstr(library->dlpi_name, "/libhwui.so") == NULL) return 0;
    const struct segment *segments = library->dlpi_phdr;
    hwui->found = 1;
    hwui->base = library->dlpi_addr;
    for (int place = 0; place < 3; place++)
        for (int index = 0; index < library->dlpi_phnum; index++) {
            const struct segment *one = &segments[index];
            if (one->type == LOADED && (one->flags & RUNS) && hwui->at[place] >= one->address &&
                hwui->at[place] - one->address < one->memory_size) {
                hwui->held++;
                break;
            }
        }
    return 1;
}

// KD_HWUI: "0x...,0x...,0x...", looked up in this Android's libhwui when its parts were prepared.
static int read_places(const char *text, uint64_t *at) {
    for (int place = 0; place < 3; place++) {
        if (text == NULL) return 0;
        char *end;
        long value = strtol(text, &end, 16);
        if (end == text || value <= 0 || *end != (place < 2 ? ',' : 0)) return 0;
        at[place] = (uint64_t)value;
        text = end + 1;
    }
    return 1;
}

const char *kd_frames_start(void) {
    struct hwui hwui = {0};
    if (!read_places(getenv("KD_HWUI"), hwui.at))
        return "KD_HWUI does not say where HWUI's functions are: Android's parts must be prepared again";
    if (!dl_iterate_phdr(find_hwui, &hwui) || !hwui.found) return "libhwui is not loaded";
    // Never a jump into anything but its code.
    if (hwui.held != 3)
        return "KD_HWUI does not fit this Android's libhwui: its parts must be prepared again";
    tell_frame = (frame_callback *)(hwui.base + hwui.at[0]);
    if (!kd_redirect((void *)(hwui.base + hwui.at[1]), next_frame) ||
        !kd_redirect((void *)(hwui.base + hwui.at[2]), next_frame))
        return "HWUI's timer cannot be redirected";
    return NULL;
}
