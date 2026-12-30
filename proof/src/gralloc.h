/* Picture memory: Android asks for buffers here instead of from a phone's allocator service. Each one is shared graphics memory. */
#define FN(ret, name, ...) EXPORT ret name(__VA_ARGS__)
static int ids, card = -1; static void *gbm; static long glock[8];
static int fourcc(int f) { switch (f) { case 1: return 0x34324241; case 2: return 0x34324258; case 4: return 0x36314752; case 5: return 0x34325241; case 43: return 0x30334241; case 22: return 0x48344241; case 0x38: return 0x20203852; case 0x22: return 0x34324241; case 0x23: case 17: case 0x32315659: return 0x3231564e; } return 0; }
struct handle_full { struct handle h; void *map; u64 usage; };
#define INTS ((int)(sizeof(struct handle_full) - 16) / 4)
static int allocate(u32 w, u32 h, int format, u64 usage, struct handle **out, u32 *stride) {
    G(void *, gbm_create_device, int) G(void *, gbm_bo_create, void *, u32, u32, u32, u32) G(int, gbm_bo_get_fd, void *) G(u32, gbm_bo_get_stride, void *) G(void, gbm_bo_destroy, void *)
    int cc = fourcc(format), bpp = cc == 0x36314752 ? 2 : cc == 0x48344241 ? 8 : cc == 0x20203852 || cc == 0x3231564e ? 1 : 4; if (!w || !h || (!cc && format != 0x21)) return -22;
    struct handle_full *f = calloc(1, sizeof *f); struct handle *k = &f->h; k->version = 12; k->fds = 1; k->ints = INTS; k->magic = KITE; k->w = w; k->h = h; k->format = format; k->fourcc = cc; f->usage = usage;
    if (format == 0x21) { k->fd = syscall(319, "blob", 1); k->stride = k->size = w; syscall(77, k->fd, (long)w); }
    else {
        pthread_mutex_lock(glock); if (!gbm) { card = syscall(257, -100, "/dev/dri/renderD128", 02000002, 0); gbm = gbm_create_device_(card); }
        int yuv = cc == 0x3231564e; void *b = gbm ? gbm_bo_create_(gbm, yuv ? (w + 1) & ~1 : w, yuv ? h + (h + 1) / 2 : h, yuv ? 0x20203852 : cc, 1 << 4 | (yuv ? 0 : 1 << 2)) : 0; if (!b && gbm) b = gbm_bo_create_(gbm, w, h, cc, 1 << 4);
        if (b) { k->fd = gbm_bo_get_fd_(b); k->stride = gbm_bo_get_stride_(b); k->size = k->stride * (yuv ? h + (h + 1) / 2 : h); gbm_bo_destroy_(b); } pthread_mutex_unlock(glock); if (!b) { dprintf(2, "graphics: no picture %ux%u format %x\n", w, h, format); free(f); return -12; }
    }
    k->id = __atomic_add_fetch(&ids, 1, 5); *out = k; if (stride) *stride = k->stride / bpp; return 0;
}
static struct handle *copy(const struct handle *a) { struct handle_full *f = calloc(1, sizeof *f); memcpy(f, a, sizeof *f); f->map = 0; f->h.fd = syscall(72, a->fd, 1030, 3); return &f->h; }
static int drop(struct handle *k) { if (!k || k->magic != KITE) return 0; struct handle_full *f = (void *)k; if (f->map) syscall(11, f->map, (u64)k->size); syscall(3, k->fd); free(f); return 0; }
static void *see(const struct handle *k) { struct handle_full *f = (void *)k; if (!f->map) { long a = syscall(9, 0, (u64)k->size, 3, 1, k->fd, 0); if (a < 0 && a > -4096) return 0; f->map = (void *)a; } u64 s = 3; if (k->format != 0x21) syscall(16, k->fd, 0x40086200, &s); return f->map; }
static void unsee(const struct handle *k) { u64 s = 7; if (k->format != 0x21) syscall(16, k->fd, 0x40086200, &s); }
static void settle(int fence) { if (fence >= 0) { struct { int fd; short ev, rev; } p = {fence, 1, 0}; syscall(7, &p, 1, 1000); syscall(3, fence); } }
struct ycc { u8 *y, *cb, *cr; u64 ys, cs, step; u32 r[8]; };
static int seeY(const struct handle *k, struct ycc *o) { u8 *p = see(k); if (!p) return -22; memset(o, 0, sizeof *o); o->y = p; o->cb = p + (u64)k->stride * k->h; o->cr = o->cb + 1; o->ys = o->cs = k->stride; o->step = 2; return 0; }
#define A(x) _ZN7android22GraphicBufferAllocator##x
#define M(x) _ZN7android19GraphicBufferMapper##x
#define CH const struct handle *
FN(int, _ZN7android22GraphicBufferAllocator8allocateEjjijmPPK13native_handlePjmNSt3__112basic_stringIcNS6_11char_traitsIcEENS6_9allocatorIcEEEE, void *t, u32 w, u32 h, int f, u32 l, u64 u, struct handle **o, u32 *s) { return allocate(w, h, f, u, o, s); }
FN(int, _ZN7android22GraphicBufferAllocator8allocateEjjijmPPK13native_handlePjNSt3__112basic_stringIcNS6_11char_traitsIcEENS6_9allocatorIcEEEE, void *t, u32 w, u32 h, int f, u32 l, u64 u, struct handle **o, u32 *s) { return allocate(w, h, f, u, o, s); }
FN(int, _ZN7android22GraphicBufferAllocator17allocateRawHandleEjjijmPPK13native_handlePjNSt3__112basic_stringIcNS6_11char_traitsIcEENS6_9allocatorIcEEEE, void *t, u32 w, u32 h, int f, u32 l, u64 u, struct handle **o, u32 *s) { return allocate(w, h, f, u, o, s); }
FN(int, _ZN7android22GraphicBufferAllocator14allocateHelperEjjijmPPK13native_handlePjNSt3__112basic_stringIcNS6_11char_traitsIcEENS6_9allocatorIcEEEEb, void *t, u32 w, u32 h, int f, u32 l, u64 u, struct handle **o, u32 *s) { return allocate(w, h, f, u, o, s); }
FN(void *, _ZN7android22GraphicBufferAllocator8allocateERKNS0_17AllocationRequestE, u8 *ret, void *t, const u8 *q) { memset(ret, 0, 24); *(int *)ret = allocate(*(u32 *)(q + 4), *(u32 *)(q + 8), *(int *)(q + 12), *(u64 *)(q + 24), (void *)(ret + 8), (u32 *)(ret + 16)); return ret; }
FN(int, _ZN7android22GraphicBufferAllocator4freeEPK13native_handle, void *t, struct handle *h) { return drop(h); }
FN(void, _ZN7android22GraphicBufferAllocatorC1Ev, u64 *t) { t[0] = t[1] = 0; }
FN(void, _ZN7android22GraphicBufferAllocatorC2Ev, u64 *t) { t[0] = t[1] = 0; }
FN(u8, _ZNK7android22GraphicBufferAllocator25supportsAdditionalOptionsEv, void *t) { return 0; }
/* Some callers skip the mapper and ask the object inside it; slot 7 is "how big is a buffer's description". */
static int refuse(void) { return -38; }
static int inner_size(void *t, CH h, u32 *f, u32 *i) { *f = 1; *i = INTS; return 0; }
static void *inner_calls[64], *inner[2];
static void *inside(void) { if (!inner[0]) { for (int i = 0; i < 64; i++) inner_calls[i] = refuse; inner_calls[7] = inner_size; inner[0] = inner_calls; } return inner; }
FN(void, _ZN7android19GraphicBufferMapperC1Ev, u64 *t) { t[0] = (u64)inside(); *(u32 *)(t + 1) = 5; }
FN(void, _ZN7android19GraphicBufferMapperC2Ev, u64 *t) { t[0] = (u64)inside(); *(u32 *)(t + 1) = 5; }
FN(void, _ZN7android19GraphicBufferMapper10preloadHalEv, void) { }
FN(int, _ZN7android19GraphicBufferMapper12importBufferEPK13native_handlejjjimjPS3_, void *t, CH h, u32 w, u32 hh, u32 l, int f, u64 u, u32 s, struct handle **o) { if (h->magic != KITE) return -22; *o = copy(h); return 0; }
FN(int, _ZN7android19GraphicBufferMapper22importBufferNoValidateEPK13native_handlePS3_, void *t, CH h, struct handle **o) { if (h->magic != KITE) return -22; *o = copy(h); return 0; }
FN(int, _ZN7android19GraphicBufferMapper10freeBufferEPK13native_handle, void *t, struct handle *h) { return drop(h); }
FN(int, _ZN7android19GraphicBufferMapper4lockEPK13native_handlejRKNS_4RectEPPv, void *t, CH h, u32 u, void *r, void **o) { *o = see(h); return *o ? 0 : -22; }
FN(int, _ZN7android19GraphicBufferMapper9lockAsyncEPK13native_handlejRKNS_4RectEPPvi, void *t, CH h, u32 u, void *r, void **o, int fence) { settle(fence); *o = see(h); return *o ? 0 : -22; }
FN(int, _ZN7android19GraphicBufferMapper9lockAsyncEPK13native_handlemmRKNS_4RectEPPvi, void *t, CH h, u64 u, u64 v, void *r, void **o, int fence) { settle(fence); *o = see(h); return *o ? 0 : -22; }
FN(void *, _ZN7android19GraphicBufferMapper4lockEPK13native_handlelRKNS_4RectEONS_4base14unique_fd_implINS7_13DefaultCloserEEE, u8 *ret, void *t, CH h, long u, void *r, int *fence) { settle(*fence); *fence = -1; void *p = see(h); memset(ret, 0, 24); if (p) { *(void **)ret = p; *(int *)(ret + 8) = h->w ? h->stride / h->w : 0; *(int *)(ret + 12) = h->stride; } else { *(int *)ret = -22; *(int *)(ret + 16) = 1; } return ret; }
FN(void *, _ZN7android19GraphicBufferMapper9lockYCbCrEPK13native_handlelRKNS_4RectEONS_4base14unique_fd_implINS7_13DefaultCloserEEE, u8 *ret, void *t, CH h, long u, void *r, int *fence) { settle(*fence); *fence = -1; memset(ret, 0, 88); int e = seeY(h, (void *)ret); if (e) { *(int *)ret = e; *(int *)(ret + 80) = 1; } return ret; }
FN(int, _ZN7android19GraphicBufferMapper9lockYCbCrEPK13native_handlejRKNS_4RectEP13android_ycbcr, void *t, CH h, u32 u, void *r, void *o) { return seeY(h, o); }
FN(int, _ZN7android19GraphicBufferMapper14lockAsyncYCbCrEPK13native_handlejRKNS_4RectEP13android_ycbcri, void *t, CH h, u32 u, void *r, void *o, int fence) { settle(fence); return seeY(h, o); }
FN(int, _ZN7android19GraphicBufferMapper6unlockEPK13native_handlePNS_4base14unique_fd_implINS4_13DefaultCloserEEE, void *t, CH h, int *fence) { unsee(h); return 0; }
FN(int, _ZN7android19GraphicBufferMapper11isSupportedEjjijmPb, void *t, u32 w, u32 h, int f, u32 l, u64 u, u8 *o) { *o = (f == 0x21 || fourcc(f)) && l <= 1; return 0; }
#define ASK(name, type, value) FN(int, _ZN7android19GraphicBufferMapper##name, void *t, CH h, type *o) { *o = value; return 0; }
ASK(11getBufferIdEPK13native_handlePm, u64, h->id) ASK(8getWidthEPK13native_handlePm, u64, h->w) ASK(9getHeightEPK13native_handlePm, u64, h->h) ASK(13getLayerCountEPK13native_handlePm, u64, 1) ASK(8getUsageEPK13native_handlePm, u64, ((struct handle_full *)h)->usage)
ASK(17getAllocationSizeEPK13native_handlePm, u64, h->size) ASK(19getProtectedContentEPK13native_handlePm, u64, 0) ASK(20getPixelFormatFourCCEPK13native_handlePj, u32, h->fourcc) ASK(22getPixelFormatModifierEPK13native_handlePm, u64, 0)
ASK(9getStrideEPK13native_handlePj, u32, h->w) ASK(23getPixelFormatRequestedEPK13native_handlePNS_8hardware8graphics6common4V1_211PixelFormatE, int, h->format) ASK(12getDataspaceEPK13native_handlePNS_8hardware8graphics6common4V1_29DataspaceE, int, 0)
FN(int, _ZN7android19GraphicBufferMapper16getTransportSizeEPK13native_handlePjS4_, void *t, CH h, u32 *f, u32 *i) { *f = 1; *i = INTS; return 0; }
FN(int, _ZN7android19GraphicBufferMapper12setDataspaceEPK13native_handleNS_8hardware8graphics6common4V1_29DataspaceE, void *t, CH h, int d) { return 0; }
FN(int, _ZN7android19GraphicBufferMapper15getPlaneLayoutsEPK13native_handlePNSt3__16vectorIN4aidl7android8hardware8graphics6common11PlaneLayoutENS4_9allocatorISB_EEEE, void *t, CH h, void *o) { return -38; }
FN(void *, _ZN7android19GraphicBufferMapper15getPlaneLayoutsEPK13native_handle, u8 *ret, void *t, CH h) { memset(ret, 0, 32); *(int *)ret = -38; *(int *)(ret + 24) = 1; return ret; }

