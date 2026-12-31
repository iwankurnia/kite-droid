/* Says where native code crashed, before the process dies of it. The filter refuses ptrace, so it is told
 * from inside: by a handler that takes no memory and no lock, on the thread's own signal stack (Bionic gives
 * each thread one), so that a stack overflow is told too.
 *
 * Preloaded: installed before ART starts, which keeps our handler for the faults that are not its own (null
 * references that it turns into exceptions stay its own). The words go to what the box prints, where the
 * desktop's side looks for the mark (runtime/java/org/kitedroid/start/Crash.java).
 */
#include <stddef.h>
#include <stdint.h>

#include "bionic.h"

enum { SIGILL = 4, SIGTRAP = 5, SIGABRT = 6, SIGBUS = 7, SIGFPE = 8, SIGSEGV = 11 };
enum { SA_SIGINFO = 4, SA_ONSTACK = 0x08000000 };
enum { SYS_rt_sigaction = 13, SYS_tgkill = 234, SYS_getpid = 39 };
/* sys/ucontext.h, x86_64: the registers lie 40 bytes into the context. */
enum { REGISTERS = 40, RBP = 10, RIP = 16, FAULT_ADDRESS = 16 };
enum { FRAMES = 32, MAPS_AT_MOST = 512 * 1024 };

/* Written only by the first thread that crashes. */
static char maps[MAPS_AT_MOST];
static size_t maps_length;
static int crashing;  // the number of that thread

static void say(const char *text) {
    write(2, text, strlen(text));
}

static void say_number(uint64_t number) {
    char digits[19];
    size_t at = sizeof digits;
    do {
        digits[--at] = "0123456789abcdef"[number & 15];
        number >>= 4;
    } while (number);
    say("0x");
    write(2, digits + at, sizeof digits - at);
}

static uint64_t hex(const char **at) {
    uint64_t number = 0;
    for (;; (*at)++) {
        char c = **at;
        if (c >= '0' && c <= '9') {
            number = number * 16 + (uint64_t)(c - '0');
        } else if (c >= 'a' && c <= 'f') {
            number = number * 16 + (uint64_t)(c - 'a' + 10);
        } else {
            return number;
        }
    }
}

/* The mapping that holds `address`: its line in /proc/self/maps, or NULL. */
static const char *mapping(uint64_t address, uint64_t *start, uint64_t *offset) {
    for (const char *line = maps; line < maps + maps_length;) {
        const char *at = line;
        uint64_t from = hex(&at);
        at++;
        uint64_t to = hex(&at);
        if (address >= from && address < to) {
            // " r-xp 00001000 ..."
            const char *permissions = at + 1;
            at += 6;
            *offset = hex(&at);
            *start = from;
            return permissions[0] == 'r' ? line : NULL;
        }
        while (line < maps + maps_length && *line++ != '\n') {
        }
    }
    return NULL;
}

static void frame(uint64_t pc) {
    uint64_t start, offset;
    const char *line = mapping(pc, &start, &offset);
    say("  at ");
    say_number(pc);
    if (line) {
        const char *end = line;
        while (end < maps + maps_length && *end != '\n') {
            end++;
        }
        const char *name = end;
        while (name > line && name[-1] != ' ') {
            name--;
        }
        if (name < end && (*name == '/' || *name == '[')) {
            say(" ");
            write(2, name, (size_t)(end - name));
            say("+");
            say_number(pc - start + offset);
        }
    }
    say("\n");
}

static const char *name_of(int signal) {
    switch (signal) {
    case SIGILL: return "SIGILL (no such instruction)";
    case SIGTRAP: return "SIGTRAP (a trap)";
    case SIGABRT: return "SIGABRT (the app gave up)";
    case SIGBUS: return "SIGBUS (a bad address)";
    case SIGFPE: return "SIGFPE (a sum that cannot be done)";
    default: return "SIGSEGV (memory that is not the app's)";
    }
}

static void report(int signal, const void *info, const void *context) {
    int file = open("/proc/self/maps", 0);
    if (file >= 0) {
        long got;
        while (maps_length < sizeof maps &&
               (got = read(file, maps + maps_length, sizeof maps - maps_length)) > 0) {
            maps_length += (size_t)got;
        }
        close(file);
    }
    const uint64_t *registers = (const uint64_t *)((const char *)context + REGISTERS);
    say("\nKD-CRASH native\n");
    say(name_of(signal));
    say(" at address ");
    say_number(*(const uint64_t *)((const char *)info + FAULT_ADDRESS));
    say("\n");
    frame(registers[RIP]);
    uint64_t at = registers[RBP];
    for (int i = 0; i < FRAMES; i++) {
        uint64_t start, offset;
        /* Both words must be readable, and each frame higher than the one before. */
        if (at % 8 || !mapping(at, &start, &offset) || !mapping(at + 8, &start, &offset)) {
            break;
        }
        const uint64_t *words = (const uint64_t *)at;
        if (!words[1] || words[0] <= at) {
            break;
        }
        frame(words[1]);
        at = words[0];
    }
}

static void crashed(int signal, void *info, void *context) {
    int first = 0;
    if (__atomic_compare_exchange_n(&crashing, &first, gettid(), 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
        report(signal, info, context);
    } else if (first != gettid()) {
        /* Another thread is telling: its end is the end of this one too. */
        for (;;) {
            poll(NULL, 0, -1);
        }
    }
    /* If it is this thread's second fault, met while telling of the first, nothing more is told. */
    /* The kernel's own way again, past everyone who stands in between, and once more. */
    static const uint64_t usual[4];
    syscall(SYS_rt_sigaction, signal, usual, NULL, sizeof usual[0]);
    syscall(SYS_tgkill, syscall(SYS_getpid), gettid(), signal);
}

__attribute__((constructor)) static void listen_for_crashes(void) {
    static const int signals[] = {SIGILL, SIGTRAP, SIGABRT, SIGBUS, SIGFPE, SIGSEGV};
    struct sigaction action = {0};
    action.sa_flags = SA_SIGINFO | SA_ONSTACK;
    action.sa_handler = (void (*)(int))(void *)crashed;
    for (size_t i = 0; i < sizeof signals / sizeof signals[0]; i++) {
        sigaction(signals[i], &action, NULL);
    }
}
