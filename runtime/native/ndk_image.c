// Android's own libmediandk.so, reached by its path: AImageReader and the rest of the library that we do not
// answer ourselves (docs/media.md, M5.5). Our library carries the soname libmediandk.so, so an app's link to
// libmediandk finds ours first; the functions that are not ours jump through the table made by
// tools/ndk_calls.py (ndk_forward.S), which this file fills from Android's real library when it loads.
#include "bionic.h"

extern void *kd_forward_slots[];
extern const char *const kd_forward_names[];
extern const unsigned kd_forward_count;

// A function that is not there answers 0, not a crash.
void kd_forward_missing(void) {}

__attribute__((constructor)) static void find_android(void) {
    void *library = dlopen("/system/lib64/libmediandk.so", RTLD_NOW);
    if (!library) return;
    for (unsigned i = 0; i < kd_forward_count; i++) {
        void *function = dlsym(library, kd_forward_names[i]);
        if (function) kd_forward_slots[i] = function;
    }
}
