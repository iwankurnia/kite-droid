// Calls to the desktop's own libraries from Android's threads. How it works, and what must not be done
// with it: docs/bridge.md.
#pragma once

// The glibc function of that name in one of the desktop's libraries ("libEGL.so.1"), as a function that any
// Android thread can call. The first call starts the bridge. NULL if there is none: see kd_bridge_problem.
// Not from a signal handler.
void *kd_bridge_find(const char *library, const char *function);

// The same for a glibc function whose address is known, such as one from eglGetProcAddress.
void *kd_bridge_wrap(void *glibc_function);

// Why the last function that was not to be had was not, in this process. For a message.
const char *kd_bridge_problem(void);
