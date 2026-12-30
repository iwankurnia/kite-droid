/* The same sums for both kinds of processor. */
typedef unsigned long u64; typedef unsigned int u32;
__attribute__((visibility("default"))) long Java_Bench_run(void *env, void *cls, int kind, int n) {
    if (kind == 0) { u64 x = 88172645463325252ull, s = 0; for (int i = 0; i < n; i++) { x ^= x << 13; x ^= x >> 7; x ^= x << 17; s += x % 1000; } return (long)s; }                      /* whole numbers */
    if (kind == 1) { double a = 1.0, s = 0; for (int i = 0; i < n; i++) { a = a * 1.0000001 + 0.5 / (1 + a); s += a; } return (long)s; }                                                 /* decimal numbers */
    static u32 m[1 << 18]; u32 h = 1; for (int i = 0; i < n; i++) { u32 k = (h * 2654435761u) >> 14; m[k] += i; h = h * 31 + m[(k + 7) & 0x3ffff]; } return h;                           /* memory */
}
