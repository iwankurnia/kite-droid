// Crashes on request, with libkd_crash.so preloaded: crash_test null | deep | abort | frames
#include "program.h"

static int *volatile nowhere;

static int deeper(int depth) {
    volatile char room[4096];
    room[0] = (char)depth;
    return depth ? deeper(depth - 1) + room[0] : room[0];
}

// Crashes with a frame pointer into a file that has no bytes: whoever follows it gets a second fault.
static void lose_the_frames(void) {
    int empty = memfd_create("empty", 0);
    char *place = mmap(NULL, 4096, 1 /* read */, 1 /* shared */, empty, 0);
    __asm__ volatile("mov %0, %%rbp\n movl $1, 0" : : "r"(place) : "memory");
}

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    if (argc != 2) {
        return 2;
    }
    if (argv[1][0] == 'n') {
        *nowhere = 1;
    } else if (argv[1][0] == 'd') {
        return deeper(1 << 30);
    } else if (argv[1][0] == 'f') {
        lose_the_frames();
    } else {
        abort();
    }
    return 0;
}
