// Replacing Android's native calls with ours (docs/redirect.md). Two kinds:
//  - a Java method that is `native`: RegisterNatives with a function of ours (kd_redirect_natives);
//  - a function a library exports: a 5-byte jump at its start (kd_redirect_library), T20.
//
// Both are done once, before the app's own code runs, while only one thread exists: nothing here takes a
// lock, and a code page is writable for the moments of the write and never runnable at the same time.
#pragma once

#include <stddef.h>

struct kd_replacement {
    const char *name;  // the exported symbol, as in the library's dynamic symbol table
    void *function;    // ours: same arguments, same result
};

// Replaces each named function of `library` (its file name, "libmedia_jni.so", not its path). All or nothing:
// every entry is checked before the first byte is written. 0 when done. -1 when refused, with the reason in
// `why` (at most `size` bytes, ending in 0): the function's name, and what was wrong with it.
//
// Refused: a library that is not loaded, a name it does not export, a function shorter than 5 bytes, another
// symbol starting inside its first 5 bytes, two entries for one function, and no room for the jump table
// within 2 GB.
int kd_redirect_library(const char *library, const struct kd_replacement *table, size_t count, char *why,
                        size_t size);

// One Java native method: its name and JNI signature, and the C function of the same shape that answers it.
struct kd_native {
    const char *name;
    const char *signature;
    void *function;
};

// RegisterNatives on `target` (a jclass), from a table generated at build time from the real class. Each
// method is registered on its own: one the image does not have (T73) is skipped, the rest are replaced. 0
// when at least one was, -1 when none was.
int kd_redirect_natives(void **env, void *target, const struct kd_native *table, int count);
