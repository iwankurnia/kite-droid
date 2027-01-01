// What a resting app gives back. Loaded by start/States.
#include "bionic.h"

int mallopt(int what, int value);  // malloc.h
enum { M_PURGE_ALL = -104 };

// Memory the allocator holds for later, on every thread, goes back to the kernel.
KD_EXPORT void Java_org_kitedroid_start_States_release(void *env, void *cls) {
    (void)env;
    (void)cls;
    mallopt(M_PURGE_ALL, 0);
}
