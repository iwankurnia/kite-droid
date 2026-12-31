// kd_host, the small glibc program inside Android's process (docs/bridge.md). The desktop's ld.so starts it
// on a thread of its own; it finds the desktop's functions and lends its threads' data to Android's.
//
// It never returns from main and never calls exit: that would end the app.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <limits.h>
#include <linux/futex.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "shared.h"

static __thread struct kd_partner this_partner;
// Set once in main, before any other thread exists.
static struct kd_shared *shared;

static void set_and_wake(int *futex, int value) {
    __atomic_store_n(futex, value, __ATOMIC_SEQ_CST);
    syscall(SYS_futex, futex, FUTEX_WAKE_PRIVATE, INT_MAX, NULL, NULL, 0);
}

static uint64_t thread_register(void) {
    uint64_t value;
    __asm__("mov %%fs:0, %0" : "=r"(value));  // glibc keeps the register's own value there
    return value;
}

// Before glibc's own for every library of the desktop: a program's functions are found first. Their threads
// must not take the signals that are meant for Android's: they would run Android's handlers.
__attribute__((visibility("default"))) int pthread_create(pthread_t *thread, const pthread_attr_t *attributes,
                                                          void *(*start)(void *), void *argument) {
    typedef int create(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
    static create *real;
    if (__atomic_load_n(&real, __ATOMIC_ACQUIRE) == NULL)
        __atomic_store_n(&real, (create *)dlsym(RTLD_NEXT, "pthread_create"), __ATOMIC_RELEASE);
    sigset_t all, before;
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &before);
    int failed = real(thread, attributes, start, argument);
    pthread_sigmask(SIG_SETMASK, &before, NULL);
    return failed;
}

// The rest run for Android's threads, through the bridge.

static void *find(const char *library, const char *function, char *why, size_t size) {
    // The desktop's libraries stay: nothing asks for them to be closed.
    void *opened = dlopen(library, RTLD_NOW | RTLD_GLOBAL);
    void *found = opened ? dlsym(opened, function) : NULL;
    if (found == NULL) snprintf(why, size, "%s", dlerror());
    return found;
}

static void let_go(void) {
    // Not loaded unless the app has drawn; then the driver frees what it keeps for this thread.
    void *egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_NOLOAD);
    if (egl == NULL) return;
    unsigned (*release)(void) = (unsigned (*)(void))dlsym(egl, "eglReleaseThread");
    if (release != NULL) release();
    dlclose(egl);
}

static _Noreturn void *lend(void *unused) {
    (void)unused;
    prctl(PR_SET_NAME, "kd-partner");
    this_partner.glibc_fs = thread_register();
    shared->partner = &this_partner;
    set_and_wake(&shared->request, KD_NOTHING_WANTED);
    for (;;) pause();  // all signals are blocked: this never returns
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "kd_host is started by libkd_bridge.so inside an Android process, never by hand\n");
        return 2;
    }
    shared = (struct kd_shared *)strtoull(argv[1], NULL, 16);
    prctl(PR_SET_NAME, "kd-host");
    pthread_attr_t small;
    pthread_attr_init(&small);
    pthread_attr_setdetachstate(&small, PTHREAD_CREATE_DETACHED);
    // It only sleeps: calls run on the Android thread's stack. Libraries' thread data comes out of this too.
    pthread_attr_setstacksize(&small, 256 << 10);

    shared->partner_offset = (int64_t)((uint64_t)&this_partner - thread_register());
    shared->find = find;
    shared->let_go = let_go;
    set_and_wake(&shared->state, KD_READY);

    for (;;) {
        int request = __atomic_load_n(&shared->request, __ATOMIC_SEQ_CST);
        if (request != KD_PARTNER_WANTED) {
            syscall(SYS_futex, &shared->request, FUTEX_WAIT_PRIVATE, request, NULL, NULL, 0);
            continue;
        }
        __atomic_store_n(&shared->request, KD_PARTNER_COMING, __ATOMIC_SEQ_CST);
        pthread_t thread;
        int failed = pthread_create(&thread, &small, lend, NULL);  // the new thread answers
        if (failed) {
            snprintf(shared->why, sizeof shared->why, "making a thread: %s", strerror(failed));
            shared->partner = NULL;
            set_and_wake(&shared->request, KD_NOTHING_WANTED);
        }
    }
}
