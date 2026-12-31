// A stand-in for the kernel's binder driver, inside one process. Android's native libraries end a process
// at once without a driver (T7), so they find one here: it opens, tells its version and lets threads wait
// for work. Nobody is at the other end. A call to another process is answered at once with "that process
// is gone"; the list of services is there, and empty. Our own services answer in Java before a call gets
// here.
//
// The library is preloaded (LD_PRELOAD), so its open, access and ioctl are found before Bionic's. That is
// before anything else is set up: nothing here may use malloc, thread-local data of its own, or a
// constructor.
//
// It keeps no state. The "driver" is a sealed, empty memfd, and is known again by its seals: a number that
// was closed and given to another file is never mistaken for it, and a forked process needs no care.
//
// It also vouches for the file with Android's settings (T56). Bionic takes that file only from user 0; in the
// box the person outside is number 10100, no other number is mapped, and so no file belongs to user 0.
#include <stdarg.h>
#include <stdint.h>

#include "bionic.h"
#include "binder_protocol.h"

// asm/unistd_64.h, asm-generic/fcntl.h, linux/fcntl.h and linux/memfd.h
enum { SYS_FSTAT = 5, SYS_IOCTL = 16, SYS_OPENAT = 257, SYS_NEWFSTATAT = 262 };
enum { SYS_FACCESSAT = 269, SYS_FACCESSAT2 = 439 };
enum { CREATE = 0100, TEMPORARY = 020000000, CLOSE_ON_EXEC = 02000000 };
enum { ALLOW_SEALING = 2 };
enum { ADD_SEALS = 1033, GET_SEALS = 1034 };
enum { ALL_SEALS = 0xf };  // no more seals, no shrinking, no growing, no writing

static int failed(int why) {
    errno = why;
    return -1;
}

// The exact names: /dev/binderfs/features/... must be missing, for no feature is there.
static int is_driver(const char *path) {
    return path && (strcmp(path, "/dev/binder") == 0 || strcmp(path, "/dev/hwbinder") == 0 ||
                    strcmp(path, "/dev/vndbinder") == 0);
}

static int is_open_driver(int fd) {
    // More seals than ours are possible: a kernel may be set to add "never executable" to every memfd.
    int seals = fcntl(fd, GET_SEALS);
    return seals >= 0 && (seals & ALL_SEALS) == ALL_SEALS;
}

static int open_driver(int flags) {
    // The library maps the file for the driver to put calls in; none ever comes, so it may stay empty.
    int fd = memfd_create("kite-droid binder", ALLOW_SEALING | (flags & CLOSE_ON_EXEC ? 1 : 0));
    if (fd >= 0 && fcntl(fd, ADD_SEALS, ALL_SEALS) < 0) {
        int why = errno;
        close(fd);
        return failed(why);
    }
    return fd;
}

// syscall() is Bionic's, so a failure comes back as -1 with errno, as from the real functions.
static int open_any(int folder, const char *path, int flags, unsigned mode) {
    return is_driver(path) ? open_driver(flags) : (int)syscall(SYS_OPENAT, folder, path, flags, mode);
}

// The mode is there only when a file may be made.
#define MODE_AFTER(flags)                                                      \
    ({                                                                         \
        unsigned mode_ = 0;                                                    \
        if ((flags) & (CREATE | TEMPORARY)) {                                  \
            va_list more_;                                                     \
            va_start(more_, flags);                                            \
            mode_ = va_arg(more_, unsigned);                                   \
            va_end(more_);                                                     \
        }                                                                      \
        mode_;                                                                 \
    })

// asm/stat.h, for x86-64
struct file_status {
    uint64_t device, number, links;
    uint32_t mode, user, group, unused;
    uint64_t special;
    int64_t size;
    uint64_t rest[11];
};
_Static_assert(sizeof(struct file_status) == 144, "as the kernel writes it");

enum { REGULAR_READ_ONLY = 0100444 };

static int is_property_file(const struct file_status *file) {
    // Everything opened comes by here: only a file that nobody may write is worth a second question.
    struct file_status properties;
    return file->mode == REGULAR_READ_ONLY && (file->user || file->group) &&
           syscall(SYS_NEWFSTATAT, AT_FDCWD, "/dev/__properties__", &properties, 0) == 0 &&
           file->device == properties.device && file->number == properties.number;
}

// Changes what Bionic sees in this process and nothing else. That nobody may write the file is still
// Bionic's to check, and the box's to make true: it is shown read-only.
KD_EXPORT int fstat(int fd, void *into) {
    struct file_status *file = into;
    int result = (int)syscall(SYS_FSTAT, fd, file);
    if (result == 0 && is_property_file(file)) {
        file->user = file->group = 0;
    }
    return result;
}

KD_EXPORT int open(const char *path, int flags, ...) {
    return open_any(AT_FDCWD, path, flags, MODE_AFTER(flags));
}

KD_EXPORT int open64(const char *path, int flags, ...) {
    return open_any(AT_FDCWD, path, flags, MODE_AFTER(flags));
}

KD_EXPORT int openat(int folder, const char *path, int flags, ...) {
    return open_any(folder, path, flags, MODE_AFTER(flags));
}

KD_EXPORT int openat64(int folder, const char *path, int flags, ...) {
    return open_any(folder, path, flags, MODE_AFTER(flags));
}

// What the compiler calls in place of open and openat where no mode is given.
KD_EXPORT int __open_2(const char *path, int flags) {
    return open_any(AT_FDCWD, path, flags, 0);
}

KD_EXPORT int __openat_2(int folder, const char *path, int flags) {
    return open_any(folder, path, flags, 0);
}

// Android looks whether the driver is there before it opens it; if not, it waits for it for ever.
KD_EXPORT int access(const char *path, int wanted) {
    return is_driver(path) ? 0 : (int)syscall(SYS_FACCESSAT, AT_FDCWD, path, wanted);
}

KD_EXPORT int faccessat(int folder, const char *path, int wanted, int flags) {
    if (is_driver(path)) {
        return 0;
    }
    // Only the newer call takes flags; a sandbox may refuse it, so it is used only for them.
    return flags ? (int)syscall(SYS_FACCESSAT2, folder, path, wanted, flags)
                 : (int)syscall(SYS_FACCESSAT, folder, path, wanted);
}

enum call { NO_CALL, ONE_WAY, TO_SERVICE_MANAGER, TO_THE_DEAD };

// Goes through the commands in the write buffer. Gives the call among them, or -1 for what the real driver
// refuses too, or what could only follow a call that we never deliver.
static int read_commands(struct binder_write_read *exchange) {
    const char *buffer = (const char *)exchange->write_buffer;
    int call = NO_CALL;
    while (exchange->write_consumed < exchange->write_size) {
        uint64_t left = exchange->write_size - exchange->write_consumed;
        const char *at = buffer + exchange->write_consumed;
        uint32_t command;
        if (left < sizeof command) {
            return -1;
        }
        memcpy(&command, at, sizeof command);
        uint64_t length = sizeof command + IOC_SIZE(command);
        if (IOC_LETTER(command) != COMMAND_LETTER || (command & 0xff) > COMMAND_LAST || left < length) {
            return -1;
        }
        switch (command) {
            case BC_TRANSACTION:
            case BC_TRANSACTION_SG: {
                struct binder_transaction_data transaction;
                memcpy(&transaction, at + sizeof command, sizeof transaction);
                if (call != NO_CALL) {
                    return -1;  // Android waits for each answer before the next call
                }
                call = transaction.flags & TF_ONE_WAY                     ? ONE_WAY
                       : (uint32_t)transaction.target == SERVICE_MANAGER ? TO_SERVICE_MANAGER
                                                                          : TO_THE_DEAD;
                break;
            }
            case BC_REPLY:
            case BC_REPLY_SG:
            case BC_ACQUIRE_RESULT:
            case BC_ATTEMPT_ACQUIRE:
                return -1;
            default:
                break;  // counting references, entering and leaving the pool: nobody to tell
        }
        exchange->write_consumed += length;
    }
    return call;
}

static int write_read(struct binder_write_read *exchange) {
    int call = read_commands(exchange);
    if (call < 0) {
        return failed(EINVAL);
    }
    uint64_t room = exchange->read_size > exchange->read_consumed
                            ? exchange->read_size - exchange->read_consumed : 0;
    if (room == 0) {
        // A call whose answer nobody waits for would leave a thread waiting for ever: rather say so now.
        return call == NO_CALL ? 0 : failed(EINVAL);
    }
    if (call == NO_CALL) {
        // A thread of the pool waits for work. None will come, so it sleeps for good, at no cost; pause
        // returns only when a signal has been dealt with.
        for (;;) {
            pause();
        }
    }
    struct __attribute__((packed)) {
        uint32_t command;
        struct binder_transaction_data reply;  // only after BR_REPLY
    } answer = {.command = call == ONE_WAY ? BR_TRANSACTION_COMPLETE : BR_DEAD_REPLY};
    uint64_t length = sizeof answer.command;
    if (call == TO_SERVICE_MANAGER) {
        // An empty reply reads as "no error, and no such service" in Java, and as "not found" in C++.
        // Its two buffers need a real address, though nothing is read from them.
        static const uint64_t nothing;
        answer.command = BR_REPLY;
        answer.reply.buffer = answer.reply.offsets = (uint64_t)&nothing;
        length = sizeof answer;
    }
    if (room < length) {
        return failed(EINVAL);
    }
    memcpy((char *)exchange->read_buffer + exchange->read_consumed, &answer, length);
    exchange->read_consumed += length;
    return 0;
}

KD_EXPORT int ioctl(int fd, int request, ...) {
    va_list more;
    va_start(more, request);
    void *argument = va_arg(more, void *);
    va_end(more);
    // Other drivers use the letter too, but not on a sealed memfd.
    if (IOC_LETTER((uint32_t)request) != BINDER_LETTER || !is_open_driver(fd)) {
        // The number goes to the kernel as 32 bits: a set highest bit must not spread.
        return (int)syscall(SYS_IOCTL, fd, (unsigned long)(uint32_t)request, argument);
    }
    switch ((uint32_t)request) {
        case BINDER_WRITE_READ:
            return write_read(argument);
        case BINDER_VERSION:
            *(int32_t *)argument = BINDER_PROTOCOL_VERSION;
            return 0;
        case BINDER_SET_MAX_THREADS:
        case BINDER_ENABLE_ONEWAY_SPAM_DETECTION:
        case BINDER_THREAD_EXIT:
            return 0;
        default:
            return failed(EINVAL);  // as the driver answers what it does not know
    }
}
