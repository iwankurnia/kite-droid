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
int strcmp(const char *one, const char *other);
int memcmp(const void *one, const void *other, size_t size);
int strncmp(const char *one, const char *other, size_t count);
char *strstr(const char *text, const char *part);

// errno.h, with the kernel's numbers (asm-generic/errno-base.h)
int *__errno(void);
#define errno (*__errno())
enum { ENOENT = 2, EINVAL = 22, ENOTTY = 25 };

// fcntl.h, unistd.h and sys/mman.h
#define AT_FDCWD (-100)
int open(const char *path, int flags, ...);
int open64(const char *path, int flags, ...);
int openat(int folder, const char *path, int flags, ...);
int openat64(int folder, const char *path, int flags, ...);
int __open_2(const char *path, int flags);
int __openat_2(int folder, const char *path, int flags);
int access(const char *path, int wanted);
int faccessat(int folder, const char *path, int wanted, int flags);
int fcntl(int fd, int command, ...);
int close(int fd);
long read(int fd, void *into, unsigned long length);
long write(int fd, const void *from, unsigned long length);
int memfd_create(const char *name, unsigned flags);
int ftruncate(int fd, long size);
int dup(int fd);
int usleep(unsigned microseconds);
_Noreturn void _exit(int status);
int pause(void);
long syscall(long number, ...);

// sys/prctl.h
int prctl(int option, ...);

// sys/ioctl.h. The number is an int in Bionic, not a long.
int ioctl(int fd, int request, ...);

// stdio.h
int printf(const char *format, ...) __attribute__((format(printf, 1, 2)));
int dprintf(int fd, const char *format, ...) __attribute__((format(printf, 2, 3)));
int snprintf(char *into, size_t size, const char *format, ...) __attribute__((format(printf, 3, 4)));
int fflush(void *stream);  // NULL is every stream

// dlfcn.h, with the values of the 64-bit libraries. These are in libdl.so.
#define RTLD_NOW 2
#define RTLD_DEFAULT ((void *)0)
#define RTLD_NEXT ((void *)-1L)
void *dlopen(const char *file, int mode);
void *dlsym(void *library, const char *name);

// The first four fields only (Bionic's struct goes on after them).
struct dl_phdr_info {
    unsigned long dlpi_addr;
    const char *dlpi_name;
    const void *dlpi_phdr;
    unsigned short dlpi_phnum;
};
int dl_iterate_phdr(int (*each)(struct dl_phdr_info *library, size_t size, void *given), void *given);
char *dlerror(void);

// stdlib.h
_Noreturn void abort(void);
int atoi(const char *text);
void *calloc(size_t count, size_t size);
void *malloc(size_t size);
void *realloc(void *at, size_t size);
void free(void *at);
char *getenv(const char *name);
long strtol(const char *text, char **end, int base);

// sys/auxv.h, with the kernel's numbers (linux/auxvec.h)
unsigned long getauxval(unsigned long kind);

// sys/mman.h. MAP_FAILED is (void *)-1.
void *mmap(void *at, size_t size, int protection, int flags, int fd, long offset);
int munmap(void *at, size_t size);
int mprotect(void *at, size_t size, int protection);

// poll.h
struct pollfd {
    int fd;
    short events;
    short revents;
};
int poll(struct pollfd *files, unsigned count, int milliseconds);

// android/log.h, in liblog.so. The numbers are those of Log.WARN and Log.ERROR.
enum { LOG_WARN = 5, LOG_ERROR = 6 };
int __android_log_print(int priority, const char *tag, const char *format, ...)
    __attribute__((format(printf, 3, 4)));

// pthread.h. A lock is 40 bytes and starts as zeros.
typedef struct {
    int private[10];
} pthread_mutex_t;
int pthread_mutex_lock(pthread_mutex_t *lock);
int pthread_mutex_unlock(pthread_mutex_t *lock);

// Zeros are a fresh one. As large as Bionic's.
typedef struct {
    int parts[12];
} pthread_cond_t;
struct timespec;
int pthread_cond_broadcast(pthread_cond_t *condition);
int pthread_cond_wait(pthread_cond_t *condition, pthread_mutex_t *lock);
// `until` is on CLOCK_MONOTONIC. 0, or ETIMEDOUT.
int pthread_cond_timedwait_monotonic_np(pthread_cond_t *condition, pthread_mutex_t *lock,
                                        const struct timespec *until);
typedef int pthread_key_t;
int pthread_key_create(pthread_key_t *key, void (*at_thread_end)(void *));
int pthread_setspecific(pthread_key_t key, const void *value);
void *pthread_getspecific(pthread_key_t key);

// bits/signal_types.h: the layout for 64 bits, which is not the kernel's.
struct sigaction {
    int sa_flags;
    void (*sa_handler)(int);
    unsigned long sa_mask;
    void (*sa_restorer)(void);
};
int sigaction(int signal, const struct sigaction *wanted, struct sigaction *before);

// pthread.h and time.h, for the test programs. A pthread_t is a long.
int pthread_create(long *thread, const void *attributes, void *(*start)(void *), void *argument);
int pthread_detach(long thread);
int pthread_join(long thread, void **result);
long pthread_self(void);
int pthread_kill(long thread, int signal);
int gettid(void);
struct timespec {
    long tv_sec;
    long tv_nsec;
};
enum { CLOCK_MONOTONIC = 1 };
int clock_gettime(int clock, struct timespec *now);
int nanosleep(const struct timespec *wanted, struct timespec *left);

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
