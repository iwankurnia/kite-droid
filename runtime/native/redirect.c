// Replaces native calls (redirect.h, docs/redirect.md). Android's side: Bionic only, no glibc.
#include "redirect.h"

#include <stdint.h>

#include "bionic.h"

enum { PROT_READ = 1, PROT_WRITE = 2, PROT_EXEC = 4 };
enum { MAP_PRIVATE = 2, MAP_ANONYMOUS = 0x20 };
enum { PAGE = 4096, JUMP = 5, SLOT = 16 };
// The reach of a 32-bit displacement, less a margin for the length of the jump itself.
enum { REACH = 0x7fff0000 };

// elf.h, 64-bit: only what is read.
typedef struct {
    uint32_t type, flags;
    uint64_t offset, vaddr, paddr, filesz, memsz, align;
} Phdr;
typedef struct {
    int64_t tag;
    uint64_t value;
} Dyn;
typedef struct {
    uint32_t name;
    uint8_t info, other;
    uint16_t section;
    uint64_t value, size;
} Sym;
enum { PT_DYNAMIC = 2, DT_HASH = 4, DT_STRTAB = 5, DT_SYMTAB = 6, DT_GNU_HASH = 0x6ffffef5 };
enum { STT_FUNC = 2, STT_GNU_IFUNC = 10 };

struct library {
    const char *wanted;
    unsigned long bias;
    const Dyn *dynamic;
    int found;
};

static int ends_with_name(const char *path, const char *name) {
    size_t have = strlen(path), need = strlen(name);
    if (have < need || strcmp(path + have - need, name) != 0) {
        return 0;
    }
    return have == need || path[have - need - 1] == '/';
}

static int look_for(struct dl_phdr_info *info, size_t size, void *given) {
    (void)size;
    struct library *library = given;
    if (!info->dlpi_name || !ends_with_name(info->dlpi_name, library->wanted)) {
        return 0;
    }
    const Phdr *headers = info->dlpi_phdr;
    for (unsigned i = 0; i < info->dlpi_phnum; i++) {
        if (headers[i].type == PT_DYNAMIC) {
            library->bias = info->dlpi_addr;
            library->dynamic = (const Dyn *)(info->dlpi_addr + headers[i].vaddr);
            library->found = 1;
            return 1;
        }
    }
    return 0;
}

struct symbols {
    const Sym *table;
    const char *names;
    size_t count;
    unsigned long bias;
};

// How many symbols there are: the tables do not say directly. DT_HASH has the number; GNU's hash is walked to
// the last chain (lib/gnu-hash: the chain of a bucket ends at an odd hash).
static size_t count_symbols(const uint32_t *classic, const uint32_t *gnu) {
    if (classic) {
        return classic[1];
    }
    uint32_t buckets = gnu[0], first = gnu[1], words = gnu[2];
    const uint32_t *bucket = gnu + 4 + (size_t)words * 2;  // 64-bit bloom words
    const uint32_t *chain = bucket + buckets;
    uint32_t last = 0;
    for (uint32_t i = 0; i < buckets; i++) {
        if (bucket[i] > last) {
            last = bucket[i];
        }
    }
    if (last < first) {
        return first;
    }
    while (!(chain[last - first] & 1)) {
        last++;
    }
    return (size_t)last + 1;
}

static int read_symbols(const struct library *library, struct symbols *out) {
    const uint32_t *classic = NULL, *gnu = NULL;
    out->table = NULL;
    out->names = NULL;
    out->bias = library->bias;
    // Bionic leaves these addresses as the file has them: the load bias is ours to add.
    for (const Dyn *entry = library->dynamic; entry->tag; entry++) {
        const void *at = (const void *)(library->bias + entry->value);
        if (entry->tag == DT_SYMTAB) {
            out->table = at;
        } else if (entry->tag == DT_STRTAB) {
            out->names = at;
        } else if (entry->tag == DT_HASH) {
            classic = at;
        } else if (entry->tag == DT_GNU_HASH) {
            gnu = at;
        }
    }
    if (!out->table || !out->names || (!classic && !gnu)) {
        return -1;
    }
    out->count = count_symbols(classic, gnu);
    return 0;
}

static const Sym *defined(const struct symbols *symbols, size_t i) {
    const Sym *one = &symbols->table[i];
    return one->section != 0 ? one : NULL;
}

// The reason a request was refused, for the caller to show.
#define say(why, size, ...)              \
    do {                                 \
        if (size) {                      \
            snprintf(why, size, __VA_ARGS__); \
        }                                \
    } while (0)

struct job {
    const Sym *symbol;
    uint8_t *at;
};

// Is `name` one function that a jump may be laid over? Fills in `job`.
static int check(const struct symbols *symbols, const struct kd_replacement *one, struct job *job, char *why,
                 size_t size) {
    const Sym *found = NULL;
    for (size_t i = 0; i < symbols->count; i++) {
        const Sym *symbol = defined(symbols, i);
        if (symbol && strcmp(symbols->names + symbol->name, one->name) == 0) {
            found = symbol;
            break;
        }
    }
    if (!found) {
        say(why, size, "%s: the library does not export it", one->name);
        return -1;
    }
    int type = found->info & 15;
    if (type != STT_FUNC && type != STT_GNU_IFUNC) {
        say(why, size, "%s: it is not a function", one->name);
        return -1;
    }
    if (found->size < JUMP) {
        say(why, size, "%s: it is only %lu bytes long, the jump needs 5", one->name,
            (unsigned long)found->size);
        return -1;
    }
    for (size_t i = 0; i < symbols->count; i++) {
        const Sym *other = defined(symbols, i);
        if (other && other->value > found->value && other->value < found->value + JUMP) {
            say(why, size, "%s: %lu bytes in, another symbol starts: %s", one->name,
                (unsigned long)(other->value - found->value), symbols->names + other->name);
            return -1;
        }
    }
    job->symbol = found;
    job->at = (uint8_t *)(symbols->bias + found->value);
    return 0;
}

// Room for one 16-byte slot each, within reach of every jump: the kernel places a hint where it can.
static uint8_t *find_island(uintptr_t low, uintptr_t high, size_t bytes) {
    size_t length = (bytes + PAGE - 1) & ~(size_t)(PAGE - 1);
    for (uintptr_t step = 1; step <= 64; step++) {
        uintptr_t hints[2] = {(high + (step << 22)) & ~(uintptr_t)(PAGE - 1),
                              low > (step << 22) ? (low - (step << 22)) & ~(uintptr_t)(PAGE - 1) : 0};
        for (int side = 0; side < 2; side++) {
            if (!hints[side]) {
                continue;
            }
            void *got = mmap((void *)hints[side], length, PROT_READ | PROT_WRITE,
                             MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (got == (void *)-1L) {
                continue;
            }
            uintptr_t start = (uintptr_t)got, end = start + length;
            if (end > low && start < high) {
                munmap(got, length);
                continue;
            }
            if ((start > high ? start + length - low : high - start) < REACH) {
                return got;
            }
            munmap(got, length);
        }
    }
    return NULL;
}

// A jump through 8 bytes that follow it: ff 25 00 00 00 00 <address>.
static void write_slot(uint8_t *slot, void *function) {
    static const uint8_t jump[6] = {0xff, 0x25, 0, 0, 0, 0};
    memcpy(slot, jump, sizeof jump);
    memcpy(slot + sizeof jump, &function, sizeof function);
}

KD_EXPORT int kd_redirect_library(const char *library, const struct kd_replacement *table, size_t count,
                                  char *why, size_t size) {
    if (size) {
        why[0] = 0;
    }
    struct library found = {library, 0, NULL, 0};
    dl_iterate_phdr(look_for, &found);
    struct symbols symbols;
    if (!found.found || read_symbols(&found, &symbols) != 0) {
        say(why, size, "%s: not loaded, or without a symbol table", library);
        return -1;
    }
    struct job jobs[64];
    if (count > sizeof jobs / sizeof jobs[0]) {
        say(why, size, "%s: more than 64 functions at once", library);
        return -1;
    }
    uintptr_t low = (uintptr_t)-1, high = 0;
    for (size_t i = 0; i < count; i++) {
        if (check(&symbols, &table[i], &jobs[i], why, size) != 0) {
            return -1;
        }
        for (size_t before = 0; before < i; before++) {
            if (jobs[before].at == jobs[i].at) {
                say(why, size, "%s: replaced twice (also as %s)", table[i].name, table[before].name);
                return -1;
            }
        }
        low = (uintptr_t)jobs[i].at < low ? (uintptr_t)jobs[i].at : low;
        high = (uintptr_t)jobs[i].at + JUMP > high ? (uintptr_t)jobs[i].at + JUMP : high;
    }
    uint8_t *island = find_island(low, high, count * SLOT);
    if (!island) {
        say(why, size, "%s: no room for its jumps within 2 GB", library);
        return -1;
    }
    for (size_t i = 0; i < count; i++) {
        write_slot(island + i * SLOT, table[i].function);
    }
    // Written, then made runnable: never both.
    size_t length = (count * SLOT + PAGE - 1) & ~(size_t)(PAGE - 1);
    if (mprotect(island, length, PROT_READ | PROT_EXEC) != 0) {
        say(why, size, "%s: could not make its jumps runnable", library);
        munmap(island, length);
        return -1;
    }
    for (size_t i = 0; i < count; i++) {
        uintptr_t at = (uintptr_t)jobs[i].at, first = at & ~(uintptr_t)(PAGE - 1);
        size_t span = ((at + JUMP - 1) & ~(uintptr_t)(PAGE - 1)) + PAGE - first;
        int32_t distance = (int32_t)((intptr_t)(island + i * SLOT) - (intptr_t)(at + JUMP));
        uint8_t code[JUMP] = {0xe9};
        memcpy(code + 1, &distance, sizeof distance);
        if (mprotect((void *)first, span, PROT_READ | PROT_WRITE) != 0) {
            say(why, size, "%s: its code cannot be written (already changed: %lu)", table[i].name,
                (unsigned long)i);
            return -1;
        }
        memcpy((void *)at, code, JUMP);
        mprotect((void *)first, span, PROT_READ | PROT_EXEC);
    }
    return 0;
}

static int no_maker_tags(void) { return 0; }

// Every CameraMetadata that Android makes, two for each of a camera's pictures, asks a phone's camera service
// for the maker's own settings, and complains that there is no such service (docs/camera.md).
KD_EXPORT int Java_org_kitedroid_nativecalls_Replace_cameraTags(void *env, void *self) {
    static const struct kd_replacement table[] = {
        {"_ZN7android24VendorTagDescriptorCache24initializeVendorTagCacheEv", no_maker_tags},
        {"_ZN7android24VendorTagDescriptorCache26updateGlobalVendorTagCacheEv", no_maker_tags},
    };
    (void)env, (void)self;
    char reason[256];
    int problem = kd_redirect_library("libcamera_client.so", table, 2, reason, sizeof reason);
    if (problem) dprintf(2, "kite-droid: libcamera_client.so stays as it is: %s\n", reason);
    return problem;
}

// Android's jni.h: JNINativeInterface's RegisterNatives is at index 215 (four reserved entries come first),
// ExceptionClear at 17.
struct native_method {
    const char *name;
    const char *signature;
    void *function;
};
enum { REGISTER_NATIVES = 215, EXCEPTION_CLEAR = 17 };

// One method at a time: the table is made from the jar we compile against, which is an older Android 17
// than the image (T73), so a method the image no longer has must not keep the rest from being replaced.
// 0 when at least one was replaced, -1 when none was.
KD_EXPORT int kd_redirect_natives(void **env, void *target, const struct kd_native *table, int count) {
    void **functions = *env;
    int (*register_natives)(void *, void *, const struct native_method *, int) = functions[REGISTER_NATIVES];
    void (*clear)(void *) = functions[EXCEPTION_CLEAR];
    int replaced = 0;
    for (int i = 0; i < count; i++) {
        if (register_natives(env, target, (const struct native_method *)&table[i], 1) == 0) {
            replaced++;
        } else {
            clear(env);
        }
    }
    return replaced > 0 ? 0 : -1;
}
