// The first instructions of a test program for Android's side: no C runtime is linked, so they are our own.
// The program defines run, which is its main. It has nothing to do before or after that.
#pragma once

#include "bionic.h"

static int run(int argc, char **argv, char **environment);

void start(void *raw_args);
void start(void *raw_args) {
    static const structors_array_t none;
    __libc_init(raw_args, NULL, run, &none);
}

__asm__(".globl _start\n"
        "_start:\n"
        "    mov %rsp, %rdi\n"
        "    and $-16, %rsp\n"
        "    call start\n");
