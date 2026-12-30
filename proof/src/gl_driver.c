/* The graphics driver Android sees. Drawing goes to KiteOS's Mesa through the bridge; windows are pictures that are handed on at each swap. */
#include "gl_bridge.h"
extern int pthread_mutex_trylock(void *); extern void *dlsym(void *, const char *), *dlopen(const char *, int);
#define G(r, n, ...) static r (*n##_)(__VA_ARGS__); if (!n##_) n##_ = kite_wrap(#n);
/* ---- Android's window structure, and one of our own for a KiteOS window ---- */
struct nbase { int magic, version; void *reserved[4]; void (*inc)(struct nbase *), (*dec)(struct nbase *); };
struct nbuf { struct nbase common; int width, height, stride, format, usage_old; u64 layers; void *reserved[1]; struct handle *handle; u64 usage; void *proc[7]; };
struct nwin { struct nbase common; u32 flags; int min_swap, max_swap; float xdpi, ydpi; long oem[4]; int (*interval)(struct nwin *, int); void *old1, *old2, *old3; int (*query)(const struct nwin *, int, int *); int (*perform)(struct nwin *, int, ...); void *old4; int (*dequeue)(struct nwin *, struct nbuf **, int *); int (*queue)(struct nwin *, struct nbuf *, int); int (*cancel)(struct nwin *, struct nbuf *, int); };
struct kwin { void *head[2]; struct nwin n; void *rest[510]; int w, h; u32 *out; int fmt, pw, ph; u32 *px; };   /* head: what Android counts users in; its Surface object starts here, the window 16 bytes further on */
#define KW(x) ((struct kwin *)((u8 *)(x) - 16))
static u32 *board; static void *headed[80], *producer[64]; static int headcount[8]; static long headed_nop(void) { return 0; }
#define KITE 0x4b495445
struct handle { int version, fds, ints, fd, magic, w, h, format, stride, size, fourcc, id; };
static void nop(struct nbase *b) { } static int zero() { return 0; }
static int kquery(const struct nwin *w, int what, int *v) { const struct kwin *k = KW(w); *v = what == 0 || what == 6 ? k->w : what == 1 || what == 7 ? k->h : what == 2 || what == 3 || what == 5 || what == 17 ? 1 : what == 21 ? 3 : 0; return 0; }
/* Apps that write pixels themselves: they get a plain buffer, and handing it back shows it. */
struct plain { int w, h, stride, format; void *bits; u32 more[6]; };
static int kperform(struct nwin *w, int op, ...) {
    __builtin_va_list a; __builtin_va_start(a, op); struct kwin *k = KW(w); int r = 0;
    if (op == 5) { int bw = __builtin_va_arg(a, int), bh = __builtin_va_arg(a, int), f = __builtin_va_arg(a, int); (void)bw; (void)bh; if (f) k->fmt = f; }
    else if (op == 9) { int f = __builtin_va_arg(a, int); if (f) k->fmt = f; }
    else if (op == 11) { struct plain *b = __builtin_va_arg(a, struct plain *); if (k->pw != k->w || k->ph != k->h) { free(k->px); k->px = calloc(k->w * k->h, 4); k->pw = k->w; k->ph = k->h; } if (!k->fmt) k->fmt = 1; *b = (struct plain){k->w, k->h, k->w, k->fmt, k->px, {0}}; r = k->px ? 0 : -12; }
    else if (op == 12) { if (k->px && k->out) { u32 *o = k->out + 8; int n = k->pw * k->ph; if (k->fmt == 4) for (int i = 0; i < n; i++) { u32 c = ((unsigned short *)k->px)[i]; o[i] = 0xff000000 | (c >> 11) * 255 / 31 << 16 | (c >> 5 & 63) * 255 / 63 << 8 | (c & 31) * 255 / 31; } else for (int i = 0; i < n; i++) { u32 c = k->px[i]; o[i] = 0xff000000 | (c & 0xff) << 16 | (c & 0xff00) | (c >> 16 & 0xff); } k->out[2] = k->pw; k->out[3] = k->ph; __atomic_add_fetch(k->out, 1, 5); if (board) __atomic_add_fetch(board, 1, 5); } }
    __builtin_va_end(a); return r;
}
static struct kwin *mine[64];
static struct kwin *new_window(int w, int h, u32 *out) { struct kwin *k = calloc(1, sizeof *k); for (int i = 8; i < 80; i++) headed[i] = headed_nop; producer[0] = headed + 8; producer[1] = headcount; k->rest[0] = producer; headcount[0] = headcount[1] = 1 << 19; k->head[0] = headed + 8; k->head[1] = headcount; k->n.common.magic = 0x5f776e64; k->n.common.version = sizeof(struct nwin); k->n.common.inc = k->n.common.dec = nop; k->n.min_swap = 0; k->n.max_swap = 1; k->n.xdpi = k->n.ydpi = 160; k->n.oem[0] = KITE; k->n.interval = (void *)zero; k->n.query = kquery; k->n.perform = kperform; k->n.dequeue = (void *)zero; k->n.queue = k->n.cancel = (void *)zero; k->w = w; k->h = h; k->out = out; for (int i = 0; i < 64; i++) if (!mine[i]) { mine[i] = k; break; } return k; }
EXPORT void Java_Gl_close(void *env, void *cls, long k) { for (int i = 0; i < 64; i++) if ((long)mine[i] == k) mine[i] = 0; ((struct kwin *)k)->out = 0; }
EXPORT void Java_Gl_board(void *env, void *cls, long at) { board = (u32 *)at; }
EXPORT long Java_Gl_window(void *env, void *cls, int w, int h, long out) { return (long)new_window(w, h, (u32 *)out); }
EXPORT void Java_Gl_size(void *env, void *cls, long k, int w, int h) { ((struct kwin *)k)->w = w; ((struct kwin *)k)->h = h; }
EXPORT long Java_Gl_address(void **env, void *cls, void *buffer) { return (long)((void *(*)(void *, void *))((void **)*env)[230])(env, buffer); }
/* Surface objects that hold one of our windows give it back; all others go the normal way. */
EXPORT void **_ZN7android36android_view_Surface_getNativeWindowEP7_JNIEnvP8_jobject(void **ret, void **env, void *surface) {
    void **f = (void **)*env; static void *field; if (!field) { void *c = ((void *(*)(void *, void *))f[31])(env, surface); field = ((void *(*)(void *, void *, const char *, const char *))f[94])(env, c, "mNativeObject", "J"); }
    long v = ((long (*)(void *, void *, void *))f[101])(env, surface, field); for (int i = 0; i < 64; i++) if (mine[i] && (long)mine[i] == v) { *ret = (void *)&mine[i]->n; return ret; }
    static void **(*real)(void **, void **, void *); if (!real) real = dlsym((void *)-1l, "_ZN7android36android_view_Surface_getNativeWindowEP7_JNIEnvP8_jobject"); return real(ret, env, surface);
}
/* ---- EGL ---- */
struct surf { u32 own, pic, ds; void *ctx; int ow, oh; void *pb, *real; struct nwin *win; struct kwin *kite; int w, h; void *cfg; u32 fbo, tex, pbo; int fbw, fbh; struct { u64 id; void *image; u32 tex, fbo; } seen[8]; int next; struct surf *link; };
static struct surf *surfs; static long slock[8]; static void *dpy;
static struct surf *surf(void *pb) { pthread_mutex_lock(slock); struct surf *s = surfs; while (s && s->pb != pb) s = s->link; pthread_mutex_unlock(slock); return s; }
static void *getDisplay(void *n) { G(void *, eglGetPlatformDisplay, u32, void *, void *) if (!dpy) dpy = eglGetPlatformDisplay_(0x31DD, 0, 0); return dpy; }
static void *getPlatformDisplay(u32 p, void *n, void *a) { return getDisplay(n); }
static int has(const char *list, const char *w, int n) { for (const char *p = list; (p = strstr(p, w)); p += n) if ((p == list || p[-1] == ' ') && (p[n] == ' ' || !p[n])) return 1; return 0; }
static const char *queryString(void *d, int name) {
    G(const char *, eglQueryString, void *, int) const char *s = eglQueryString_(d, name); if (name != 0x3055 || !d || !s) return s;
    static char e[4096]; if (!e[0]) { char *o = e; for (const char *p = s; *p;) { const char *q = p; while (*q && *q != ' ') q++; int n = q - p; if (n && !(n == 22 && !strncmp(p, "EGL_ANDROID_blob_cache", n)) && strncmp(p, "EGL_MESA", 8)) { memcpy(o, p, n); o += n; *o++ = ' '; } p = *q ? q + 1 : q; } memcpy(o, "EGL_ANDROID_image_native_buffer EGL_KHR_swap_buffers_with_damage EGL_ANDROID_recordable", 88); }
    return e;
}
static int chooseConfig(void *d, const int *a, void **c, int n, int *got) {
    G(int, eglChooseConfig, void *, const int *, void **, int, int *) int b[96], j = 0, typed = 0;
    for (int i = 0; a && a[i] != 0x3038 && j < 92; i += 2) { int k = a[i], v = a[i + 1]; if (k == 0x3142 || k == 0x3147 || k == 0x302E || k == 0x3031 || k == 0x3032) continue; if (k == 0x3033) { v = v & 5 ? 1 : 0; typed = 1; } b[j++] = k; b[j++] = v; } if (!typed) { b[j++] = 0x3033; b[j++] = 1; } b[j] = 0x3038; return eglChooseConfig_(d, b, c, n, got);
}
static int getConfigAttrib(void *d, void *c, int k, int *v) {
    G(int, eglGetConfigAttrib, void *, void *, int, int *) if (k == 0x302E) { int r = 0, a = 0; eglGetConfigAttrib_(d, c, 0x3024, &r); eglGetConfigAttrib_(d, c, 0x3021, &a); *v = r == 10 ? 43 : r == 16 ? 22 : r == 5 ? 4 : a ? 1 : 2; return 1; }
    if (k == 0x3142 || k == 0x3147) { *v = 1; return 1; } int r = eglGetConfigAttrib_(d, c, k, v); if (r && k == 0x3033) *v |= 4; return r;
}
static void *pbuffer(void *d, void *c, int w, int h) { G(void *, eglCreatePbufferSurface, void *, void *, const int *) int a[] = {0x3057, w, 0x3056, h, 0x3038}; return eglCreatePbufferSurface_(d, c, a); }
static void *createWindow(void *d, void *c, struct nwin *w, const void *a) {
    struct surf *s = calloc(1, sizeof *s); s->win = w; s->cfg = c; if (w->oem[0] == KITE && w->query == kquery) s->kite = KW(w); w->query(w, s->kite ? 0 : 6, &s->w); w->query(w, s->kite ? 1 : 7, &s->h); if (s->w < 1) s->w = 1; if (s->h < 1) s->h = 1;
    if (!s->kite) { w->perform(w, 9, 1); w->perform(w, 0, 0x200 | 0x100); if (w->common.inc) w->common.inc(&w->common); }
    s->pb = pbuffer(d, c, s->w, s->h); s->real = s->pb; if (!s->pb) { free(s); return 0; } pthread_mutex_lock(slock); s->link = surfs; surfs = s; pthread_mutex_unlock(slock); return s->pb;
}
static void *createWindow2(void *d, void *c, struct nwin **w, const void *a) { return createWindow(d, c, (void *)w, a); }
static int destroySurface(void *d, void *pb) { G(int, eglDestroySurface, void *, void *) struct surf *s = surf(pb); if (s) { pthread_mutex_lock(slock); struct surf **p = &surfs; while (*p != s) p = &(*p)->link; *p = s->link; pthread_mutex_unlock(slock); if (!s->kite && s->win->common.dec) s->win->common.dec(&s->win->common); } void *real = pb; if (s) { real = s->real; free(s); } return eglDestroySurface_(d, real); }
static void house(struct surf *);
/* The window has a new size: a new picture of that size takes the old one's place. */
static void follow(void *d, struct surf *s) {
    int w = s->w, h = s->h; s->win->query(s->win, s->kite ? 0 : 6, &w); s->win->query(s->win, s->kite ? 1 : 7, &h); if ((w == s->w && h == s->h) || w < 1 || h < 1) return;
    G(int, eglDestroySurface, void *, void *) G(int, eglMakeCurrent, void *, void *, void *, void *) G(void *, eglGetCurrentSurface, int) G(void *, eglGetCurrentContext, void) G(void, glDeleteTextures, int, const u32 *) G(void, glDeleteFramebuffers, int, const u32 *) G(void, glDeleteBuffers, int, const u32 *)
    void *n = pbuffer(d, s->cfg, w, h); if (!n) return; void *old = s->real, *c = eglGetCurrentContext_(); int cur = c && eglGetCurrentSurface_(0x3059) == old; s->real = n; s->w = w; s->h = h;
    if (cur) { eglMakeCurrent_(d, n, n, c); if (s->kite) house(s); if (s->fbo) { glDeleteFramebuffers_(1, &s->fbo); glDeleteTextures_(1, &s->tex); } if (s->pbo) glDeleteBuffers_(1, &s->pbo); } s->fbo = s->tex = s->pbo = 0; eglDestroySurface_(d, old);
}
/* Every window of an app draws into an ordinary picture of its own: Mesa loses drawing on the second off-screen window of a context. */
static void house(struct surf *s) {
    G(void *, eglGetCurrentContext, void) G(void, glGetIntegerv, u32, int *) G(void, glGenFramebuffers, int, u32 *) G(void, glGenTextures, int, u32 *) G(void, glGenRenderbuffers, int, u32 *) G(void, glBindFramebuffer, u32, u32) G(void, glBindTexture, u32, u32) G(void, glBindRenderbuffer, u32, u32) G(void, glTexStorage2D, u32, int, u32, int, int) G(void, glRenderbufferStorage, u32, u32, int, int) G(void, glFramebufferTexture2D, u32, u32, u32, u32, int) G(void, glFramebufferRenderbuffer, u32, u32, u32, u32) G(void, glDeleteTextures, int, const u32 *) G(void, glDeleteRenderbuffers, int, const u32 *)
    void *c = eglGetCurrentContext_(); if (!c) return; if (s->ctx != c) { s->own = s->pic = s->ds = 0; s->ow = 0; s->ctx = c; } int r, w, t, rb; glGetIntegerv_(0x8CAA, &r); glGetIntegerv_(0x8CA6, &w);
    if (s->ow != s->w || s->oh != s->h) { glGetIntegerv_(0x8069, &t); glGetIntegerv_(0x8CA7, &rb); if (s->pic) { glDeleteTextures_(1, &s->pic); glDeleteRenderbuffers_(1, &s->ds); } if (!s->own) glGenFramebuffers_(1, &s->own); glGenTextures_(1, &s->pic); glGenRenderbuffers_(1, &s->ds); glBindTexture_(0x0DE1, s->pic); glTexStorage2D_(0x0DE1, 1, 0x8058, s->w, s->h); glBindTexture_(0x0DE1, t); glBindRenderbuffer_(0x8D41, s->ds); glRenderbufferStorage_(0x8D41, 0x88F0, s->w, s->h); glBindRenderbuffer_(0x8D41, rb); glBindFramebuffer_(0x8D40, s->own); glFramebufferTexture2D_(0x8D40, 0x8CE0, 0x0DE1, s->pic, 0); glFramebufferRenderbuffer_(0x8D40, 0x821A, 0x8D41, s->ds); s->ow = s->w; s->oh = s->h; }
    int ours_r = !r, ours_w = !w; pthread_mutex_lock(slock); for (struct surf *x = surfs; x; x = x->link) if (x->ctx == c && x->own) { if ((u32)r == x->own) ours_r = 1; if ((u32)w == x->own) ours_w = 1; } pthread_mutex_unlock(slock); glBindFramebuffer_(0x8CA8, ours_r ? s->own : (u32)r); glBindFramebuffer_(0x8CA9, ours_w ? s->own : (u32)w);
}
static void *currentSurface(int);
static void bindFramebuffer(u32 t, u32 f) { G(void, glBindFramebuffer, u32, u32) if (!f) { void *x = currentSurface(0x3059); struct surf *s = x ? surf(x) : 0; if (s && s->kite && s->own) f = s->own; } glBindFramebuffer_(t, f); }
static int makeCurrent(void *d, void *a, void *b, void *c) { G(int, eglMakeCurrent, void *, void *, void *, void *) struct surf *s = a ? surf(a) : 0, *r = b ? surf(b) : 0; if (s) follow(d, s); int ok = eglMakeCurrent_(d, s ? s->real : a, r ? r->real : b, c); if (ok && s && s->kite) house(s); return ok; }
static void *currentSurface(int which) { G(void *, eglGetCurrentSurface, int) void *x = eglGetCurrentSurface_(which); if (!x) return x; pthread_mutex_lock(slock); for (struct surf *s = surfs; s; s = s->link) if (s->real == x) { x = s->pb; break; } pthread_mutex_unlock(slock); return x; }
static int querySurface(void *d, void *pb, int k, int *v) { G(int, eglQuerySurface, void *, void *, int, int *) struct surf *s = surf(pb); if (s && k == 0x313D) { *v = 0; return 1; } if (s && k == 0x3093) { *v = 0x3095; return 1; } if (s) follow(d, s); return eglQuerySurface_(d, s ? s->real : pb, k, v); }
static int surfaceAttrib(void *d, void *pb, int k, int v) { G(int, eglSurfaceAttrib, void *, void *, int, int) if (surf(pb)) return 1; return eglSurfaceAttrib_(d, pb, k, v); }
static void *import(int fd, int w, int h, int stride, int fourcc) { G(void *, eglCreateImageKHR, void *, void *, u32, void *, const int *) int a[] = {0x3057, w, 0x3056, h, 0x3271, fourcc, 0x3272, fd, 0x3273, 0, 0x3274, stride, 0x3038}; return eglCreateImageKHR_(getDisplay(0), 0, 0x3270, 0, a); }
static void *createImage(void *d, void *c, u32 target, struct nbuf *b, const int *a) {
    G(void *, eglCreateImageKHR, void *, void *, u32, void *, const int *) if (target != 0x3140) return eglCreateImageKHR_(d, c, target, b, a);
    struct handle *h = b->handle; if (!h || h->magic != KITE) return 0; if (h->fourcc == 0x3231564e) { int y[] = {0x3057, h->w, 0x3056, h->h, 0x3271, h->fourcc, 0x3272, h->fd, 0x3273, 0, 0x3274, h->stride, 0x3275, h->fd, 0x3276, h->stride * h->h, 0x3277, h->stride, 0x3038}; return eglCreateImageKHR_(getDisplay(0), 0, 0x3270, 0, y); } return import(h->fd, h->w, h->h, h->stride, h->fourcc);
}
static int swap(void *d, void *pb) {
    struct surf *s = surf(pb); if (!s) return 1;
    G(void, glGetIntegerv, u32, int *) G(void, glBindFramebuffer, u32, u32) G(void, glGenFramebuffers, int, u32 *) G(void, glGenTextures, int, u32 *) G(void, glBindTexture, u32, u32) G(void, glTexStorage2D, u32, int, u32, int, int) G(void, glFramebufferTexture2D, u32, u32, u32, u32, int) G(void, glBlitFramebuffer, int, int, int, int, int, int, int, int, u32, u32) G(void, glReadPixels, int, int, int, int, u32, u32, void *) G(void, glDisable, u32) G(void, glEnable, u32) G(u8, glIsEnabled, u32) G(void, glFlush, void) G(void, glDeleteTextures, int, const u32 *) G(void, glDeleteFramebuffers, int, const u32 *) G(void, glEGLImageTargetTexture2DOES, u32, void *) G(void, glPixelStorei, u32, int) G(void, glBindBuffer, u32, u32) G(void, glFinish, void) G(int, eglDestroyImageKHR, void *, void *)
    int rf, df, tex, pack, buf; glGetIntegerv_(0x8CAA, &rf); glGetIntegerv_(0x8CA6, &df); glGetIntegerv_(0x8069, &tex); int sc = glIsEnabled_(0x0C11); if (sc) glDisable_(0x0C11);
    if (s->kite) {
        struct kwin *k = s->kite; if (k->out) {
            if (!s->fbo) { glGenFramebuffers_(1, &s->fbo); glGenTextures_(1, &s->tex); glBindTexture_(0x0DE1, s->tex); glTexStorage2D_(0x0DE1, 1, 0x8058, s->w, s->h); glBindFramebuffer_(0x8CA9, s->fbo); glFramebufferTexture2D_(0x8CA9, 0x8CE0, 0x0DE1, s->tex, 0); }
            glBindFramebuffer_(0x8CA8, s->own); glBindFramebuffer_(0x8CA9, s->fbo); glBlitFramebuffer_(0, 0, s->w, s->h, 0, s->h, s->w, 0, 0x4000, 0x2600); glBindFramebuffer_(0x8CA8, s->fbo);
            glGetIntegerv_(0x0D05, &pack); glGetIntegerv_(0x88ED, &buf); if (pack != 4) glPixelStorei_(0x0D05, 4);
            G(void, glGenBuffers, int, u32 *) G(void, glBufferData, u32, long, const void *, u32) G(void *, glMapBufferRange, u32, long, long, u32) G(void, glUnmapBuffer, u32) long size = 4l * s->w * s->h, a[2], b[2]; syscall(228, 1, a);
            if (!s->pbo) { glGenBuffers_(1, &s->pbo); glBindBuffer_(0x88EB, s->pbo); glBufferData_(0x88EB, size, 0, 0x88E1); } else glBindBuffer_(0x88EB, s->pbo);   /* the chip copies into ordinary memory, then we read that */
            glReadPixels_(0, 0, s->w, s->h, 0x80E1, 0x1401, 0); void *from = glMapBufferRange_(0x88EB, 0, size, 1); k->out[2] = s->w; k->out[3] = s->h; if (from) memcpy(k->out + 8, from, size); glUnmapBuffer_(0x88EB); glBindBuffer_(0x88EB, buf); __atomic_add_fetch(k->out, 1, 5); if (board) __atomic_add_fetch(board, 1, 5); if (pack != 4) glPixelStorei_(0x0D05, pack);
            syscall(228, 1, b); k->out[4] += ((b[0] - a[0]) * 1000000000 + b[1] - a[1]) / 1000;   /* microseconds spent, for measuring */
        }
    } else {
        struct nbuf *b = 0; int fence = -1; if (!s->win->dequeue(s->win, &b, &fence) && b) {
            if (fence >= 0) { struct { int fd; short ev, rev; } p = {fence, 1, 0}; syscall(7, &p, 1, 1000); syscall(3, fence); }
            struct handle *h = b->handle; int i = -1; if (h && h->magic == KITE) { for (i = 0; i < 8 && s->seen[i].id != h->id; i++); if (i == 8) { i = s->next++ & 7; if (s->seen[i].id) { glDeleteFramebuffers_(1, &s->seen[i].fbo); glDeleteTextures_(1, &s->seen[i].tex); eglDestroyImageKHR_(d, s->seen[i].image); } s->seen[i].id = h->id; s->seen[i].image = import(h->fd, h->w, h->h, h->stride, h->fourcc); glGenTextures_(1, &s->seen[i].tex); glBindTexture_(0x0DE1, s->seen[i].tex); glEGLImageTargetTexture2DOES_(0x0DE1, s->seen[i].image); glGenFramebuffers_(1, &s->seen[i].fbo); glBindFramebuffer_(0x8CA9, s->seen[i].fbo); glFramebufferTexture2D_(0x8CA9, 0x8CE0, 0x0DE1, s->seen[i].tex, 0); }
                glBindFramebuffer_(0x8CA8, 0); glBindFramebuffer_(0x8CA9, s->seen[i].fbo); glBlitFramebuffer_(0, 0, s->w, s->h, 0, b->height, b->width, 0, 0x4000, s->w == b->width && s->h == b->height ? 0x2600 : 0x2601); glFlush_(); }
            s->win->queue(s->win, b, -1);
        }
    }
    glBindTexture_(0x0DE1, tex); glBindFramebuffer_(0x8CA8, rf); glBindFramebuffer_(0x8CA9, df); if (sc) glEnable_(0x0C11); return 1;
}
static int swapDamage(void *d, void *pb, const int *r, int n) { return swap(d, pb); }
static int swapInterval(void *d, int n) { return 1; }
static int always(void) { return 1; }
/* "Is it done yet?" also sends the work off: otherwise an idle app would ask forever. */
static u32 clientWait(void *sync, u32 flags, u64 t) { G(u32, glClientWaitSync, void *, u32, u64) return glClientWaitSync_(sync, flags | 1, t); }
static int eglWait(void *d, void *sync, int flags, u64 t) { G(int, eglClientWaitSyncKHR, void *, void *, int, u64) return eglClientWaitSyncKHR_(d, sync, flags | 1, t); }
static const struct { const char *name; void *fn; } ours[] = {{"glBindFramebuffer", bindFramebuffer}, {"eglMakeCurrent", makeCurrent}, {"eglGetCurrentSurface", currentSurface}, {"glClientWaitSync", clientWait}, {"eglClientWaitSyncKHR", eglWait}, {"eglClientWaitSync", eglWait}, {"eglGetDisplay", getDisplay}, {"eglGetPlatformDisplay", getPlatformDisplay}, {"eglGetPlatformDisplayEXT", getPlatformDisplay}, {"eglQueryString", queryString}, {"eglChooseConfig", chooseConfig}, {"eglGetConfigAttrib", getConfigAttrib}, {"eglCreateWindowSurface", createWindow}, {"eglCreatePlatformWindowSurface", createWindow2}, {"eglDestroySurface", destroySurface}, {"eglQuerySurface", querySurface}, {"eglSurfaceAttrib", surfaceAttrib}, {"eglCreateImageKHR", createImage}, {"eglCreateImage", createImage}, {"eglSwapBuffers", swap}, {"eglSwapBuffersWithDamageKHR", swapDamage}, {"eglSwapInterval", swapInterval}, {"eglTerminate", always}, {"eglPresentationTimeANDROID", always}, {"eglSetDamageRegionKHR", always}, {"eglSetBlobCacheFuncsANDROID", 0}, {"eglCreateNativeClientBufferANDROID", 0}, {"eglGetNativeClientBufferANDROID", 0}, {0, 0}};
EXPORT void *kite_gl_address(const char *n) { for (int i = 0; ours[i].name; i++) if (!strcmp(ours[i].name, n)) return ours[i].fn; if (!strncmp(n, "egl", 3) && strstr(n, "ANDROID")) return !strcmp(n, "eglDupNativeFenceFDANDROID") ? kite_wrap(n) : 0; return kite_wrap(n); }
extern int setenv(const char *, const char *, int);
__attribute__((constructor)) static void start(void) { char v[32]; snprintf(v, 32, "%lx", (u64)kite_gl_address); setenv("KITE_GL", v, 1); }
#include "gralloc.h"
/* Screen layers belong to Android's display service, which does not exist here: their native calls do nothing. */
static void gone(void *p) { }
static long none(void) { __asm__ volatile("pxor %xmm0, %xmm0"); return 0; }
struct nwin; static void *table[64]; static int counts[8]; static void *object[512];
/* An object Android may count users of, with nothing in it. */
static long some(void) { if (!object[1]) { for (int i = 0; i < 64; i++) table[i] = none; counts[0] = counts[1] = 1 << 19; object[0] = table; object[1] = counts; } return (long)object; } static void *empty_surface; static void *lend_surface(void **env, void *cls) { return ((void *(*)(void *, void *))((void **)*env)[25])(env, empty_surface); }
/* A queue of pictures for a video, map or game inside a window: Java keeps the receiving end (Gl.queue). */
static void *glclass; static long jcall(void **env, const char *n, const char *sig, long a, long b, long c) { void **f = (void **)*env; void *m = ((void *(*)(void *, void *, const char *, const char *))f[113])(env, glclass, n, sig); return m ? ((long (*)(void *, void *, void *, ...))f[132])(env, glclass, m, a, b, c) : 0; }
static void *jobj(void **env, const char *n, const char *sig, long a) { void **f = (void **)*env; void *m = ((void *(*)(void *, void *, const char *, const char *))f[113])(env, glclass, n, sig); return m ? ((void *(*)(void *, void *, void *, ...))f[114])(env, glclass, m, a) : 0; }
static void *rootSurface(void **env, void *cls, long q, u8 x) { void *r = jobj(env, "rootSurface", "(J)Landroid/view/Surface;", q); return r ? r : lend_surface(env, cls); }
static void queueGone(void **env, void *cls, long q) { jcall(env, "gone", "(J)J", q, 0, 0); }
static long queueCreate(void **env, void *cls, void *name, u8 x) { some(); void **o = calloc(512, 8); o[0] = table; o[1] = counts; const char *s = ((const char *(*)(void *, void *, void *))((void **)*env)[169])(env, name, 0); if (getenv("KEYS")) dprintf(1, "queue named %s\n", s); if (s && strncmp(s, "VRI[", 4)) jcall(env, "queue", "(J)J", (long)o, 0, 0); else jcall(env, "root", "(J)J", (long)o, 0, 0); return (long)o; }
static long queueSurface(void **env, void *cls, long cur, long q) { u8 *o = (void *)jcall(env, "surface", "(J)J", q, 0, 0); struct nwin *w = (void *)(o + 16); if (o && w->common.magic == 0x5f776e64) w->common.inc(&w->common); return (long)o; }
static void queueSize(void **env, void *cls, long q, long sc, long w, long h, int f) { jcall(env, "sized", "(JJJ)J", q, w, h); }
static long freer(void) { return (long)gone; } 
EXPORT int Java_Gl_quiet(void **env, void *cls, void *target, void *name, void *sig, int kind) {
    void **f = (void **)*env; const char *n = ((const char *(*)(void *, void *, void *))f[169])(env, name, 0), *s = ((const char *(*)(void *, void *, void *))f[169])(env, sig, 0);
    if (!glclass) glclass = ((void *(*)(void *, void *))f[21])(env, cls); void *to[] = {none, some, freer, lend_surface, queueCreate, queueSurface, queueSize, rootSurface, queueGone}; struct { const char *n, *s; void *fn; } m = {n, s, to[kind]}; int r = ((int (*)(void *, void *, void *, int))f[215])(env, target, &m, 1); if (r) ((void (*)(void *))f[17])(env); return r;
}
/* Android keeps one mapper and one allocator; ours are in place before it would look for a phone's. */
static void watch(void);
static void place_ours(void) { static u64 mapper[8] = {0, 5}, allocator[8]; void **a = dlsym(0, "_ZN7android9SingletonINS_19GraphicBufferMapperEE9sInstanceE"), **b = dlsym(0, "_ZN7android9SingletonINS_22GraphicBufferAllocatorEE9sInstanceE"); mapper[0] = (u64)inside(); allocator[0] = (u64)mapper; if (a && !*a) *a = mapper; if (b && !*b) *b = allocator; if (!a || !b) dprintf(1, "graphics: no place for picture memory %p %p\n", a, b); }
#include "sound.h"
#include "route.h"
#include "ndk.h"
EXPORT void Java_Gl_empty(void **env, void *cls, void *s) { place_ours(); hurry(); watch(); empty_surface = ((void *(*)(void *, void *))((void **)*env)[21])(env, s); }
/* CRASH=1: say where a crash happened, as library+offset, then stop. */
static void where(int sig, void *info, u64 *uc) {
    static int out_ = 1; if (sig == 12 && out_ == 1) out_ = open("/out/where", 0x441, 0644); static char maps[1 << 20]; __asm__ volatile(""); static int once; if (sig == 11 && __atomic_exchange_n(&once, 1, 5)) for (;;) syscall(34); char me[32]; int mf = syscall(257, -100, "/proc/thread-self/comm", 0, 0); me[syscall(0, mf, me, 31)] = 0; dprintf(out_, "crash in %s", me); u64 fsv; __asm__("rdfsbase %0" : "=r"(fsv)); int fd = syscall(257, -100, "/proc/self/maps", 0, 0); long n = 0, r; while ((r = syscall(0, fd, maps + n, sizeof maps - 1 - n)) > 0) n += r; maps[n] = 0;
    u64 rip = uc[5 + 16], *sp = (u64 *)uc[5 + 15]; for (int i = -1, seen = 0; i < 1500 && seen < (sig == 11 ? 40 : 34); i++) { u64 a = i < 0 ? rip : sp[i]; for (char *l = maps; *l;) { u64 b = 0, e = 0, o = 0; char *p = l; for (; *p != '-'; p++) b = b * 16 + (*p <= '9' ? *p - '0' : *p - 'a' + 10); for (p++; *p != ' '; p++) e = e * 16 + (*p <= '9' ? *p - '0' : *p - 'a' + 10); int x = p[3] == 'x'; p += 6; for (; *p != ' '; p++) o = o * 16 + (*p <= '9' ? *p - '0' : *p - 'a' + 10); char *q = p; while (*q != '\n') q++; if (x && a >= b && a < e) { while (q > p && q[-1] != '/') q--; int len = 0; while (q[len] != '\n') len++; if (i < 0 || b < 0) ; dprintf(out_, "crash %d: %.*s+%lx\n", i, len, q, a - b + o); seen++; } while (*l != '\n') l++; l++; } }
    if (sig == 11) syscall(231, 1);
}
extern void restorer(void); __asm__(".text\n.hidden restorer\nrestorer: mov $15,%rax\n syscall\n");
static void watch(void) { if (!getenv("CRASH")) return; struct { void *h; u64 fl; void *r; u64 mask; } sa = {where, 0x4 | 0x08000000 | 0x04000000, restorer, 0}; if (*(char *)getenv("CRASH") != '2') syscall(13, 11, &sa, 0, 8); syscall(13, 12, &sa, 0, 8); }
/* The same for the layer calls Android makes from its own C++ code. */
FN(int, _ZN7android21SurfaceComposerClient11Transaction5applyEbb, void) { return 0; }
FN(void, _ZN7android16BLASTBufferQueue24mergeWithNextTransactionEPNS_21SurfaceComposerClient11TransactionEm, void) { }
FN(void, _ZN7android16BLASTBufferQueue24applyPendingTransactionsEm, void) { }
/* Android's app launcher would tell the ARM translator which code to expect. */
FN(u8, InitializeNativeBridge, void *env, const char *isa) { static u8 (*real)(void *, const char *); if (!real) real = dlsym((void *)-1l, "InitializeNativeBridge"); if (!real) { void *h = dlopen("libnativebridge.so", 2); real = h ? dlsym(h, "InitializeNativeBridge") : 0; } if (!real) { dprintf(1, "translator: cannot reach Android's bridge\n"); return 0; } return real(env, "arm64"); }
/* Android's timer for windowless processes plans a frame "infinity / 4" ahead and then never sleeps: give that frame a real time. */
FN(int, _ZN7android6Looper8pollOnceEiPiS1_PPv, void *l, int ms, void *a, void *b, void *c) {
    register u64 bx __asm__("rbx"); u64 self; __asm__ volatile("mov %%rbx, %0" : "=m"(self) : "r"(bx)); static int (*real)(void *, int, void *, void *, void *); static u64 hwui; if (!real) real = dlsym((void *)-1l, "_ZN7android6Looper8pollOnceEiPiS1_PPv"); if (!hwui) hwui = (u64)dlsym(0, "zygote_preload_graphics");
    if (hwui && (u64)__builtin_return_address(0) == hwui - 0x3d4980 + 0x38bfae && *(void **)(self + 0x88) == l) { long **q = (long **)(self + 0xc8), t[2]; if (q[0] != q[1]) { syscall(228, 1, t); long now = t[0] * 1000000000 + t[1]; if (*q[0] - now > 3600000000000l) { *q[0] = now; ms = 0; } } }
    return real(l, ms, a, b, c);
}
