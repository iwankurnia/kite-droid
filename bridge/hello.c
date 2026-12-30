// Shows that the desktop's side builds and loads: a greeting that says which glibc it runs on.
#include <gnu/libc-version.h>
#include <stddef.h>
#include <stdio.h>

// Writes the greeting into out, cut to fit. Returns the greeting's whole length.
__attribute__((visibility("default"))) int kd_hello(char *out, size_t size) {
    return snprintf(out, size, "hello from glibc %s", gnu_get_libc_version());
}
