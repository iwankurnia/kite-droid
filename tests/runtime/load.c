// Loads a library with Android's dlopen and prints what its kd_hello says: load LIBRARY
#include "bionic.h"

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    if (argc < 2) {
        printf("usage: load LIBRARY\n");
        return 2;
    }
    void *library = dlopen(argv[1], RTLD_NOW);
    size_t (*hello)(char *, size_t) = library ? (size_t (*)(char *, size_t))dlsym(library, "kd_hello") : NULL;
    if (hello == NULL) {
        printf("%s\n", dlerror());
        return 1;
    }
    char greeting[64];
    size_t length = hello(greeting, sizeof greeting);
    printf("%zu %s\n", length, greeting);
    return 0;
}

// No C runtime is linked, so the program's first instructions are our own. It has nothing to run before or
// after main, so the lists stay empty.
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
