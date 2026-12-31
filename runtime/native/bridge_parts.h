// Between the files of the bridge itself. docs/bridge.md explains the whole.
#pragma once

#include "../../bridge/shared.h"
#include "bionic.h"

#define KD_LOADER "/host/lib/ld-linux-x86-64.so.2"
#define KD_LIBRARIES "/host/lib"
#define KD_PROGRAM "/host/kd_host"

// bridge_loader.c: starts the desktop's ld.so on a new thread. Gives NULL, or what went wrong.
const char *kd_loader_start(struct kd_shared *shared);

// bridge_signals.c: from now on a handler that interrupts a call finds its own thread's data.
// Gives NULL, or what went wrong. Once per process.
const char *kd_signals_start(void);

// bridge.c: every partner there is, the newest first. Only grows, so that a signal handler can walk it.
extern struct kd_partner *kd_partners;

// bridge_call.S. The assembly's own calling conventions are described there.
void kd_bridge_call(void);
void kd_signal_restorer(void);
// Starts a thread that jumps to entry with this stack pointer. Gives its number, or minus the error.
long kd_start_thread(long flags, void *stack, uint64_t entry);
