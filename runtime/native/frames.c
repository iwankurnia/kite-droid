// The render thread's clock. With no SurfaceFlinger to ask, HWUI takes a timer of its own
// (HardwareRenderer.nSetIsolatedProcess), and that timer gives each frame the largest number as its
// deadline. HWUI puts the frame a quarter of the way there, decades ahead; its sleep until then overflows to
// none at all, so the thread spins for ever and its animations never run (T93). The two functions that ask
// for a frame are replaced by one that gives a real deadline.
#include <stdint.h>

#include "bionic.h"
#include "bridge.h"
#include "graphics.h"
#include "hwui_symbols.h"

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

static int find_hwui(struct dl_phdr_info *library, size_t size, void *base) {
    (void)size;
    if (strstr(library->dlpi_name, "/libhwui.so") == NULL) return 0;
    *(uint64_t *)base = library->dlpi_addr;
    return 1;
}

const char *kd_frames_start(void) {
    uint64_t base = 0;
    if (!dl_iterate_phdr(find_hwui, &base)) return "libhwui is not loaded";
    tell_frame = (frame_callback *)(base + HWUI_FRAME_CALLBACK);
    if (!kd_redirect((void *)(base + HWUI_REQUEST_NEXT_VSYNC), next_frame) ||
        !kd_redirect((void *)(base + HWUI_DRAIN_PENDING_EVENTS), next_frame))
        return "HWUI's timer cannot be redirected";
    return NULL;
}
