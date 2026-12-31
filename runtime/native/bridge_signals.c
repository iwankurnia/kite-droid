// Signal handlers find their own thread's data, also when they interrupt a call to the desktop's libraries
// (docs/bridge.md, "Signals").
//
// Every handler is started by start_handler, which puts the thread register right. To get there, Bionic's own
// sigaction is replaced by ours. Preloading one is not enough: ART's libsigchain takes Bionic's.
#include "bridge_parts.h"

#define SIGNALS 65  // 1 to 64
#define SIG_IGN_VALUE 1ul
enum { SYS_rt_sigaction = 13 };
enum { SA_RESTORER = 0x04000000 };
enum { PROT_READ = 1, PROT_WRITE = 2, PROT_EXEC = 4 };
#define PAGE 4096ul

// asm/signal.h: the kernel's own layout
struct kernel_action {
    uint64_t handler, flags, restorer, mask;
};

// The real handler of each signal. Any thread may change one, and a signal may read it at any moment.
static uint64_t handlers[SIGNALS];

static void start_handler(int signal, void *info, void *context) {
    uint64_t interrupted = __builtin_ia32_rdfsbase64();
    struct kd_partner *partner = __atomic_load_n(&kd_partners, __ATOMIC_ACQUIRE);
    while (partner != NULL && partner->glibc_fs != interrupted) partner = partner->next;
    // Nothing before this line may use the thread's data, errno for one.
    if (partner != NULL) __builtin_ia32_wrfsbase64(partner->android_fs);
    uint64_t handler = __atomic_load_n(&handlers[signal], __ATOMIC_ACQUIRE);
    // On x86-64 the kernel gives all three arguments to every handler, SA_SIGINFO or not.
    ((void (*)(int, void *, void *))handler)(signal, info, context);
    // The kernel does not put the register back by itself.
    if (partner != NULL) __builtin_ia32_wrfsbase64(interrupted);
}

static int is_function(uint64_t handler) {
    return handler > SIG_IGN_VALUE;  // SIG_DFL is 0
}

// In Bionic's place. As that, it may be called from a signal handler: no lock.
static int our_sigaction(int signal, const struct sigaction *wanted, struct sigaction *before) {
    struct kernel_action set, old = {0};
    int known = signal > 0 && signal < SIGNALS;  // the kernel refuses any other
    uint64_t handler_before = known ? __atomic_load_n(&handlers[signal], __ATOMIC_ACQUIRE) : 0;
    if (wanted != NULL) {
        set.handler = (uint64_t)wanted->sa_handler;
        set.flags = (uint64_t)(long)wanted->sa_flags;
        set.restorer = (uint64_t)wanted->sa_restorer;
        set.mask = wanted->sa_mask;
        if (!(set.flags & SA_RESTORER)) {
            set.flags |= SA_RESTORER;
            set.restorer = (uint64_t)kd_signal_restorer;
        }
        if (is_function(set.handler) && known) {
            // First the table: the signal may come as soon as the kernel knows.
            __atomic_store_n(&handlers[signal], set.handler, __ATOMIC_RELEASE);
            set.handler = (uint64_t)start_handler;
        }
    }
    // Bionic's syscall sets errno.
    if (syscall(SYS_rt_sigaction, signal, wanted ? &set : NULL, &old, sizeof set.mask) != 0) {
        if (wanted != NULL && known)
            __atomic_store_n(&handlers[signal], handler_before, __ATOMIC_RELEASE);
        return -1;
    }
    if (before != NULL) {
        // Callers keep it to call it themselves or to put it back, so they get the real one.
        before->sa_handler =
            (void (*)(int))(old.handler == (uint64_t)start_handler ? handler_before : old.handler);
        before->sa_flags = (int)old.flags;
        before->sa_restorer = (void (*)(void))old.restorer;
        before->sa_mask = old.mask;
    }
    return 0;
}

// Puts `jmp *(address after it)` at the start of a function. 14 bytes, so only for one that is known to be
// longer than that (T20): Bionic's sigaction is some 200.
KD_EXPORT int kd_redirect(void *function, void *to) {
    struct __attribute__((packed)) {
        unsigned char jump[6];
        void *to;
    } code = {{0xff, 0x25, 0, 0, 0, 0}, to};
    uint64_t first = (uint64_t)function & ~(PAGE - 1);
    size_t size = (((uint64_t)function + sizeof code - 1) & ~(PAGE - 1)) + PAGE - first;
    if (mprotect((void *)first, size, PROT_READ | PROT_WRITE | PROT_EXEC) != 0) return 0;
    // A thread that comes by meanwhile must not run half of it: a short jump onto itself holds it at the
    // start until the last write. One already past the first two bytes would be hit; it is a few
    // instructions of a function that is called a few times in a process's life.
    __atomic_store_n((uint16_t *)function, 0xfeeb, __ATOMIC_SEQ_CST);
    memcpy((char *)function + 2, (char *)&code + 2, sizeof code - 2);
    __atomic_store_n((uint16_t *)function, *(uint16_t *)&code, __ATOMIC_SEQ_CST);
    return mprotect((void *)first, size, PROT_READ | PROT_EXEC) == 0;
}

const char *kd_signals_start(void) {
    // Not &sigaction, which in an app is ART's: Bionic's is the one that comes after everything else.
    void *bionic = dlopen("libc.so", RTLD_NOW);
    void *function = bionic ? dlsym(bionic, "sigaction") : NULL;
    // Bionic has it under two names for one place. Were that to change, one of them would escape us.
    if (function == NULL || dlsym(bionic, "sigaction64") != function)
        return "Bionic's sigaction is not as we know it";
    if (!kd_redirect(function, our_sigaction)) return "Bionic's sigaction cannot be redirected";

    // The handlers that are there already. A signal that another thread changes just now is ours already.
    for (int signal = 1; signal < SIGNALS; signal++) {
        struct kernel_action present;
        uint64_t none = 0;
        if (syscall(SYS_rt_sigaction, signal, NULL, &present, sizeof present.mask) != 0) continue;
        if (!is_function(present.handler) || present.handler == (uint64_t)start_handler) continue;
        if (!__atomic_compare_exchange_n(&handlers[signal], &none, present.handler, 0, __ATOMIC_ACQ_REL,
                                         __ATOMIC_ACQUIRE))
            continue;
        present.handler = (uint64_t)start_handler;
        syscall(SYS_rt_sigaction, signal, &present, NULL, sizeof present.mask);
    }
    return NULL;
}
