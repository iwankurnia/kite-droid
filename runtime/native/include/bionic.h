// The few functions of Bionic, Android's C library, that we use. They are declared by hand: glibc's headers
// must never reach Android's side. Each group names the Bionic header it comes from (platform/bionic,
// libc/include).
#pragma once

#include <stddef.h>  // GCC's own

// Makes a function visible outside its library; everything else stays hidden.
#define KD_EXPORT __attribute__((visibility("default")))

// string.h. GCC calls these unasked (copying a large structure becomes a memcpy), so they always come from
// Bionic: never write a function of our own under one of these names.
void *memcpy(void *to, const void *from, size_t count);
void *memmove(void *to, const void *from, size_t count);
void *memset(void *at, int value, size_t count);
size_t strlen(const char *text);

// stdio.h
int printf(const char *format, ...) __attribute__((format(printf, 1, 2)));

// dlfcn.h, with the values of the 64-bit libraries. These are in libdl.so.
#define RTLD_NOW 2
void *dlopen(const char *file, int mode);
void *dlsym(void *library, const char *name);
char *dlerror(void);

// What a program's first instructions call (libc/bionic/libc_init_common.h): sets the library up, calls main
// and leaves with what it returns. raw_args is the stack as the kernel left it. The counts are read only in
// statically linked programs; a dynamically linked one has just fini_array looked at.
typedef struct {
    void (**preinit_array)(void);
    void (**init_array)(void);
    void (**fini_array)(void);
    size_t preinit_array_count;
    size_t init_array_count;
    size_t fini_array_count;
} structors_array_t;

_Noreturn void __libc_init(void *raw_args, void *unused, int (*main)(int, char **, char **),
                           const structors_array_t *structors);
