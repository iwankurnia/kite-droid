// Loads a library with Android's dlopen and prints what its kd_hello says: load LIBRARY
#include "native/program.h"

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
