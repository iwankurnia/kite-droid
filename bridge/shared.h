// What both sides of the bridge share: Android's (runtime/native/bridge.c) and the desktop's (bridge/host.c).
// They are compiled against different C libraries, so there is nothing here but plain numbers and pointers.
// docs/bridge.md explains the whole.
#pragma once

#include <stddef.h>
#include <stdint.h>

// A glibc thread that sleeps for ever and lends its thread register to one Android thread at a time.
// runtime/native/bridge_call.S knows the places of the first five.
struct kd_partner {
    uint64_t glibc_fs;
    uint64_t android_fs;  // 0 while nobody has borrowed it
    uint64_t return_to;   // where the call that is running came from; 0 between calls
    uint32_t mxcsr;       // the caller's control words during a call
    uint16_t x87_control;
    struct kd_partner *next;       // in the list of all of them, which only grows
    struct kd_partner *next_free;  // in the pool
};

_Static_assert(offsetof(struct kd_partner, android_fs) == 8, "bridge_call.S");
_Static_assert(offsetof(struct kd_partner, return_to) == 16, "bridge_call.S");
_Static_assert(offsetof(struct kd_partner, mxcsr) == 24, "bridge_call.S");
_Static_assert(offsetof(struct kd_partner, x87_control) == 28, "bridge_call.S");

enum kd_state { KD_STARTING, KD_READY, KD_FAILED };
enum kd_request { KD_NOTHING_WANTED, KD_PARTNER_WANTED, KD_PARTNER_COMING };

// Written by one side, read by the other. `state` and `request` are futexes.
struct kd_shared {
    int state;
    int request;                 // Android's side asks, under its lock; the desktop's clears it
    struct kd_partner *partner;  // the answer; NULL if no thread could be made
    int64_t partner_offset;      // where a partner thread has its struct kd_partner, from its FS value
    // glibc functions: Android's side calls them through the bridge.
    void *(*find)(const char *library, const char *function, char *why, size_t size);
    void (*let_go)(void);  // the thread that borrowed this partner is ending
    char why[256];         // with KD_FAILED
};
