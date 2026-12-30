#include "gl_bridge.h"
#define F(r, n, ...) r (*n)(__VA_ARGS__) = kite_wrap(#n); if (!n) { dprintf(1, "missing %s\n", #n); return 0; }
static void *draw(void *x) {
    F(void *, eglGetPlatformDisplay, u32, void *, void *) F(int, eglInitialize, void *, int *, int *) F(int, eglBindAPI, u32) F(int, eglChooseConfig, void *, int *, void **, int, int *) F(void *, eglCreateContext, void *, void *, void *, int *) F(void *, eglCreatePbufferSurface, void *, void *, int *) F(int, eglMakeCurrent, void *, void *, void *, void *) F(const char *, glGetString, u32) F(void, glClearColor, float, float, float, float) F(void, glClear, u32) F(void, glReadPixels, int, int, int, int, u32, u32, void *) F(u32, glGetError, void)
    void *d = eglGetPlatformDisplay(0x31DD, 0, 0); int a = 0, b = 0, n = 0, ok = eglInitialize(d, &a, &b); eglBindAPI(0x30A0); int want[] = {0x3033, 1, 0x3024, 8, 0x3023, 8, 0x3022, 8, 0x3021, 8, 0x3040, 0x40, 0x3038}; void *c = 0; eglChooseConfig(d, want, &c, 1, &n);
    int ca[] = {0x3098, 3, 0x3038}, sa[] = {0x3057, 64, 0x3056, 64, 0x3038}; void *ctx = eglCreateContext(d, c, 0, ca), *s = eglCreatePbufferSurface(d, c, sa); int cur = eglMakeCurrent(d, s, s, ctx);
    dprintf(1, "EGL %d.%d ok %d, configs %d, current %d\nchip: %s\nversion: %s\n", a, b, ok, n, cur, glGetString(0x1F01), glGetString(0x1F02)); glClearColor(0.2f, 0.4f, 0.6f, 1.0f); glClear(0x4000); u8 p[4] = {0}; glReadPixels(5, 5, 1, 1, 0x1908, 0x1401, p); dprintf(1, "pixel %d %d %d %d (expected 51 102 153 255), error %x\n", p[0], p[1], p[2], p[3], glGetError()); 
    struct { long s, n; } t0, t1; syscall(228, 1, &t0); for (int i = 0; i < 1000000; i++) glGetError(); syscall(228, 1, &t1); dprintf(1, "one call through the bridge: %ld ns\n", ((t1.s - t0.s) * 1000000000 + t1.n - t0.n) / 1000000); return 0;
}
extern int pthread_join(long, void **); extern void _exit(int);
__asm__(".globl kstart\nkstart: xor %ebp,%ebp\n and $-16,%rsp\n call main\n");
int main(void) { for (int i = 0; i < 2; i++) { long t; pthread_create(&t, 0, draw, 0); pthread_join(t, 0); } dprintf(1, "Android's own C library still works: %lu\n", strlen("yes")); _exit(0); }
