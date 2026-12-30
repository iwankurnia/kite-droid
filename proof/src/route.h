/* Android's native calls answered in Java: each replaced call gets a few bytes of code that hand its arguments to Media.route. */
static void *mediaclass; static struct routed { const char *sig; u8 fixed; } *routes; static int nroutes;
__attribute__((used, visibility("hidden"))) long kite_routed(u64 *r, u64 *st, u32 idx) {
    /* r: rdi rsi rdx rcx r8 r9, then xmm0-7 (low halves) */
    void **env = (void **)r[0], **f = (void **)*env; const char *s = routes[idx].sig + 1; int g = 2, x = 0, t = 0; long p[20]; void *o[20]; int np = 0, no = 0;
#define NEXT (g < 6 ? r[g++] : st[t++])
    for (; *s != ')'; s++) { char c = *s; if (c == 'L' || c == '[') { o[no++] = (void *)NEXT; while (*s == '[') s++; if (*s == 'L') while (*s != ';') s++; } else if (c == 'F' || c == 'D') { u64 v = x < 8 ? r[6 + x++] : st[t++]; p[np++] = c == 'F' ? (long)(int)v : (long)v; } else { long v = NEXT; p[np++] = c == 'J' ? v : c == 'Z' ? (u8)v : c == 'B' ? (signed char)v : c == 'S' ? (short)v : c == 'C' ? (u16)v : (int)v; } }
    static void *cobj, *mo, *mp; if (!mp) { void *l = ((void *(*)(void *, const char *))f[6])(env, "java/lang/Object"); cobj = ((void *(*)(void *, void *))f[21])(env, l); mo = ((void *(*)(void *, void *, const char *, const char *))f[113])(env, mediaclass, "route", "(ILjava/lang/Object;[Ljava/lang/Object;[J)Ljava/lang/Object;"); mp = ((void *(*)(void *, void *, const char *, const char *))f[113])(env, mediaclass, "routeP", "(ILjava/lang/Object;[Ljava/lang/Object;[J)J"); }
    void *oa = ((void *(*)(void *, int, void *, void *))f[172])(env, no, cobj, 0), *pa = ((void *(*)(void *, int))f[180])(env, np); for (int i = 0; i < no; i++) ((void (*)(void *, void *, int, void *))f[174])(env, oa, i, o[i]); ((void (*)(void *, void *, int, int, const long *))f[212])(env, pa, 0, np, p);
    if (s[1] == 'L' || s[1] == '[') return ((long (*)(void *, void *, void *, ...))f[114])(env, mediaclass, mo, idx, (void *)r[1], oa, pa); return ((long (*)(void *, void *, void *, ...))f[132])(env, mediaclass, mp, idx, (void *)r[1], oa, pa);
}
__asm__(".text\n.hidden kite_enter\nkite_enter:\n push %rbp\n mov %rsp,%rbp\n sub $112,%rsp\n mov %rdi,(%rsp)\n mov %rsi,8(%rsp)\n mov %rdx,16(%rsp)\n mov %rcx,24(%rsp)\n mov %r8,32(%rsp)\n mov %r9,40(%rsp)\n movsd %xmm0,48(%rsp)\n movsd %xmm1,56(%rsp)\n movsd %xmm2,64(%rsp)\n movsd %xmm3,72(%rsp)\n movsd %xmm4,80(%rsp)\n movsd %xmm5,88(%rsp)\n movsd %xmm6,96(%rsp)\n movsd %xmm7,104(%rsp)\n mov %rsp,%rdi\n lea 16(%rbp),%rsi\n mov %r11d,%edx\n call kite_routed\n movq %rax,%xmm0\n leave\n ret\n");
extern void kite_enter(void);
EXPORT int Java_Gl_route(void **env, void *cls, void *home, void *target, void *name, void *sig, int idx) {
    void **f = (void **)*env; if (!mediaclass) { mediaclass = ((void *(*)(void *, void *))f[21])(env, home); routes = (void *)syscall(9, 0, 65536, 3, 0x22, -1, 0); } const char *(*chars)(void *, void *, void *) = f[169]; static u8 *code; static int used; if (idx >= 4000) return -1; if (!code || used + 32 > 65536) { code = (u8 *)syscall(9, 0, 65536, 3, 0x22, -1, 0); used = 0; }
    routes[idx].sig = chars(env, sig, 0); syscall(10, code, 65536, 3); u8 *c = code + used; used += 32; c[0] = 0x41; c[1] = 0xbb; *(u32 *)(c + 2) = idx; c[6] = 0x48; c[7] = 0xb8; *(u64 *)(c + 8) = (u64)kite_enter; c[16] = 0xff; c[17] = 0xe0; syscall(10, code, 65536, 5);
    struct { const char *n, *s; void *fn; } m = {chars(env, name, 0), routes[idx].sig, c}; int r = ((int (*)(void *, void *, void *, int))f[215])(env, target, &m, 1); if (r) ((void (*)(void *))f[17])(env); return r;
}
/* Java asks KiteOS's libraries directly: find a function once, then call it with up to six numbers. */
EXPORT long Java_Gl_find(void **env, void *cls, void *name) { const char *n = ((const char *(*)(void *, void *, void *))((void **)*env)[169])(env, name, 0); return (long)kite_wrap(n); }
EXPORT long Java_Gl_go(void **env, void *cls, long fn, long a, long b, long c, long d, long e, long g) { return ((long (*)(long, long, long, long, long, long))fn)(a, b, c, d, e, g); }
EXPORT void *Java_Gl_buffer(void **env, void *cls, long at, long n) { return ((void *(*)(void *, void *, long))((void **)*env)[229])(env, (void *)at, n); }
/* A decoded picture into the next free buffer of an Android surface. The surface shows it as soon as it arrives. */
EXPORT int Java_Gl_join(void **env, void *cls, long surface, int on) { struct nwin *w = (void *)(surface + 16); if (!surface || w->common.magic != 0x5f776e64) return -1; int r = w->perform(w, on ? 13 : 14, 3); if (on) { w->common.inc(&w->common); w->perform(w, 0, (u64)0x100 | 0x200); w->perform(w, 9, 2); w->perform(w, 10, 1); } else w->common.dec(&w->common); return r; }
EXPORT int Java_Gl_show(void **env, void *cls, long surface, long dec, long frame, int wd, int ht, long ns, int turn) {
    struct nwin *w = (void *)(surface + 16); if (w->common.magic != 0x5f776e64) return -1; { static struct nwin *last; static int was; int now_ = ns != 0; if (last != w || was != now_) { w->interval(w, turn < 0 || !now_); last = w; was = now_; } } w->perform(w, 8, wd, ht); w->perform(w, 6, turn == 90 ? 4 : turn == 180 ? 3 : turn == 270 ? 7 : 0); if (ns) w->perform(w, 7, ns); struct nbuf *b = 0; int fence = -1, r = w->dequeue(w, &b, &fence); if (r || !b) return r ? r : -2; settle(fence);
    struct handle *h = b->handle; if (!h || h->magic != KITE) { w->cancel(w, b, -1); return -3; } K(int, km_show, long, long, const long *) long i[7] = {h->id, h->fd, h->w, h->h, h->stride, h->fourcc, h->size}; r = km_show_ ? km_show_(dec, frame, i) : -4; if (r) { w->cancel(w, b, -1); return r; } return w->queue(w, b, -1);
}

/* The camera's and the screen's pictures: like the above, but in the shape and kind the app's surface wants (4: "a camera writes here"). */
EXPORT int Java_Gl_tie(void **env, void *cls, long surface, u8 on, int format) { struct nwin *w = (void *)(surface + 16); if (!surface || w->common.magic != 0x5f776e64) return -1; int r = w->perform(w, on ? 13 : 14, 4); if (on) { w->common.inc(&w->common); w->perform(w, 0, (u64)0x100 | 0x33); w->perform(w, 9, format == 0x21 || format == 0x100 ? 0x21 : format == 0x23 || format == 0x11 || format == 0x32315659 ? format : 1); w->perform(w, 10, 1); if (format == 0x21 || format == 0x100) w->perform(w, 19, 0x8c20000); w->interval(w, 0); } else w->common.dec(&w->common); return r; }
static struct handle *turn_in(struct nwin *w, struct nbuf **b, int *r) { int fence = -1; *b = 0; *r = w->dequeue(w, b, &fence); if (*r || !*b) { if (!*r) *r = -2; return 0; } settle(fence); struct handle *h = (*b)->handle; if (!h || h->magic != KITE) { w->cancel(w, *b, -1); *r = -3; return 0; } return h; }
EXPORT int Java_Gl_paint(void **env, void *cls, long surface, long view, int wd, int ht, long ns, int turn, int fit) {
    struct nwin *w = (void *)(surface + 16); if (w->common.magic != 0x5f776e64) return -1; w->perform(w, 8, wd, ht); w->perform(w, 6, turn); w->perform(w, 7, ns); struct nbuf *b; int r; struct handle *h = turn_in(w, &b, &r); if (!h) return r;
    K(int, kv_show, long, const long *, int) long i[7] = {h->id, h->fd, h->w, h->h, h->stride, h->fourcc, h->size}; r = kv_show_ ? kv_show_(view, i, fit) : -4; if (r) { w->cancel(w, b, -1); return r; } return w->queue(w, b, -1);
}
/* A photo (JPEG): the file at the start of the buffer, its length in the last eight bytes. */
EXPORT int Java_Gl_blob(void **env, void *cls, long surface, void *a, int n, int room, long ns) {
    struct nwin *w = (void *)(surface + 16); if (w->common.magic != 0x5f776e64 || n + 8 > room) return -1; w->perform(w, 8, room, 1); w->perform(w, 6, 0); w->perform(w, 7, ns); struct nbuf *b; int r; struct handle *h = turn_in(w, &b, &r); if (!h) return r; u8 *p = see(h); if (!p) { w->cancel(w, b, -1); return -4; }
    ((void (*)(void *, void *, int, int, void *))((void **)*env)[200])(env, a, 0, n, p); *(int *)(p + h->size - 8) = 0xff; *(int *)(p + h->size - 4) = n; unsee(h); return w->queue(w, b, -1);
}
