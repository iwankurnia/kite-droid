// The library that Android's libEGL loads as the driver. It holds one function, by the name libEGL looks for,
// and must be a library of its own: libkd_graphics.so is loaded before Android's libraries, and with this
// function in it every app would get the driver's eglGetProcAddress in place of libEGL's.
#include "bionic.h"

void *kd_graphics_find(const char *name);

KD_EXPORT void *eglGetProcAddress(const char *name) {
    return kd_graphics_find(name);
}
