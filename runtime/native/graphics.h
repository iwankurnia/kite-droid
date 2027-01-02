// What Android's drawing needs and a phone's maker would supply: memory for pictures (buffers.c), the driver
// for OpenGL ES (egl_driver.c, egl_config.c) and the windows it draws into (native_window.c). All of it uses
// the desktop's own Mesa, through the bridge (docs/bridge.md). docs/graphics.md says how it fits together.
#pragma once

#include <stdint.h>

#include "bionic.h"

#define kd_warn(...) __android_log_print(LOG_WARN, "kitedroid", __VA_ARGS__)

// --- Android's structures (frameworks/native/libs/nativewindow, libs/nativebase, system/core/libcutils) ---

struct native_handle {
    int version;  // the size of this head: 12
    int fd_count;
    int int_count;
    int data[];  // the files, then the numbers
};

struct native_base {
    int magic;
    int version;
    void *reserved[4];
    void (*acquire)(struct native_base *);
    void (*release)(struct native_base *);
};

// ANativeWindowBuffer, the part we read.
struct window_buffer {
    struct native_base common;
    int width;
    int height;
    int stride;
    int format;
    int usage_before_64_bits;
    uint64_t layers;
    void *reserved[1];
    const struct native_handle *handle;
    uint64_t usage;
};

// ANativeWindow
struct window {
    struct native_base common;
    uint32_t flags;
    int least_interval, most_interval;
    float dpi_across, dpi_down;
    long maker[4];
    int (*set_interval)(struct window *, int interval);
    int (*old_dequeue)(void);
    int (*old_lock)(void);
    int (*old_queue)(void);
    int (*query)(const struct window *, int what, int *value);
    int (*perform)(struct window *, int operation, ...);
    int (*old_cancel)(void);
    int (*dequeue)(struct window *, struct window_buffer **buffer, int *fence);
    int (*queue)(struct window *, struct window_buffer *buffer, int fence);
    int (*cancel)(struct window *, struct window_buffer *buffer, int fence);
};

// What a window is asked and told, by window.h's numbers.
// WIDTH and HEIGHT are the queue's; the DEFAULT ones what the app set, or else what the last buffer brought.
enum { WINDOW_WIDTH = 0, WINDOW_HEIGHT = 1 };
enum { WINDOW_DEFAULT_WIDTH = 6, WINDOW_DEFAULT_HEIGHT = 7, WINDOW_BUFFER_AGE = 13 };
enum {
    WINDOW_API_CONNECT = 13,
    WINDOW_API_DISCONNECT = 14,
    WINDOW_SET_TIME = 7,
    WINDOW_SET_USAGE = 30,
    WINDOW_SET_DEQUEUE_TIMEOUT = 37,
    API_MEDIA = 3,
};

// android_pixel_format_t
enum { RGBA_8888 = 1, RGBX_8888 = 2, RGB_565 = 4, BGRA_8888 = 5, RGBA_FP16 = 22, BLOB = 33,
       IMPLEMENTATION_DEFINED = 34, YUV_420_888 = 35, RGBA_1010102 = 43 };

// AHardwareBuffer_UsageFlags. The processor's are two fields of four bits, for reading and for writing.
enum { USED_BY_PROCESSOR = 0xff, USED_AS_TEXTURE = 0x100, USED_AS_TARGET = 0x200, USED_BY_ENCODER = 0x10000 };

// A window takes pictures only from whoever is connected to it. Decoders write plain rows, which the chip's
// copier and the processor both understand; the chip's own layouts can have parts that neither knows.
static inline void kd_window_connect_media(struct window *window) {
    window->perform(window, WINDOW_API_CONNECT, API_MEDIA);
    uint64_t usage = USED_BY_PROCESSOR | USED_AS_TEXTURE | USED_AS_TARGET;
    window->perform(window, WINDOW_SET_USAGE, usage);
}

// --- buffers.c ---

enum { MOST_PLANES = 4 };

// A picture's memory, as every native_handle of ours says it. One file, whatever the number of planes.
struct kd_buffer {
    struct native_handle head;
    int fd;
    // From here on numbers. The first is how a handle of ours is known.
    int magic;
    uint32_t id[2];  // the same in every copy of the handle; no other buffer of this process has it
    int width, height, format;
    int stride;       // in pixels
    int plain;        // shared memory: any program can map it, the chip cannot reach it
    uint32_t fourcc;  // the chip's name for the format; 0 where it has none
    uint32_t modifier[2];
    int planes;
    int offsets[MOST_PLANES];  // plain memory: where the pixels begin
    int pitches[MOST_PLANES];  // bytes from one row to the next
    uint32_t size[2];          // of the whole file
    uint32_t usage[2];
    uint32_t mapped[2];  // where this handle's holder has it, between lock and the handle's end
};

static inline uint64_t kd_whole(const uint32_t half[2]) {
    return half[0] | (uint64_t)half[1] << 32;
}

// The handle as ours, or NULL if it is somebody else's.
KD_EXPORT struct kd_buffer *kd_buffer_of(const struct native_handle *handle);

// The memory from the processor's side, or NULL. Never read the chip's own memory this way: T21.
KD_EXPORT void *kd_buffer_map(struct kd_buffer *buffer);

// A picture of 16 bits a pixel that the processor drew, once more with the 32 bits that the desktop takes
// (XB24, `width` rounded up to 64 pixels in a row, at the start of the file). 0 if the buffer is of another
// kind.
int kd_buffer_widen(struct kd_buffer *buffer);

// The buffer's memory as the desktop's side describes it: id, file, size, size, pitch, kind, modifier.
KD_EXPORT void kd_buffer_describe(const struct kd_buffer *buffer, int64_t *b);

// Waits on the processor until the picture behind the fence is drawn, and closes it. -1 is no fence.
KD_EXPORT void kd_fence_wait(int fence);

// --- egl_driver.c ---

typedef void *EGLDisplay, *EGLConfig, *EGLContext, *EGLSurface, *EGLImage, *EGLSync;
typedef intptr_t EGLAttrib;

// EGL's and GL's numbers (Khronos registry), as far as we look at them.
enum {
    EGL_SUCCESS = 0x3000,
    EGL_BAD_ALLOC = 0x3003,
    EGL_BAD_ATTRIBUTE = 0x3004,
    EGL_BAD_CONFIG = 0x3005,
    EGL_BAD_NATIVE_WINDOW = 0x300b,
    EGL_BAD_PARAMETER = 0x300c,
    EGL_BAD_SURFACE = 0x300d,
    EGL_BUFFER_SIZE = 0x3020,
    EGL_ALPHA_SIZE = 0x3021,
    EGL_BLUE_SIZE = 0x3022,
    EGL_GREEN_SIZE = 0x3023,
    EGL_RED_SIZE = 0x3024,
    EGL_DEPTH_SIZE = 0x3025,
    EGL_STENCIL_SIZE = 0x3026,
    EGL_CONFIG_ID = 0x3028,
    EGL_NATIVE_RENDERABLE = 0x302d,
    EGL_NATIVE_VISUAL_ID = 0x302e,
    EGL_NATIVE_VISUAL_TYPE = 0x302f,
    EGL_SAMPLES = 0x3031,
    EGL_SAMPLE_BUFFERS = 0x3032,
    EGL_SURFACE_TYPE = 0x3033,
    EGL_NONE = 0x3038,
    EGL_RENDERABLE_TYPE = 0x3040,
    EGL_EXTENSIONS = 0x3055,
    EGL_HEIGHT = 0x3056,
    EGL_WIDTH = 0x3057,
    EGL_DRAW = 0x3059,
    EGL_READ = 0x305a,
    EGL_NO_TEXTURE = 0x305c,
    EGL_TEXTURE_FORMAT = 0x3080,
    EGL_TEXTURE_TARGET = 0x3081,
    EGL_BACK_BUFFER = 0x3084,
    EGL_RENDER_BUFFER = 0x3086,
    EGL_SWAP_BEHAVIOR = 0x3093,
    EGL_BUFFER_DESTROYED = 0x3095,
    EGL_BUFFER_AGE_EXT = 0x313d,
    EGL_NATIVE_BUFFER_ANDROID = 0x3140,
    EGL_RECORDABLE_ANDROID = 0x3142,
    EGL_FRAMEBUFFER_TARGET_ANDROID = 0x3147,
    EGL_PBUFFER_BIT = 1,
    EGL_WINDOW_BIT = 4,
    EGL_OPENGL_ES_BIT = 1,
    EGL_OPENGL_ES2_BIT = 4,
};

// Mesa's functions that more than one of our files calls. Filled by kd_egl.
struct kd_egl {
    EGLDisplay display;
    int (*get_error)(void);
    unsigned (*choose_config)(EGLDisplay, const int *, EGLConfig *, int, int *);
    unsigned (*get_config_attrib)(EGLDisplay, EGLConfig, int, int *);
    const char *(*query_string)(EGLDisplay, int);
    void *(*get_proc_address)(const char *);
};

// Mesa's EGL with its display ready, started by the first call. NULL where it cannot be had, or where it
// would draw on the processor: Android does that better by itself.
const struct kd_egl *kd_egl(void);

// The function of that name as Android is to have it: ours, or Mesa's. NULL if there is none.
void *kd_graphics_find(const char *name);

// The ways in which the chip can lay out a picture that it draws and that others read. Gives their number.
int kd_layouts(uint32_t fourcc, uint64_t *into, int most);

// Reads a finished picture into RGBA rows of `width` pixels, the uppermost first. The chip copies it (T21).
// Any thread; no context of the caller's is touched. 0 if that failed.
int kd_picture_read(const struct kd_buffer *buffer, int fence, void *rgba);

// --- egl_config.c: what Android asks about the display and its kinds of surface ---

unsigned kd_choose_config(EGLDisplay display, const int *wanted, EGLConfig *into, int most, int *count);
unsigned kd_get_configs(EGLDisplay display, EGLConfig *into, int most, int *count);
unsigned kd_get_config_attrib(EGLDisplay display, EGLConfig config, int what, int *value);
const char *kd_query_string(EGLDisplay display, int what);

// --- native_window.c: a window's buffers, from the one who draws to the one who shows ---

struct kd_window;

// A finished picture. The buffer is the receiver's until kd_picture_release.
struct kd_picture {
    struct kd_buffer *buffer;
    int fence;  // drawn once this is signalled; -1: drawn already. The receiver closes it.
    void *image;
    struct kd_window *window;
    // The receiver's own: which picture of the window it is, from 1, and where it was last sent.
    long number, sent_in;
};

typedef void kd_show(void *receiver, struct kd_picture *picture);

// `show` is called for every picture, on a thread of the window's own. NULL if there is no memory.
struct kd_window *kd_window_open(int width, int height, kd_show *show, void *receiver);
// The same, where pictures have another end than the screen: `usage` says which, to whoever draws them.
struct kd_window *kd_window_open_as(int width, int height, uint64_t usage, kd_show *show, void *receiver);
struct window *kd_window_native(struct kd_window *window);
// The size of the pictures from the next one on.
void kd_window_resize(struct kd_window *window, int width, int height);
// Gives a picture back. fence: the desktop reads it until then; -1: it has finished.
void kd_picture_release(struct kd_picture *picture, int fence);
// The same, without a look for a picture that had to wait because all were taken: for a receiver that always
// has one to spare. 0 if the window is closing.
int kd_picture_return(struct kd_picture *picture, int fence);
// No picture is shown after this returns. Those that were not given back must not be used any more; whoever
// has one closes its fence.
void kd_window_close(struct kd_window *window);

// Gives HWUI's render thread a clock that works (frames.c), before the thread starts. NULL, or what failed.
const char *kd_frames_start(void);
