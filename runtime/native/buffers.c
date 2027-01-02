// The memory pictures live in: what Android calls gralloc. A phone's maker supplies it as a service and a
// library that only Android's vendor side can load; there is none here. libui asks for it through two
// classes, GraphicBufferAllocator and GraphicBufferMapper. This library is loaded before libui, so the
// methods below are found instead of libui's. The names are those the C++ compiler gave them; a std::string
// that is passed by value arrives as a pointer, and nobody here looks at it.
#include "bridge.h"
#include "graphics.h"

#define MAGIC 0x6b646266  // "kdbf"

enum { OK = 0, BAD_VALUE = -EINVAL, UNSUPPORTED = -38 };  // status_t: -ENOSYS is INVALID_OPERATION

// --- The chip's allocator ---

#define RENDER_NODE "/dev/dri/renderD128"
enum { O_RDWR = 2, O_CLOEXEC = 02000000 };
enum { GBM_RENDERING = 1 << 2, GBM_LINEAR = 1 << 4 };
static const uint64_t no_modifier = 0x00ffffffffffffff;  // DRM_FORMAT_MOD_INVALID: "as the driver likes"

// Written once, under the lock, by the first thread that needs a buffer; read by all of them after that.
static struct {
    pthread_mutex_t lock;
    int tried;
    void *device;
    void *(*create)(void *device, uint32_t width, uint32_t height, uint32_t format, uint32_t flags);
    void *(*create_laid_out)(void *device, uint32_t width, uint32_t height, uint32_t format,
                             const uint64_t *modifiers, unsigned count, uint32_t flags);
    void (*destroy)(void *object);
    int (*fd)(void *object);
    uint64_t (*modifier)(void *object);
    int (*planes)(void *object);
    uint64_t (*plane_handle)(void *object, int plane);
    uint32_t (*pitch)(void *object, int plane);
    uint32_t (*offset)(void *object, int plane);
} gbm;

static int start_gbm(void) {
    const struct {
        const char *name;
        void *into;
    } wanted[] = {
        {"gbm_bo_create", &gbm.create},
        {"gbm_bo_create_with_modifiers2", &gbm.create_laid_out},
        {"gbm_bo_destroy", &gbm.destroy},
        {"gbm_bo_get_fd", &gbm.fd},
        {"gbm_bo_get_modifier", &gbm.modifier},
        {"gbm_bo_get_plane_count", &gbm.planes},
        {"gbm_bo_get_handle_for_plane", &gbm.plane_handle},
        {"gbm_bo_get_stride_for_plane", &gbm.pitch},
        {"gbm_bo_get_offset", &gbm.offset},
    };
    int node = open(RENDER_NODE, O_RDWR | O_CLOEXEC);
    if (node < 0) return 0;  // no chip, or not for this app
    for (size_t i = 0; i < sizeof wanted / sizeof *wanted; i++) {
        void *function = kd_bridge_find("libgbm.so.1", wanted[i].name);
        if (function == NULL) {
            kd_warn("no graphics buffers: %s: %s", wanted[i].name, kd_bridge_problem());
            close(node);
            return 0;
        }
        memcpy(wanted[i].into, &function, sizeof function);
    }
    void *(*create_device)(int) = kd_bridge_find("libgbm.so.1", "gbm_create_device");
    gbm.device = create_device ? create_device(node) : NULL;
    if (gbm.device == NULL) {
        kd_warn("no graphics buffers: GBM does not take %s", RENDER_NODE);
        close(node);
    }
    return gbm.device != NULL;
}

static int has_chip(void) {
    pthread_mutex_lock(&gbm.lock);
    if (!gbm.tried) {
        gbm.tried = 1;
        start_gbm();
    }
    pthread_mutex_unlock(&gbm.lock);
    return gbm.device != NULL;
}

// --- Formats ---

#define FOURCC(a, b, c, d) ((uint32_t)(a) | (uint32_t)(b) << 8 | (uint32_t)(c) << 16 | (uint32_t)(d) << 24)

static const struct {
    int format;
    int bytes;  // a pixel's
    uint32_t fourcc;
} formats[] = {
    {RGBA_8888, 4, FOURCC('A', 'B', '2', '4')},
    {RGBX_8888, 4, FOURCC('X', 'B', '2', '4')},
    {RGB_565, 2, FOURCC('R', 'G', '1', '6')},
    {BGRA_8888, 4, FOURCC('A', 'R', '2', '4')},
    {RGBA_FP16, 8, FOURCC('A', 'B', '4', 'H')},
    {RGBA_1010102, 4, FOURCC('A', 'B', '3', '0')},
    {0x38, 1, FOURCC('R', '8', ' ', ' ')},  // R_8
    {BLOB, 1, 0},                           // bytes, for the processor alone
    {YUV_420_888, 1, 0},                    // the same: the chip's copier writes what it is to have as RGB
};

static int format_index(int format) {
    for (int i = 0; i < (int)(sizeof formats / sizeof *formats); i++)
        if (formats[i].format == format) return i;
    return -1;
}

// --- Making and giving back ---

struct kd_buffer *kd_buffer_of(const struct native_handle *handle) {
    struct kd_buffer *buffer = (struct kd_buffer *)handle;
    const int numbers = (sizeof *buffer - __builtin_offsetof(struct kd_buffer, magic)) / sizeof(int);
    if (handle == NULL || handle->fd_count != 1 || handle->int_count != numbers) return NULL;
    return buffer->magic == MAGIC ? buffer : NULL;
}

static void halves(uint32_t into[2], uint64_t whole) {
    into[0] = (uint32_t)whole;
    into[1] = (uint32_t)(whole >> 32);
}

static struct kd_buffer *new_handle(int width, int height, int format, uint64_t usage) {
    static uint64_t last_id;
    struct kd_buffer *buffer = calloc(1, sizeof *buffer);
    if (buffer == NULL) return NULL;
    buffer->head.version = sizeof buffer->head;
    buffer->head.fd_count = 1;
    buffer->head.int_count = (sizeof *buffer - __builtin_offsetof(struct kd_buffer, magic)) / sizeof(int);
    buffer->fd = -1;
    buffer->magic = MAGIC;
    halves(buffer->id, __atomic_add_fetch(&last_id, 1, __ATOMIC_RELAXED));
    buffer->width = width;
    buffer->height = height;
    buffer->format = format;
    halves(buffer->usage, usage);
    return buffer;
}

// Shared memory that nobody can shorten any more: whoever maps it could die of that (T80).
static int make_plain(struct kd_buffer *buffer, int bytes) {
    enum { MFD_CLOEXEC = 1, MFD_ALLOW_SEALING = 2, F_ADD_SEALS = 1033, SEAL_SEAL_SHRINK_GROW = 7 };
    buffer->plain = 1;
    // A whole number of 64 bytes, which the chip wants when the desktop hands it such rows. A blob has one.
    buffer->stride = buffer->format == BLOB ? buffer->width : (buffer->width + 63) & ~63;
    buffer->planes = 1;
    buffer->pitches[0] = buffer->stride * bytes;
    // Room for the same picture in the desktop's format: kd_buffer_widen.
    if (buffer->format == RGB_565) buffer->offsets[0] = 4 * buffer->stride * buffer->height;
    uint64_t size =
        (uint64_t)buffer->offsets[0] + (uint64_t)buffer->pitches[0] * (uint64_t)buffer->height;
    if (buffer->format == YUV_420_888) {  // NV12: the brightness, then the colours in pairs
        buffer->planes = 2;
        buffer->pitches[1] = buffer->pitches[0];
        buffer->offsets[1] = buffer->pitches[0] * ((buffer->height + 1) & ~1);
        size = (uint64_t)buffer->offsets[1] +
               (uint64_t)buffer->pitches[1] * (uint64_t)((buffer->height + 1) / 2);
    }
    halves(buffer->size, size);
    buffer->fd = memfd_create("kitedroid-picture", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    return buffer->fd >= 0 && ftruncate(buffer->fd, (long)size) == 0 &&
           fcntl(buffer->fd, F_ADD_SEALS, SEAL_SEAL_SHRINK_GROW) == 0;
}

static void *new_object(const struct kd_buffer *buffer, uint64_t usage) {
    uint32_t width = (uint32_t)buffer->width, height = (uint32_t)buffer->height;
    if (usage & USED_BY_PROCESSOR)  // rows, one after another: the only layout the processor understands
        return gbm.create(gbm.device, width, height, buffer->fourcc, GBM_LINEAR | GBM_RENDERING);
    uint64_t layouts[64];
    int count = kd_layouts(buffer->fourcc, layouts, 64);
    void *object = NULL;
    if (count > 0)
        object = gbm.create_laid_out(gbm.device, width, height, buffer->fourcc, layouts, (unsigned)count,
                                     GBM_RENDERING);
    return object ? object : gbm.create(gbm.device, width, height, buffer->fourcc, GBM_RENDERING);
}

static int make_for_chip(struct kd_buffer *buffer, int bytes, uint64_t usage) {
    void *object = new_object(buffer, usage);
    if (object == NULL) return 0;
    buffer->fd = gbm.fd(object);
    buffer->planes = gbm.planes(object);
    // A driver may call rows that were asked for as rows "as the driver likes"; they are rows all the same.
    uint64_t modifier = gbm.modifier(object);
    halves(buffer->modifier, modifier == no_modifier && (usage & USED_BY_PROCESSOR) ? 0 : modifier);
    int whole = buffer->fd >= 0 && buffer->planes >= 1 && buffer->planes <= MOST_PLANES;
    for (int i = 0; whole && i < buffer->planes; i++) {
        buffer->offsets[i] = (int)gbm.offset(object, i);
        buffer->pitches[i] = (int)gbm.pitch(object, i);
        // One file has to do for all planes. Every driver of Mesa's does it so for one picture.
        whole = (uint32_t)gbm.plane_handle(object, i) == (uint32_t)gbm.plane_handle(object, 0);
    }
    buffer->stride = buffer->pitches[0] / bytes;
    halves(buffer->size, (uint64_t)buffer->pitches[0] * (uint64_t)buffer->height);
    // The file keeps the memory; the object is only the way it was asked for.
    gbm.destroy(object);
    return whole;
}

static void free_handle(struct kd_buffer *buffer) {
    void *mapped = (void *)kd_whole(buffer->mapped);
    if (mapped != NULL) munmap(mapped, kd_whole(buffer->size));
    if (buffer->fd >= 0) close(buffer->fd);
    free(buffer);
}

static int allocate(uint32_t width, uint32_t height, int format, uint32_t layers, uint64_t usage,
                    const struct native_handle **into, uint32_t *stride) {
    *into = NULL;
    *stride = 0;
    // Android asks for nothing at all where it means one pixel (GraphicBufferAllocator.cpp does the same).
    if (width == 0 || height == 0) width = height = 1;
    if (format == 3) format = RGBX_8888;  // RGB without a fourth byte: no chip draws that
    // "Whatever the camera and the chip like best": our camera writes RGB for the chip.
    if (format == IMPLEMENTATION_DEFINED) format = RGBX_8888;
    // The desktop takes no 16 bits a pixel. What only the chip touches can have 32 without anybody noticing.
    int narrow = format == RGB_565 && (usage & USED_AS_TARGET) && !(usage & USED_BY_PROCESSOR) && has_chip();
    int kind = format_index(narrow ? RGBX_8888 : format);
    if (kind < 0 || layers > 1 || width > (format == BLOB ? 1u << 30 : 16384) || height > 16384) {
        kd_warn("no buffer of format %#x, %u x %u, %u layers", format, width, height, layers);
        return UNSUPPORTED;
    }
    struct kd_buffer *buffer = new_handle((int)width, (int)height, format, usage);
    if (buffer == NULL) return -12;  // NO_MEMORY
    buffer->fourcc = formats[kind].fourcc;
    // What only the processor touches gets memory that is fast for it, whatever the chip is (T21).
    int for_processor = (usage & USED_BY_PROCESSOR) && !(usage & (USED_AS_TEXTURE | USED_AS_TARGET));
    int made = formats[kind].fourcc == 0 || for_processor || !has_chip()
                   ? make_plain(buffer, formats[kind].bytes)
                   : make_for_chip(buffer, formats[kind].bytes, usage);
    if (!made) {
        kd_warn("no memory for a buffer of %u x %u, format %#x, usage %#lx", width, height, format, usage);
        free_handle(buffer);
        return -12;
    }
    *into = &buffer->head;
    *stride = (uint32_t)buffer->stride;
    return OK;
}

// --- The processor's side ---

static void wait_until_passed(int fence) {
    enum { POLLIN = 1 };
    if (fence < 0) return;
    struct pollfd file = {.fd = fence, .events = POLLIN};
    while (poll(&file, 1, -1) < 0 && errno == 4) {
    }  // EINTR
}

KD_EXPORT void kd_fence_wait(int fence) {
    wait_until_passed(fence);
    if (fence >= 0) close(fence);
}

KD_EXPORT void kd_buffer_describe(const struct kd_buffer *buffer, int64_t *b) {
    b[0] = buffer->id[0];
    b[1] = buffer->id[1];
    b[2] = buffer->fd;
    b[3] = buffer->width;
    b[4] = buffer->height;
    b[5] = (int64_t)buffer->stride * 4;
    b[6] = buffer->fourcc;
    b[7] = buffer->size[0];
    b[8] = buffer->size[1];
    b[9] = buffer->modifier[0];
    b[10] = buffer->modifier[1];
    b[11] = buffer->plain;
    if (buffer->format == YUV_420_888) {
        b[5] = buffer->pitches[0];
        b[6] = FOURCC('N', 'V', '1', '2');
    }
}

KD_EXPORT void *kd_buffer_map(struct kd_buffer *buffer) {
    enum { PROT_READ_WRITE = 3, MAP_SHARED = 1 };
    void *at = (void *)kd_whole(buffer->mapped);
    if (at != NULL) return (char *)at + (buffer->plain ? buffer->offsets[0] : 0);
    if (!buffer->plain && kd_whole(buffer->modifier) != 0) {
        kd_warn("a buffer was made for the chip alone, and the processor asks for it");
        return NULL;
    }
    at = mmap(NULL, kd_whole(buffer->size), PROT_READ_WRITE, MAP_SHARED, buffer->fd, 0);
    if (at == (void *)-1) return NULL;
    halves(buffer->mapped, (uint64_t)at);
    return kd_buffer_map(buffer);
}

int kd_buffer_widen(struct kd_buffer *buffer) {
    if (!buffer->plain || buffer->format != RGB_565) return 0;
    const uint16_t *from = kd_buffer_map(buffer);
    if (from == NULL) return 0;
    uint32_t *into = (uint32_t *)((char *)from - buffer->offsets[0]);
    for (int row = 0; row < buffer->height; row++, from += buffer->stride, into += buffer->stride) {
        for (int i = 0; i < buffer->width; i++) {
            uint32_t red = from[i] >> 11, green = from[i] >> 5 & 63, blue = from[i] & 31;
            // The upper bits again below: full stays full.
            into[i] = 0xff000000 | (blue << 3 | blue >> 2) << 16 | (green << 2 | green >> 4) << 8 |
                      (red << 3 | red >> 2);
        }
    }
    return 1;
}

// The kernel moves what the chip and the processor each still have in their caches.
static void tell_kernel(const struct kd_buffer *buffer, uint64_t what) {
    enum { DMA_BUF_IOCTL_SYNC = 0x40086200 };
    if (!buffer->plain) ioctl(buffer->fd, DMA_BUF_IOCTL_SYNC, &what);
}

static int lock_buffer(const struct native_handle *handle, void **at, int fence) {
    kd_fence_wait(fence);
    struct kd_buffer *buffer = kd_buffer_of(handle);
    *at = buffer ? kd_buffer_map(buffer) : NULL;
    if (*at == NULL) return BAD_VALUE;
    tell_kernel(buffer, 3);  // starts to read and write
    return OK;
}

// --- GraphicBufferAllocator ---

#define METHOD(result, name, mangled, ...)                \
    KD_EXPORT result name(__VA_ARGS__) __asm__(mangled); \
    KD_EXPORT result name(__VA_ARGS__)
#define UNUSED __attribute__((unused))
#define ALLOCATOR "_ZN7android22GraphicBufferAllocator"
#define MAPPER "_ZN7android19GraphicBufferMapper"
#define STRING "NSt3__112basic_stringIcNS"
#define HANDLE "EPK13native_handle"

// The object behind both classes, for the few methods that are libui's own: each asks it, through its table,
// and is told that this cannot be done. libui has the methods for a newer or older phone the same way.
static long refuse(void) {
    return UNSUPPORTED;
}
#define FOUR refuse, refuse, refuse, refuse
#define SIXTEEN FOUR, FOUR, FOUR, FOUR
static long (*const refusing_table[])(void) = {SIXTEEN, SIXTEEN, SIXTEEN, SIXTEEN};
static const struct {
    long (*const *table)(void);
} refusing = {refusing_table};

struct allocator {
    void *mapper;
    const void *inner;
};

struct mapper {
    const void *inner;
    int version;
};

static void start_allocator(struct allocator *self) {
    self->mapper = NULL;
    self->inner = &refusing;
}

METHOD(void, allocator_start_1, ALLOCATOR "C1Ev", struct allocator *self) {
    start_allocator(self);
}

METHOD(void, allocator_start_2, ALLOCATOR "C2Ev", struct allocator *self) {
    start_allocator(self);
}

METHOD(int, allocator_allocate, ALLOCATOR "8allocateEjjijmPPK13native_handlePj"
       STRING "6_11char_traitsIcEENS6_9allocatorIcEEEE",
       UNUSED void *self, uint32_t width, uint32_t height, int format, uint32_t layers, uint64_t usage,
       const struct native_handle **into, uint32_t *stride) {
    return allocate(width, height, format, layers, usage, into, stride);
}

METHOD(int, allocator_allocate_named, ALLOCATOR "8allocateEjjijmPPK13native_handlePjm"
       STRING "6_11char_traitsIcEENS6_9allocatorIcEEEE",
       UNUSED void *self, uint32_t width, uint32_t height, int format, uint32_t layers, uint64_t usage,
       const struct native_handle **into, uint32_t *stride) {
    return allocate(width, height, format, layers, usage, into, stride);
}

METHOD(int, allocator_allocate_raw, ALLOCATOR "17allocateRawHandleEjjijmPPK13native_handlePj"
       STRING "6_11char_traitsIcEENS6_9allocatorIcEEEE",
       UNUSED void *self, uint32_t width, uint32_t height, int format, uint32_t layers, uint64_t usage,
       const struct native_handle **into, uint32_t *stride) {
    return allocate(width, height, format, layers, usage, into, stride);
}

struct request {
    int import;
    uint32_t width, height;
    int format;
    uint32_t layers;
    uint64_t usage;
};

struct result {
    int status;
    const struct native_handle *handle;
    uint32_t stride;
};

// The result is larger than two registers, so the caller says where it goes: the hidden first argument.
METHOD(struct result, allocator_allocate_request, ALLOCATOR "8allocateERKNS0_17AllocationRequestE",
       UNUSED void *self, const struct request *request) {
    struct result result;
    result.status = allocate(request->width, request->height, request->format, request->layers,
                             request->usage, &result.handle, &result.stride);
    return result;
}

METHOD(int, allocator_free, ALLOCATOR "4free" HANDLE, UNUSED void *self, const struct native_handle *handle) {
    struct kd_buffer *buffer = kd_buffer_of(handle);
    if (buffer == NULL) return BAD_VALUE;
    free_handle(buffer);
    return OK;
}

// Not a list of what is offered, but whether there is one.
METHOD(unsigned, allocator_options, "_ZNK7android22GraphicBufferAllocator25supportsAdditionalOptionsEv",
       UNUSED void *self) {
    return 0;
}

// --- GraphicBufferMapper ---

METHOD(void, mapper_preload, MAPPER "10preloadHalEv", void) {
}

static void start_mapper(struct mapper *self) {
    self->inner = &refusing;
    // GRALLOC_3. From 4 on libui asks for a buffer's planes as a C++ vector before it locks one; with 3 the
    // lock itself says how long pixels and rows are.
    self->version = 3;
}

METHOD(void, mapper_start_1, MAPPER "C1Ev", struct mapper *self) {
    start_mapper(self);
}

METHOD(void, mapper_start_2, MAPPER "C2Ev", struct mapper *self) {
    start_mapper(self);
}

// A copy of the handle, with a file of its own, for whoever got one from somebody else.
static int import(const struct native_handle *handle, const struct native_handle **into) {
    enum { F_DUPFD_CLOEXEC = 1030 };
    const struct kd_buffer *from = kd_buffer_of(handle);
    struct kd_buffer *copy = from ? calloc(1, sizeof *copy) : NULL;
    if (copy == NULL) return BAD_VALUE;
    memcpy(copy, from, sizeof *copy);
    copy->mapped[0] = copy->mapped[1] = 0;
    copy->fd = fcntl(from->fd, F_DUPFD_CLOEXEC, 0);
    if (copy->fd < 0) {
        free(copy);
        return BAD_VALUE;
    }
    *into = &copy->head;
    return OK;
}

METHOD(int, mapper_import, MAPPER "12importBufferEPK13native_handlejjjimjPS3_", UNUSED void *self,
       const struct native_handle *handle, UNUSED uint32_t width, UNUSED uint32_t height,
       UNUSED uint32_t layers, UNUSED int format, UNUSED uint64_t usage, UNUSED uint32_t stride,
       const struct native_handle **into) {
    return import(handle, into);
}

METHOD(int, mapper_import_unchecked, MAPPER "22importBufferNoValidateEPK13native_handlePS3_",
       UNUSED void *self, const struct native_handle *handle, const struct native_handle **into) {
    return import(handle, into);
}

METHOD(int, mapper_free, MAPPER "10freeBuffer" HANDLE,
       UNUSED void *self, const struct native_handle *handle) {
    return allocator_free(NULL, handle);
}

METHOD(void, mapper_transport, MAPPER "16getTransportSizeEPK13native_handlePjS4_", UNUSED void *self,
       const struct native_handle *handle, uint32_t *files, uint32_t *numbers) {
    *files = handle ? (uint32_t)handle->fd_count : 0;
    *numbers = handle ? (uint32_t)handle->int_count : 0;
}

METHOD(int, mapper_lock, MAPPER "4lockEPK13native_handlejRKNS_4RectEPPv", UNUSED void *self,
       const struct native_handle *handle, UNUSED uint32_t usage, UNUSED const void *area, void **at) {
    return lock_buffer(handle, at, -1);
}

METHOD(int, mapper_lock_async, MAPPER "9lockAsyncEPK13native_handlejRKNS_4RectEPPvi", UNUSED void *self,
       const struct native_handle *handle, UNUSED uint32_t usage, UNUSED const void *area, void **at,
       int fence) {
    return lock_buffer(handle, at, fence);
}

METHOD(int, mapper_lock_async_both, MAPPER "9lockAsyncEPK13native_handlemmRKNS_4RectEPPvi",
       UNUSED void *self, const struct native_handle *handle, UNUSED uint64_t writer,
       UNUSED uint64_t reader, UNUSED const void *area, void **at, int fence) {
    return lock_buffer(handle, at, fence);
}

// What the call above has become in Android 17, and all of libui's own code uses: base::expected, which is
// either the place or an error of the mapper's, and says which at its end.
struct lock_result {
    union {
        struct {
            void *at;
            int pixel, row;  // bytes
        } value;
        int error;
    } either;
    unsigned is_error;
};

METHOD(struct lock_result, mapper_lock_17,
       MAPPER "4lockEPK13native_handlelRKNS_4RectEONS_4base14unique_fd_implINS7_13DefaultCloserEEE",
       UNUSED void *self, const struct native_handle *handle, UNUSED int64_t usage, UNUSED const void *area,
       const int *fence) {
    enum { BAD_BUFFER = 2 };
    struct lock_result result = {.either.value = {NULL, -1, -1}};
    // It stays the caller's, who closes it: Bionic knows whose each file is, and complains of anybody else.
    wait_until_passed(*fence);
    if (lock_buffer(handle, &result.either.value.at, -1) != OK) {
        result.either.error = BAD_BUFFER;
        result.is_error = 1;
        return result;
    }
    const struct kd_buffer *buffer = kd_buffer_of(handle);
    result.either.value.row = buffer->pitches[0];
    result.either.value.pixel = buffer->pitches[0] / buffer->stride;
    return result;
}

// android_ycbcr (system/core, libsystem/include/system/graphics.h)
struct yuv_planes {
    void *brightness, *blue, *red;
    size_t row, colour_row, colour_pixel;
    uint32_t reserved[8];
};

static int lock_yuv(const struct native_handle *handle, struct yuv_planes *into) {
    void *at;
    struct kd_buffer *buffer = kd_buffer_of(handle);
    // Not a fault: Android asks this first of a picture of a kind it does not know.
    if (buffer == NULL || buffer->format != YUV_420_888) return BAD_VALUE;
    if (lock_buffer(handle, &at, -1) != OK) return BAD_VALUE;
    char *colours = (char *)at + buffer->offsets[1];
    *into = (struct yuv_planes){.brightness = at, .blue = colours, .red = colours + 1,
                                .row = (size_t)buffer->pitches[0], .colour_row = (size_t)buffer->pitches[1],
                                .colour_pixel = 2};
    return OK;
}

METHOD(int, mapper_lock_yuv, MAPPER "9lockYCbCrEPK13native_handlejRKNS_4RectEP13android_ycbcr",
       UNUSED void *self, const struct native_handle *handle, UNUSED uint32_t usage, UNUSED const void *area,
       struct yuv_planes *into) {
    return lock_yuv(handle, into);
}

METHOD(int, mapper_lock_yuv_async, MAPPER "14lockAsyncYCbCrEPK13native_handlejRKNS_4RectEP13android_ycbcri",
       UNUSED void *self, const struct native_handle *handle, UNUSED uint32_t usage, UNUSED const void *area,
       struct yuv_planes *into, int fence) {
    kd_fence_wait(fence);
    return lock_yuv(handle, into);
}

struct lock_yuv_result {
    union {
        struct yuv_planes value;
        int error;
    } either;
    unsigned is_error;
};

METHOD(struct lock_yuv_result, mapper_lock_yuv_17,
       MAPPER "9lockYCbCrEPK13native_handlelRKNS_4RectEONS_4base14unique_fd_implINS7_13DefaultCloserEEE",
       UNUSED void *self, const struct native_handle *handle, UNUSED int64_t usage, UNUSED const void *area,
       const int *fence) {
    struct lock_yuv_result result = {.is_error = 0};
    wait_until_passed(*fence);
    if (lock_yuv(handle, &result.either.value) != OK) {
        result.either.error = UNSUPPORTED;
        result.is_error = 1;
    }
    return result;
}

// `fence` is a unique_fd that the caller holds: -1 says that the processor has finished already.
METHOD(int, mapper_unlock, MAPPER "6unlockEPK13native_handlePNS_4base14unique_fd_implINS4_13DefaultCloserEEE",
       UNUSED void *self, const struct native_handle *handle, int *fence) {
    struct kd_buffer *buffer = kd_buffer_of(handle);
    if (buffer == NULL) return BAD_VALUE;
    if (fence != NULL) *fence = -1;
    tell_kernel(buffer, 7);  // has finished
    return OK;
}

METHOD(int, mapper_supported, MAPPER "11isSupportedEjjijmPb", UNUSED void *self, UNUSED uint32_t width,
       UNUSED uint32_t height, int format, uint32_t layers, UNUSED uint64_t usage, _Bool *supported) {
    *supported = (format_index(format) >= 0 || format == IMPLEMENTATION_DEFINED) && layers <= 1;
    return OK;
}

// What a buffer can be asked: each answer is one of the handle's numbers.
#define ANSWER(name, mangled, type, value)                                                         \
    METHOD(int, name, MAPPER mangled, UNUSED void *self, const struct native_handle *handle, type *into) { \
        const struct kd_buffer *buffer = kd_buffer_of(handle);                                     \
        if (buffer == NULL) return BAD_VALUE;                                                      \
        *into = (type)(value);                                                                     \
        return OK;                                                                                 \
    }

ANSWER(mapper_id, "11getBufferId" HANDLE "Pm", uint64_t, kd_whole(buffer->id))
ANSWER(mapper_width, "8getWidth" HANDLE "Pm", uint64_t, buffer->width)
ANSWER(mapper_height, "9getHeight" HANDLE "Pm", uint64_t, buffer->height)
ANSWER(mapper_stride, "9getStride" HANDLE "Pj", uint32_t, buffer->stride)
ANSWER(mapper_layers, "13getLayerCount" HANDLE "Pm", uint64_t, 1)
ANSWER(mapper_usage, "8getUsage" HANDLE "Pm", uint64_t, kd_whole(buffer->usage))
ANSWER(mapper_size, "17getAllocationSize" HANDLE "Pm", uint64_t, kd_whole(buffer->size))
ANSWER(mapper_protected, "19getProtectedContent" HANDLE "Pm", uint64_t, 0)
ANSWER(mapper_fourcc, "20getPixelFormatFourCC" HANDLE "Pj", uint32_t, buffer->fourcc)
ANSWER(mapper_modifier, "22getPixelFormatModifier" HANDLE "Pm", uint64_t,
       buffer->plain ? no_modifier : kd_whole(buffer->modifier))
ANSWER(mapper_format, "23getPixelFormatRequested" HANDLE "PNS_8hardware8graphics6common4V1_211PixelFormatE",
       int, buffer->format)
ANSWER(mapper_dataspace, "12getDataspace" HANDLE "PNS_8hardware8graphics6common4V1_29DataspaceE", int, 0)

// The colours' meaning travels with each picture; nobody here reads it from the buffer.
METHOD(int, mapper_set_dataspace,
       MAPPER "12setDataspace" HANDLE "NS_8hardware8graphics6common4V1_29DataspaceE",
       UNUSED void *self, UNUSED const struct native_handle *handle, UNUSED int dataspace) {
    return OK;
}
