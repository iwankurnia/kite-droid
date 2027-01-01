// Starts the desktop's ld.so inside this process, as the kernel starts it in a new one: its file is mapped by
// hand, and its stack holds the arguments, the environment and the auxiliary vector.
#include "bridge_parts.h"

// linux/elf.h, linux/mman.h, linux/sched.h and linux/auxvec.h, only what is used here
struct elf_header {
    unsigned char id[16];
    uint16_t type, machine;
    uint32_t version;
    uint64_t entry, program_headers, section_headers;
    uint32_t flags;
    uint16_t header_size, program_header_size, program_header_count;
};
struct program_header {
    uint32_t type, flags;
    uint64_t offset, address, physical, file_size, memory_size, alignment;
};
enum { PT_LOAD = 1, PF_X = 1, PF_W = 2, PF_R = 4 };
enum { PROT_NONE = 0, PROT_READ = 1, PROT_WRITE = 2, PROT_EXEC = 4 };
enum { MAP_PRIVATE = 2, MAP_FIXED = 0x10, MAP_ANONYMOUS = 0x20, MAP_NORESERVE = 0x4000 };
enum { O_RDONLY = 0, O_CLOEXEC = 02000000 };
enum { AT_PHDR = 3, AT_PHENT, AT_PHNUM, AT_PAGESZ, AT_BASE, AT_FLAGS, AT_ENTRY };
enum { SYS_read = 0, SYS_rt_sigprocmask = 14 };
enum { SIG_SETMASK = 2 };
// CLONE_VM | FS | FILES | SIGHAND | THREAD | SYSVSEM: a thread, but one that Bionic does not know.
enum { A_THREAD = 0x100 | 0x200 | 0x400 | 0x800 | 0x10000 | 0x40000 };

#define PAGE 4096ul
#define DOWN(address) ((address) & ~(PAGE - 1))
#define UP(address) DOWN((address) + PAGE - 1)
// Reserved, not used: only pages that are touched cost memory. Drivers' start-up code is not small.
#define STACK_SIZE (8ul << 20)

struct program {
    uint64_t headers, header_count, entry;
};

static int failed(void *mapped) {
    return mapped == (void *)-1;
}

static int map_part(char *base, const struct program_header *part, int fd) {
    uint64_t start = DOWN(part->address), end = part->address + part->file_size;
    int protection = (part->flags & PF_R ? PROT_READ : 0) | (part->flags & PF_W ? PROT_WRITE : 0) |
                     (part->flags & PF_X ? PROT_EXEC : 0);
    if (failed(mmap(base + start, end - start, protection, MAP_PRIVATE | MAP_FIXED, fd,
                    (long)DOWN(part->offset))))
        return 0;
    uint64_t whole = part->address + part->memory_size;
    if (whole <= end) return 1;
    // What the file does not fill starts as zeros: the rest of its last page, then pages of its own.
    // T82: all of that page, also behind the part's end, where ld.so takes its first memory from.
    uint64_t next = UP(end);
    memset(base + end, 0, next - end);
    return whole <= next || !failed(mmap(base + next, whole - next, protection,
                                         MAP_PRIVATE | MAP_FIXED | MAP_ANONYMOUS, -1, 0));
}

static const char *map_loader(struct program *loader) {
    _Alignas(struct elf_header) char start[PAGE];
    int fd = open(KD_LOADER, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return "the desktop's libraries are not here: " KD_LOADER " cannot be opened";
    long size = syscall(SYS_read, fd, start, sizeof start);
    const struct elf_header *header = (const struct elf_header *)start;
    const struct program_header *parts = (const struct program_header *)(start + header->program_headers);
    int sound = size > (long)sizeof *header && start[0] == 0x7f && start[1] == 'E' && start[2] == 'L' &&
                start[3] == 'F' && header->program_headers + header->program_header_count * sizeof *parts <=
                                       (uint64_t)size;
    uint64_t top = 0;
    for (int i = 0; sound && i < header->program_header_count; i++)
        if (parts[i].type == PT_LOAD && parts[i].address + parts[i].memory_size > top)
            top = parts[i].address + parts[i].memory_size;
    // One piece of address space first, so that the parts keep their distances.
    char *base = top ? mmap(NULL, UP(top), PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0) : (void *)-1;
    sound = !failed(base);
    for (int i = 0; sound && i < header->program_header_count; i++)
        if (parts[i].type == PT_LOAD) sound = map_part(base, &parts[i], fd);
    close(fd);
    if (!sound) return KD_LOADER " cannot be mapped: is it a program loader for x86-64?";
    *loader = (struct program){(uint64_t)base + header->program_headers, header->program_header_count,
                               (uint64_t)base + header->entry};
    return NULL;
}

// The stack of a new program, from its lowest address: argc, the arguments, NULL, the environment, NULL, the
// auxiliary vector. The words it points at are constants or live as long as the process.
static uint64_t *lay_out(uint64_t *stack, const struct program *loader, const char *address) {
    // --inhibit-cache: what is not in /host/lib must be missed, not taken from somewhere else.
    const char *const arguments[] = {"kd_host", "--inhibit-cache", "--library-path", KD_LIBRARIES,
                                     KD_PROGRAM, address};
    static const char *const environment[] = {
        // T23: no second registration for restartable sequences. One arena: each more is memory per app.
        "GLIBC_TUNABLES=glibc.pthread.rseq=0:glibc.malloc.arena_max=1",
        // Where hostlibs.py puts what the libraries look for themselves.
        "__EGL_VENDOR_LIBRARY_DIRS=/host/egl_vendor.d",
        "GBM_BACKENDS_PATH=/host/gbm",
        "LIBGL_DRIVERS_PATH=/host/dri",
        "LIBVA_DRIVERS_PATH=/host/dri",
        // Compiled shaders, for the app's next start: the box keeps this folder in the app's own.
        "MESA_SHADER_CACHE_DIR=/data/mesa",
        "MESA_SHADER_CACHE_MAX_SIZE=64M",
        "PIPEWIRE_CONFIG_DIR=/host/pipewire",
        "PIPEWIRE_MODULE_DIR=/host/pipewire",
        "SPA_PLUGIN_DIR=/host/spa",
    };
    // From the kernel's own vector: the user (11 to 14), the processor (16, 26), the clock (17), AT_SECURE,
    // AT_RANDOM, the kernel's fast functions (33) and the room a signal needs (51).
    static const unsigned char kept[] = {11, 12, 13, 14, 16, 17, 23, 25, 26, 33, 51};
    uint64_t *at = stack;
    *at++ = sizeof arguments / sizeof *arguments;
    for (size_t i = 0; i < sizeof arguments / sizeof *arguments; i++) *at++ = (uint64_t)arguments[i];
    *at++ = 0;
    for (size_t i = 0; i < sizeof environment / sizeof *environment; i++) *at++ = (uint64_t)environment[i];
    *at++ = 0;
    const uint64_t own[][2] = {{AT_PHDR, loader->headers}, {AT_PHENT, sizeof(struct program_header)},
                               {AT_PHNUM, loader->header_count}, {AT_PAGESZ, PAGE}, {AT_BASE, 0},
                               {AT_FLAGS, 0}, {AT_ENTRY, loader->entry}};
    memcpy(at, own, sizeof own);
    at += sizeof own / sizeof *at;
    for (size_t i = 0; i < sizeof kept; i++) {
        *at++ = kept[i];
        *at++ = getauxval(kept[i]);
    }
    *at++ = 0;
    *at++ = 0;
    return at;
}

const char *kd_loader_start(struct kd_shared *shared) {
    if (access(KD_PROGRAM, 1) != 0) return KD_PROGRAM " is not there or cannot be run";
    struct program loader;
    const char *problem = map_loader(&loader);
    if (problem != NULL) return problem;

    char *stack = mmap(NULL, STACK_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE,
                       -1, 0);
    // The lowest page stops a stack that grows too far.
    if (failed(stack) || mprotect(stack, PAGE, PROT_NONE) != 0) return "no memory for the desktop's stack";
    static char address[2 * sizeof shared + 1];
    snprintf(address, sizeof address, "%lx", (unsigned long)shared);
    uint64_t *top = (uint64_t *)(stack + STACK_SIZE - PAGE);
    lay_out(top, &loader, address);

    // The new thread takes over this one's mask. ART replaces sigprocmask with one that leaves some signals
    // out, so the kernel is asked directly.
    unsigned long all = ~0ul, before;
    syscall(SYS_rt_sigprocmask, SIG_SETMASK, &all, &before, sizeof all);
    long thread = kd_start_thread(A_THREAD, top, loader.entry);
    syscall(SYS_rt_sigprocmask, SIG_SETMASK, &before, NULL, sizeof before);
    return thread > 0 ? NULL : "no thread for the desktop's libraries";
}
