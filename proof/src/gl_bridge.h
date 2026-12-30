/* Android's side of the graphics bridge: loads KiteOS's C library by hand and switches to it for each driver call. */
typedef unsigned long u64; typedef unsigned int u32; typedef unsigned short u16; typedef unsigned char u8;
#define EXPORT __attribute__((visibility("default")))
extern long syscall(long, ...); extern int pthread_create(void *, void *, void *(*)(void *), void *); extern int pthread_mutex_lock(void *), pthread_mutex_unlock(void *), pthread_key_create(int *, void (*)(void *)), pthread_setspecific(int, const void *);
extern int dprintf(int, const char *, ...), snprintf(char *, u64, const char *, ...), strcmp(const char *, const char *), strncmp(const char *, const char *, u64); extern char *strstr(const char *, const char *), *getenv(const char *); extern u64 strlen(const char *); extern void *memset(void *, int, u64), *memcpy(void *, const void *, u64), *calloc(u64, u64); extern void free(void *);
struct lent { u64 host_fs, app_fs, ret; }; struct shared { int state, want; struct lent *got; long offset; void *(*find)(const char *); };
static struct shared shared; __attribute__((used, visibility("hidden"))) long kite_offset; static long lock[8]; static int key; static struct lent *spare[256]; static int spares;
static void wait_while(int *p, int v) { while (__atomic_load_n(p, 5) == v) syscall(202, p, 0, v, 0, 0, 0); }
static void put(int *p, int v) { __atomic_store_n(p, v, 5); syscall(202, p, 1, 1 << 30, 0, 0, 0); }
struct eh { u8 id[16]; u16 type, mach; u32 ver; u64 entry, phoff, shoff; u32 flags; u16 ehsize, phentsize, phnum; }; struct ph { u32 type, flags; u64 off, va, pa, filesz, memsz, align; };
static u64 map_loader(const char *path, struct eh *h, u64 *entry) {
    int fd = syscall(257, -100, path, 0, 0); u8 buf[4096]; if (fd < 0 || syscall(0, fd, buf, 4096) < 1000) return 0;
    *h = *(struct eh *)buf; struct ph *p = (struct ph *)(buf + h->phoff); u64 top = 0; for (int i = 0; i < h->phnum; i++) if (p[i].type == 1 && p[i].va + p[i].memsz > top) top = p[i].va + p[i].memsz;
    u64 base = syscall(9, 0, (top + 4095) & ~4095ul, 0, 0x22, -1, 0);
    for (int i = 0; i < h->phnum; i++) if (p[i].type == 1) {
        u64 a = p[i].va & ~4095ul, d = p[i].va - a; int prot = (p[i].flags & 4 ? 1 : 0) | (p[i].flags & 2) | (p[i].flags & 1 ? 4 : 0); u64 end = p[i].va + p[i].filesz, all = p[i].va + p[i].memsz, page = (end + 4095) & ~4095ul;
        if ((long)syscall(9, base + a, p[i].filesz + d, prot, 0x12, fd, p[i].off - d) < 0) return 0;
        if (all > end) { memset((void *)(base + end), 0, (all < page ? all : page) - end); if (all > page) syscall(9, base + page, all - page, prot, 0x32, -1, 0); }
    }
    syscall(3, fd); *entry = base + h->entry; return base;
}
static void *host_thread(void *x) {
    struct eh h; u64 entry, base = map_loader("/gl/lib/ld-linux-x86-64.so.2", &h, &entry); if (!base) { put(&shared.state, 2); return 0; }
    static char addr[32]; snprintf(addr, 32, "%lx", (u64)&shared); static const char *env[] = {"__EGL_VENDOR_LIBRARY_FILENAMES=/gl/mesa.json", "GLIBC_TUNABLES=glibc.pthread.rseq=0:glibc.malloc.arena_max=1", "GBM_BACKENDS_PATH=/gl/gbm", "MESA_SHADER_CACHE_DIR=/data/gl-cache", "mesa_glthread=false", "PIPEWIRE_RUNTIME_DIR=/pw", "PIPEWIRE_CONFIG_DIR=/gl/pw", "PIPEWIRE_MODULE_DIR=/gl/pw/modules", "SPA_PLUGIN_DIR=/gl/pw/spa", "LIBVA_DRIVERS_PATH=/gl/va", "LIBVA_DRIVER_NAME=iHD", "LIBVA_MESSAGING_LEVEL=1", 0};
    const char *arg[] = {"kite-graphics", "--library-path", "/gl/lib", "/gl/gl_host", addr}; u64 aux[80]; int fd = syscall(257, -100, "/proc/self/auxv", 0, 0); long n = syscall(0, fd, aux, sizeof aux - 16) / 16; syscall(3, fd);
    u64 size = 8 << 20; u64 *s = (u64 *)(syscall(9, 0, size, 3, 0x22, -1, 0) + size) - 256, *q = s; *q++ = 5; for (int i = 0; i < 5; i++) *q++ = (u64)arg[i]; *q++ = 0; for (int i = 0; env[i]; i++) *q++ = (u64)env[i]; const char *m = getenv("GL_EXTRA"); if (m) *q++ = (u64)m; *q++ = 0;
    for (int i = 0; i < n && aux[2 * i]; i++) { u64 k = aux[2 * i], v = aux[2 * i + 1]; if (k == 3) v = base + h.phoff; if (k == 5) v = h.phnum; if (k == 7) v = 0; if (k == 9) v = entry; if (k == 15 || k == 31) continue; *q++ = k; *q++ = v; } *q++ = 0; *q++ = 0;
    __asm__ volatile("mov %0, %%rsp; xor %%edx, %%edx; xor %%ebp, %%ebp; jmp *%1" :: "r"(s), "r"(entry) : "rdx"); __builtin_unreachable();
}
static void give_back(void *l) { u64 (*f)(void) = 0; extern void *kite_wrap(const char *); f = kite_wrap("eglReleaseThread"); if (f) { __asm__ volatile("mov %0, %%fs:0x18" :: "r"(l)); f(); __asm__ volatile("movq $0, %fs:0x18"); } pthread_mutex_lock(lock); if (spares < 256) spare[spares++] = l; pthread_mutex_unlock(lock); }
static int host(void) {
    pthread_mutex_lock(lock);
    if (!shared.state) { long t; u64 all = ~0ul, old; syscall(14, 0, &all, &old, 8); pthread_create(&t, 0, host_thread, 0); syscall(14, 2, &old, 0, 8); wait_while(&shared.state, 0); kite_offset = shared.offset; pthread_key_create(&key, give_back); }
    pthread_mutex_unlock(lock); return shared.state == 1;
}
/* A thread of KiteOS's C library for this Android thread, so both libraries keep their own per-thread data. */
__attribute__((used, visibility("hidden"))) void kite_attach(void) {
    host(); pthread_mutex_lock(lock); struct lent *l;
    if (spares) l = spare[--spares]; else { put(&shared.want, 1); for (int w; (w = __atomic_load_n(&shared.want, 5)); ) wait_while(&shared.want, w); l = shared.got; }
    pthread_mutex_unlock(lock); __asm__("mov %%fs:0, %0" : "=r"(l->app_fs)); __asm__ volatile("mov %0, %%fs:0x18" :: "r"(l)); pthread_setspecific(key, l);
}
/* r10 = the driver's function. Arguments stay where they are; only the thread pointer changes for the length of the call. */
__asm__(".text\n.hidden kite_call\nkite_call:\n mov %fs:0x18,%r11\n test %r11,%r11\n jz 2f\n1: popq 16(%r11)\n mov (%r11),%rax\n wrfsbase %rax\n call *%r10\n mov kite_offset(%rip),%rcx\n mov %fs:16(%rcx),%rdx\n push %rdx\n mov %fs:8(%rcx),%rdx\n wrfsbase %rdx\n ret\n"
        "2: push %rdi\n push %rsi\n push %rdx\n push %rcx\n push %r8\n push %r9\n push %r10\n sub $64,%rsp\n movups %xmm0,(%rsp)\n movups %xmm1,16(%rsp)\n movups %xmm2,32(%rsp)\n movups %xmm3,48(%rsp)\n call kite_attach\n movups (%rsp),%xmm0\n movups 16(%rsp),%xmm1\n movups 32(%rsp),%xmm2\n movups 48(%rsp),%xmm3\n add $64,%rsp\n pop %r10\n pop %r9\n pop %r8\n pop %rcx\n pop %rdx\n pop %rsi\n pop %rdi\n mov %fs:0x18,%r11\n jmp 1b\n");
extern void kite_call(void);
static u8 *code; static int used; static struct { const char *name; void *fn; } made[3000]; static int count;
/* A small piece of code that calls NAME in KiteOS's driver. */
__attribute__((visibility("hidden"))) void *kite_wrap(const char *name) {
    if (!host()) return 0; pthread_mutex_lock(lock); for (int i = 0; i < count; i++) if (!strcmp(made[i].name, name)) { pthread_mutex_unlock(lock); return made[i].fn; } pthread_mutex_unlock(lock);
    static void *(*find)(const char *); if (!find) { u8 *c = (u8 *)syscall(9, 0, 4096, 3, 0x22, -1, 0); c[0] = 0x49; c[1] = 0xba; *(u64 *)(c + 2) = (u64)shared.find; c[10] = 0x48; c[11] = 0xb8; *(u64 *)(c + 12) = (u64)kite_call; c[20] = 0xff; c[21] = 0xe0; syscall(10, c, 4096, 5); find = (void *)c; }
    void *f = find(name); if (!f) return 0; pthread_mutex_lock(lock); if (!code || used + 32 > 4096) { code = (u8 *)syscall(9, 0, 4096, 3, 0x22, -1, 0); used = 0; }
    syscall(10, code, 4096, 7); u8 *c = code + used; used += 32; c[0] = 0x49; c[1] = 0xba; *(u64 *)(c + 2) = (u64)f; c[10] = 0x48; c[11] = 0xb8; *(u64 *)(c + 12) = (u64)kite_call; c[20] = 0xff; c[21] = 0xe0; syscall(10, code, 4096, 5);
    char *n = calloc(1, strlen(name) + 1); memcpy(n, name, strlen(name)); if (count < 3000) { made[count].name = n; made[count++].fn = c; } pthread_mutex_unlock(lock); return c;
}
