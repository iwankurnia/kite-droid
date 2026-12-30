/* Runs inside the Android process with KiteOS's own C library: opens KiteOS's graphics driver and lends threads to Android. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <linux/futex.h>
#include <sys/syscall.h>
struct lent { uint64_t host_fs, app_fs, ret; };
struct shared { int state, want; struct lent *got; long offset; void *(*find)(const char *); };
static __thread struct lent me; static struct shared *sh; static void *egl, *gles, *gles1, *gbm; static void *(*proc)(const char *);
static void wake(int *p, int v) { __atomic_store_n(p, v, __ATOMIC_SEQ_CST); syscall(SYS_futex, p, FUTEX_WAKE, 1 << 30, 0, 0, 0); }
/* sound and video come only when an app asks for them */
static void *part(void **at, const char *lib, const char *n) { if (!*at && !(*at = dlopen(lib, RTLD_NOW))) { fprintf(stderr, "missing: %s\n", dlerror()); return 0; } return dlsym(*at, n); }
static void *find(const char *n) { static void *sound, *media, *view; if (!strncmp(n, "kv_", 3)) return part(&view, "/gl/lib/libkite_view.so", n); if (!strncmp(n, "ks_", 3)) return part(&sound, "/gl/lib/libkite_sound.so", n); if (!strncmp(n, "km_", 3)) return part(&media, "/gl/lib/libkite_media.so", n); void *f = strncmp(n, "gbm_", 4) ? dlsym(egl, n) : dlsym(gbm, n); if (!f && gles) f = dlsym(gles, n); if (!f && gles1) f = dlsym(gles1, n); return f ? f : proc(n); }
static uint64_t fs(void) { uint64_t v; __asm__("mov %%fs:0, %0" : "=r"(v)); return v; }
static void *lend(void *x) { me.host_fs = fs(); __atomic_store_n(&sh->got, &me, __ATOMIC_SEQ_CST); wake(&sh->want, 0); for (;;) pause(); }
int main(int c, char **v) {
    sh = (struct shared *)strtoull(v[1], 0, 16);
    egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_GLOBAL); gles = dlopen("libGLESv2.so.2", RTLD_NOW); gles1 = dlopen("libGLESv1_CM.so.1", RTLD_NOW);
    gbm = dlopen("libgbm.so.1", RTLD_NOW); if (!egl || !gles) { fprintf(stderr, "graphics: %s\n", dlerror()); wake(&sh->state, 2); for (;;) pause(); }
    proc = dlsym(egl, "eglGetProcAddress"); sh->find = find; sh->offset = (long)((char *)&me - (char *)fs()); wake(&sh->state, 1);
    pthread_attr_t a; pthread_attr_init(&a); pthread_attr_setstacksize(&a, 256 << 10); pthread_attr_setdetachstate(&a, PTHREAD_CREATE_DETACHED);
    for (;;) { int w = __atomic_load_n(&sh->want, __ATOMIC_SEQ_CST); if (w == 1) { __atomic_store_n(&sh->want, 2, __ATOMIC_SEQ_CST); pthread_t t; if (pthread_create(&t, &a, lend, 0)) { sh->got = 0; wake(&sh->want, 0); } } else syscall(SYS_futex, &sh->want, FUTEX_WAIT, w, 0, 0, 0); }
}
