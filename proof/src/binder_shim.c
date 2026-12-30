/* A stand-in for the binder driver inside one process: Android's libraries find a driver that starts, and every call to
   another process is answered with "that process is gone". Our own services answer in Java before a call gets here. */
typedef unsigned long u64; typedef unsigned int u32;
extern long syscall(long, ...); extern int pause(void); extern int *__errno(void);
static int binder_fd = -1;
static int starts(const char *s, const char *p) { while (*p) if (*s++ != *p++) return 0; return 1; }
__attribute__((visibility("default"))) int open(const char *path, int flags, ...) {
    __builtin_va_list a; __builtin_va_start(a, flags); int mode = __builtin_va_arg(a, int); __builtin_va_end(a);
    if (path && (starts(path, "/dev/binder") || starts(path, "/dev/hwbinder") || starts(path, "/dev/vndbinder"))) {
        int fd = syscall(319, "binder", 1); syscall(77, fd, 4L << 20); return binder_fd = fd;   /* memfd_create, ftruncate */
    }
    return syscall(257, -100, path, flags, mode);
}
__attribute__((visibility("default"))) int __open_2(const char *path, int flags) { return open(path, flags, 0); }
struct wr { u64 wsize, wdone, wbuf, rsize, rdone, rbuf; };
__attribute__((visibility("default"))) int ioctl(int fd, int req, ...) {
    __builtin_va_list a; __builtin_va_start(a, req); void *arg = __builtin_va_arg(a, void *); __builtin_va_end(a);
    if (fd != binder_fd || fd < 0) return syscall(16, fd, (u64)(u32)req, arg);
    if ((u32)req == 0xc0046209u) { *(int *)arg = 8; return 0; }                                 /* BINDER_VERSION */
    if ((u32)req != 0xc0306201u) return 0;
    struct wr *w = arg; int call = 0, oneway = 0; u32 target = 1;
    for (u64 p = w->wbuf + w->wdone, e = w->wbuf + w->wsize; p + 4 <= e;) {
        u32 c; __builtin_memcpy(&c, (void *)p, 4); p += 4;
        if (c == 0x40406300u || c == 0x40486311u) { call = 1; __builtin_memcpy(&target, (void *)p, 4); u32 f; __builtin_memcpy(&f, (void *)(p + 20), 4); oneway = f & 1; }
        p += (c >> 16) & 0x3fff;
    }
    w->wdone = w->wsize;
    if (!w->rsize) return 0;
    if (!call) for (;;) pause();                                                                /* a thread waiting for work */
    u32 *r = (u32 *)w->rbuf;
    if (!oneway && target == 0 && w->rsize >= 72) {                                             /* the service list is there, but empty */
        static u64 nothing[2]; for (int i = 0; i < 18; i++) r[i] = 0;
        r[0] = 0x720c; r[1] = 0x80407203u; u64 b = (u64)nothing; __builtin_memcpy(&r[2 + 12], &b, 8); __builtin_memcpy(&r[2 + 14], &b, 8);
        w->rdone = 72; return 0;
    }
    r[0] = 0x720c; r[1] = oneway ? 0x7206 : 0x7205; w->rdone = 8; return 0;
}
/* Let go of unchanged file pages (code, fonts, resources); Linux reads them back when they are used again. Returns KB. */
extern int mallopt(int, int);
static u64 num(const char **p, int base) { u64 n = 0; for (;; ++*p) { int c = **p, d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : 99; if (d >= base) return n; n = n * base + d; } }
__attribute__((visibility("default"))) long Java_Stage_trim(void *env, void *cls) {
    static char buf[65536]; static u64 go[8192][2]; int fd = syscall(257, -100, "/proc/self/smaps", 0, 0), n = 0, have = 0, file = 0; u64 from = 0, to = 0, rss = 0, kb = 0;
    if (fd < 0) return -1;
    for (;;) {
        long r = syscall(0, fd, buf + have, sizeof buf - 1 - have); if (r <= 0) break;
        have += r; buf[have] = 0; char *l = buf, *e;
        for (;; l = e + 1) {
            for (e = l; *e && *e != '\n'; e++); if (!*e) break;
            const char *p = l;
            if ((*l >= '0' && *l <= '9') || (*l >= 'a' && *l <= 'f')) { from = num(&p, 16); p++; to = num(&p, 16); file = p[2] == '-'; while (p < e && *p != '/' && *p != '[') p++; file = file && *p == '/' && !starts(p, "/memfd") && !starts(p, "/dev"); }
            else if (starts(l, "Rss:")) { p += 4; while (*p == ' ') p++; rss = num(&p, 10); }
            else if (starts(l, "Private_Dirty:")) { p += 14; while (*p == ' ') p++; if (file && rss && !num(&p, 10) && n < 8192) { go[n][0] = from; go[n++][1] = to - from; kb += rss; } }
        }
        int rest = buf + have - l; for (int i = 0; i < rest; i++) buf[i] = l[i]; have = rest;
    }
    syscall(3, fd); for (int i = 0; i < n; i++) syscall(28, go[i][0], go[i][1], 4L);
    mallopt(-104, 0); return kb;                                                                 /* M_PURGE_ALL */
}
/* Drawing goes by processor here, so the warm-up of graphics memory does nothing. */
static void nothing(void *env, void *cls) { }
__attribute__((visibility("default"))) int Java_App_noGraphicsWarmup(void **env, void *cls, void *target) {
    struct { const char *name, *sig; void *fn; } m = { "preInitBufferAllocator", "()V", nothing };
    int r = ((int (*)(void **, void *, void *, int))((void **)*env)[215])(env, target, &m, 1); if (r) ((void (*)(void **))((void **)*env)[17])(env); return r;
}
/* An app is an ordinary user to Android, whatever the container calls it. */
extern char *getenv(const char *); __attribute__((visibility("default"))) u32 getuid(void) { static int w = -1; if (w < 0) w = getenv("WEB") != 0; return w ? 10100 : syscall(102); }
