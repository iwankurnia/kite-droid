// Shows that Android's side builds and loads: a greeting made with Bionic's functions.
#include "bionic.h"

// Writes the greeting into out, cut to fit. Returns the greeting's whole length.
KD_EXPORT size_t kd_hello(char *out, size_t size) {
    static const char greeting[] = "hello from Android's side";
    size_t length = strlen(greeting);
    if (size > 0) {
        size_t copied = length < size - 1 ? length : size - 1;
        memcpy(out, greeting, copied);
        out[copied] = '\0';
    }
    return length;
}
