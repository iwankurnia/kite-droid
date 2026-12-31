// OpenGL ES for Android, drawn by the desktop's Mesa. libEGL asks for a driver by name and gets
// egl_entry.c's one function, which asks kd_graphics_find here: most functions are Mesa's own, behind the
// bridge. Ours are those that have to do with surfaces.
//
// Mesa never hears of a surface. Its contexts are made current without one, and every surface of Android's is
// a set of framebuffer objects of ours: one for each buffer of a window, one alone for a surface off the
// screen (T14: a second real one loses its drawing). "Framebuffer 0" is then the object of the buffer that is
// drawn into just now, and whoever asks which one is bound is told 0.
#include "bridge.h"
#include "graphics.h"

#define UNUSED __attribute__((unused))

// GL's numbers (Khronos registry)
enum {
    GL_BACK = 0x405,
    GL_COLOR = 0x1800,
    GL_DEPTH = 0x1801,
    GL_STENCIL = 0x1802,
    GL_RGBA = 0x1908,
    GL_UNSIGNED_BYTE = 0x1401,
    GL_PACK_ALIGNMENT = 0x0d05,
    GL_RGB565 = 0x8d62,
    GL_RGBA8 = 0x8058,
    GL_RGB8 = 0x8051,
    GL_RGB10_A2 = 0x8059,
    GL_RGBA16F = 0x881a,
    GL_DEPTH24_STENCIL8 = 0x88f0,
    GL_FRAMEBUFFER_DEFAULT = 0x8218,
    GL_DEPTH_STENCIL_ATTACHMENT = 0x821a,
    GL_READ_FRAMEBUFFER = 0x8ca8,
    GL_DRAW_FRAMEBUFFER = 0x8ca9,
    GL_DRAW_FRAMEBUFFER_BINDING = 0x8ca6,
    GL_RENDERBUFFER_BINDING = 0x8ca7,
    GL_READ_FRAMEBUFFER_BINDING = 0x8caa,
    GL_ATTACHMENT_OBJECT_TYPE = 0x8cd0,
    GL_FRAMEBUFFER_COMPLETE = 0x8cd5,
    GL_COLOR_ATTACHMENT0 = 0x8ce0,
    GL_DEPTH_ATTACHMENT = 0x8d00,
    GL_STENCIL_ATTACHMENT = 0x8d20,
    GL_FRAMEBUFFER = 0x8d40,
    GL_RENDERBUFFER = 0x8d41,
    GL_FRAMEBUFFER_FLIP_Y_MESA = 0x8bbb,
};

// Mesa's functions that only this file calls. Written once by kd_egl.
static struct {
    EGLDisplay (*get_platform_display)(unsigned platform, void *native, const EGLAttrib *);
    unsigned (*initialize)(EGLDisplay, int *, int *);
    unsigned (*make_current)(EGLDisplay, EGLSurface, EGLSurface, EGLContext);
    EGLContext (*create_context)(EGLDisplay, EGLConfig, EGLContext, const int *);
    unsigned (*destroy_context)(EGLDisplay, EGLContext);
    EGLImage (*create_image)(EGLDisplay, EGLContext, unsigned, void *, const int *);
    unsigned (*destroy_image)(EGLDisplay, EGLImage);
    EGLSync (*create_sync)(EGLDisplay, unsigned, const int *);
    unsigned (*destroy_sync)(EGLDisplay, EGLSync);
    int (*client_wait_sync)(EGLDisplay, EGLSync, int, uint64_t);
    // These four are NULL where Mesa does not have them.
    int (*wait_sync)(EGLDisplay, EGLSync, int);
    int (*sync_file)(EGLDisplay, EGLSync);
    unsigned (*layouts)(EGLDisplay, int, int, uint64_t *, unsigned *, int *);
    void (*set_parameter)(unsigned, unsigned, int);

    void (*bind_framebuffer)(unsigned, unsigned);
    void (*bind_renderbuffer)(unsigned, unsigned);
    unsigned (*check_framebuffer)(unsigned);
    unsigned (*client_wait_gl)(void *, unsigned, uint64_t);
    void (*delete_framebuffers)(int, const unsigned *);
    void (*delete_renderbuffers)(int, const unsigned *);
    void (*discard)(unsigned, int, const unsigned *);
    void (*draw_buffers)(int, const unsigned *);
    void (*finish)(void);
    void (*flush)(void);
    void (*framebuffer_renderbuffer)(unsigned, unsigned, unsigned, unsigned);
    void (*gen_framebuffers)(int, unsigned *);
    void (*gen_renderbuffers)(int, unsigned *);
    void (*get_attachment)(unsigned, unsigned, unsigned, int *);
    void (*get_integer)(unsigned, int *);
    void (*image_to_renderbuffer)(unsigned, EGLImage);
    void (*invalidate)(unsigned, int, const unsigned *);
    void (*invalidate_part)(unsigned, int, const unsigned *, int, int, int, int);
    void (*pixel_store)(unsigned, int);
    void (*read_buffer)(unsigned);
    void (*read_pixels)(int, int, int, int, unsigned, unsigned, void *);
    void (*renderbuffer_storage)(unsigned, unsigned, int, int);
    void (*scissor)(int, int, int, int);
    void (*viewport)(int, int, int, int);
} mesa;

static const struct {
    const char *name;
    void *into;
    int needed;
} functions[] = {
    {"eglInitialize", &mesa.initialize, 1},
    {"eglMakeCurrent", &mesa.make_current, 1},
    {"eglCreateContext", &mesa.create_context, 1},
    {"eglDestroyContext", &mesa.destroy_context, 1},
    {"eglCreateImageKHR", &mesa.create_image, 1},
    {"eglDestroyImageKHR", &mesa.destroy_image, 1},
    {"eglCreateSyncKHR", &mesa.create_sync, 1},
    {"eglDestroySyncKHR", &mesa.destroy_sync, 1},
    {"eglClientWaitSyncKHR", &mesa.client_wait_sync, 1},
    {"eglWaitSyncKHR", &mesa.wait_sync, 0},
    {"eglDupNativeFenceFDANDROID", &mesa.sync_file, 0},
    {"eglQueryDmaBufModifiersEXT", &mesa.layouts, 0},
    {"glFramebufferParameteriMESA", &mesa.set_parameter, 1},
    {"glBindFramebuffer", &mesa.bind_framebuffer, 1},
    {"glBindRenderbuffer", &mesa.bind_renderbuffer, 1},
    {"glCheckFramebufferStatus", &mesa.check_framebuffer, 1},
    {"glClientWaitSync", &mesa.client_wait_gl, 1},
    {"glDeleteFramebuffers", &mesa.delete_framebuffers, 1},
    {"glDeleteRenderbuffers", &mesa.delete_renderbuffers, 1},
    {"glDiscardFramebufferEXT", &mesa.discard, 1},
    {"glDrawBuffers", &mesa.draw_buffers, 1},
    {"glFinish", &mesa.finish, 1},
    {"glFlush", &mesa.flush, 1},
    {"glFramebufferRenderbuffer", &mesa.framebuffer_renderbuffer, 1},
    {"glGenFramebuffers", &mesa.gen_framebuffers, 1},
    {"glGenRenderbuffers", &mesa.gen_renderbuffers, 1},
    {"glGetFramebufferAttachmentParameteriv", &mesa.get_attachment, 1},
    {"glGetIntegerv", &mesa.get_integer, 1},
    {"glEGLImageTargetRenderbufferStorageOES", &mesa.image_to_renderbuffer, 1},
    {"glInvalidateFramebuffer", &mesa.invalidate, 1},
    {"glInvalidateSubFramebuffer", &mesa.invalidate_part, 1},
    {"glPixelStorei", &mesa.pixel_store, 1},
    {"glReadBuffer", &mesa.read_buffer, 1},
    {"glReadPixels", &mesa.read_pixels, 1},
    {"glRenderbufferStorage", &mesa.renderbuffer_storage, 1},
    {"glScissor", &mesa.scissor, 1},
    {"glViewport", &mesa.viewport, 1},
};

// --- Starting Mesa ---

static int has_word(const char *list, const char *word) {
    size_t length = strlen(word);
    for (const char *at = list; at != NULL && (at = strstr(at, word)) != NULL; at += length)
        if ((at == list || at[-1] == ' ') && (at[length] == ' ' || at[length] == '\0')) return 1;
    return 0;
}

static int start_mesa(struct kd_egl *egl) {
    enum { SURFACELESS = 0x31dd, O_RDWR = 2, O_CLOEXEC = 02000000 };
    // Without a chip Mesa would draw on the processor, into memory nobody else can be given.
    int node = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
    if (node < 0) return 0;
    close(node);
    egl->get_proc_address = kd_bridge_find("libEGL.so.1", "eglGetProcAddress");
    if (egl->get_proc_address == NULL) {
        kd_warn("no driver for the graphics chip: %s", kd_bridge_problem());
        return 0;
    }
    const struct {
        const char *name;
        void *into;
    } shared[] = {
        {"eglGetError", &egl->get_error},
        {"eglChooseConfig", &egl->choose_config},
        {"eglGetConfigAttrib", &egl->get_config_attrib},
        {"eglQueryString", &egl->query_string},
        {"eglGetPlatformDisplay", &mesa.get_platform_display},
    };
    for (size_t i = 0; i < sizeof shared / sizeof *shared; i++) {
        void *function = kd_bridge_find("libEGL.so.1", shared[i].name);
        if (function == NULL) {
            kd_warn("no driver for the graphics chip: %s", kd_bridge_problem());
            return 0;
        }
        memcpy(shared[i].into, &function, sizeof function);
    }
    for (size_t i = 0; i < sizeof functions / sizeof *functions; i++) {
        void *function = kd_bridge_wrap(egl->get_proc_address(functions[i].name));
        if (function == NULL && functions[i].needed) {
            kd_warn("no driver for the graphics chip: Mesa has no %s", functions[i].name);
            return 0;
        }
        memcpy(functions[i].into, &function, sizeof function);
    }
    EGLDisplay display = mesa.get_platform_display(SURFACELESS, NULL, NULL);
    if (display == NULL || !mesa.initialize(display, NULL, NULL)) {
        kd_warn("no driver for the graphics chip: Mesa does not start (EGL error %#x)", egl->get_error());
        return 0;
    }
    const char *has = egl->query_string(display, EGL_EXTENSIONS);
    static const char *const wanted[] = {"EGL_KHR_surfaceless_context", "EGL_EXT_image_dma_buf_import"};
    for (size_t i = 0; i < sizeof wanted / sizeof *wanted; i++)
        if (!has_word(has, wanted[i])) {
            kd_warn("no driver for the graphics chip: this one has no %s", wanted[i]);
            return 0;
        }
    // The library's front (GLVND) gives an address for every name, whether the driver has it or not.
    if (!has_word(has, "EGL_ANDROID_native_fence_sync")) mesa.sync_file = NULL;
    if (!has_word(has, "EGL_KHR_wait_sync")) mesa.wait_sync = NULL;
    if (!has_word(has, "EGL_EXT_image_dma_buf_import_modifiers")) mesa.layouts = NULL;
    egl->display = display;
    return 1;
}

const struct kd_egl *kd_egl(void) {
    // Written once, under the lock, by the first thread that draws.
    static pthread_mutex_t lock;
    static struct kd_egl egl;
    static int state;  // 0: not tried, 1: ready, -1: there is none
    int now = __atomic_load_n(&state, __ATOMIC_ACQUIRE);
    if (now == 0) {
        pthread_mutex_lock(&lock);
        now = state;
        if (now == 0) {
            now = start_mesa(&egl) ? 1 : -1;
            __atomic_store_n(&state, now, __ATOMIC_RELEASE);
        }
        pthread_mutex_unlock(&lock);
    }
    return now > 0 ? &egl : NULL;
}

int kd_layouts(uint32_t fourcc, uint64_t *into, int most) {
    const struct kd_egl *egl = kd_egl();
    unsigned only_for_reading[64];
    int count = 0;
    if (egl == NULL || mesa.layouts == NULL || most > 64) return 0;
    if (!mesa.layouts(egl->display, (int)fourcc, most, into, only_for_reading, &count)) return 0;
    int kept = 0;
    for (int i = 0; i < count && i < most; i++)
        if (!only_for_reading[i]) into[kept++] = into[i];
    return kept;
}

// --- Android's buffers as images ---

static EGLImage import(const struct kd_buffer *buffer) {
    enum {
        LINUX_DMA_BUF = 0x3270,
        DRM_FOURCC = 0x3271,
        PLANE_0 = 0x3272,  // file, offset, pitch; three numbers more for each plane
        PLANE_3 = 0x3440,
        MODIFIER_0 = 0x3443,  // low, high; two numbers more for each plane
    };
    if (buffer->plain) {
        kd_warn("a buffer in plain memory cannot be drawn with the chip (%d x %d, format %d)", buffer->width,
                buffer->height, buffer->format);
        return NULL;
    }
    int list[7 + MOST_PLANES * 10], length = 0;
#define ADD(name, value) (list[length++] = (name), list[length++] = (int)(value))
    ADD(EGL_WIDTH, buffer->width);
    ADD(EGL_HEIGHT, buffer->height);
    ADD(DRM_FOURCC, buffer->fourcc);
    for (int i = 0; i < buffer->planes; i++) {
        int first = i < 3 ? PLANE_0 + 3 * i : PLANE_3;
        ADD(first, buffer->fd);
        ADD(first + 1, buffer->offsets[i]);
        ADD(first + 2, buffer->pitches[i]);
        if (mesa.layouts != NULL && kd_whole(buffer->modifier) != 0x00ffffffffffffff) {
            ADD(MODIFIER_0 + 2 * i, buffer->modifier[0]);
            ADD(MODIFIER_0 + 2 * i + 1, buffer->modifier[1]);
        }
    }
    list[length] = EGL_NONE;
    return mesa.create_image(kd_egl()->display, NULL, LINUX_DMA_BUF, NULL, list);
}

// An image holds on to its buffer, as EGL_ANDROID_image_native_buffer promises (T103).
static struct {
    pthread_mutex_t lock;
    struct kept {
        EGLImage image;
        struct window_buffer *buffer;
        struct kept *next;
    } *first;
} images;  // used under its lock

static EGLImage create_image(EGLDisplay display, EGLContext context, unsigned target, void *from,
                             const int *attributes) {
    if (target != EGL_NATIVE_BUFFER_ANDROID)
        return mesa.create_image(display, context, target, from, attributes);
    struct window_buffer *given = from;
    const struct kd_buffer *buffer = given ? kd_buffer_of(given->handle) : NULL;
    struct kept *kept = buffer ? calloc(1, sizeof *kept) : NULL;
    if (kept == NULL) return NULL;
    kept->image = import(buffer);
    if (kept->image == NULL) {
        free(kept);
        return NULL;
    }
    kept->buffer = given;
    given->common.acquire(&given->common);
    pthread_mutex_lock(&images.lock);
    kept->next = images.first;
    images.first = kept;
    pthread_mutex_unlock(&images.lock);
    return kept->image;
}

static unsigned destroy_image(EGLDisplay display, EGLImage image) {
    // Off the list first: Mesa may give the next image this one's address as soon as it is gone.
    struct kept *kept = NULL;
    pthread_mutex_lock(&images.lock);
    for (struct kept **at = &images.first; *at != NULL; at = &(*at)->next) {
        if ((*at)->image != image) continue;
        kept = *at;
        *at = kept->next;
        break;
    }
    pthread_mutex_unlock(&images.lock);
    unsigned done = mesa.destroy_image(display, image);
    if (kept != NULL) {
        kept->buffer->common.release(&kept->buffer->common);
        free(kept);
    }
    return done;
}

static EGLImage create_image_15(EGLDisplay display, EGLContext context, unsigned target, void *from,
                                const EGLAttrib *attributes) {
    int list[33], length = 0;
    for (; attributes != NULL && attributes[length] != EGL_NONE && length < 32; length += 2) {
        list[length] = (int)attributes[length];
        list[length + 1] = (int)attributes[length + 1];
    }
    list[length] = EGL_NONE;
    return create_image(display, context, target, from, list);
}

// --- Surfaces and contexts ---

enum { MOST_SLOTS = 8 };

// What the app can draw into with one buffer. GL's names in it belong to the surface's `owner`.
struct slot {
    uint64_t id;  // the buffer's; 0: this slot is free
    unsigned framebuffer, colour;
};

// GL's names that nobody uses any more. They can only be deleted while their context is current.
struct dead {
    struct dead *next;
    unsigned framebuffer, colours[2];
};

struct context {
    EGLContext mesa;
    struct context *next;
    int users;  // the threads it is current on, and the surfaces whose names are its
    int destroyed;
    int used;                // it has been current once: the viewport is set
    int draws_0, reads_0;    // "framebuffer 0" is bound for that. Only the thread it is current on looks
    struct dead *dead;       // guarded by `lock`
};

struct surface {
    int users;  // threads it is current on, drawing or reading
    int destroyed;
    struct window *window;  // NULL: off the screen
    EGLConfig config;
    int width, height;
    int depth;  // depth and stencil are wanted
    // The rest is touched only by the thread it is current on, or by the last one to let go of it.
    struct context *owner;
    unsigned depth_buffer;
    int depth_width, depth_height;
    struct slot slots[MOST_SLOTS];
    struct slot *slot;           // drawn into now; NULL only before the first time
    struct window_buffer *held;  // the window's buffer behind it
    int asked;                   // the app has asked for the size since the last picture
    int sizes[4];                // what the window said of its size when `held` was taken
    int lost;                    // the window gave no buffer: nobody will see what is drawn
};

struct thread {
    struct context *context;
    struct surface *draw, *read;
    int error;
};

// Guards the lists below, every `users` and `destroyed`, and each context's `dead`.
static pthread_mutex_t lock;
static struct context *contexts;

static struct thread *this_thread(void) {
    static pthread_mutex_t making;
    static pthread_key_t key;  // each thread's own `struct thread`
    static int made;
    if (!__atomic_load_n(&made, __ATOMIC_ACQUIRE)) {
        pthread_mutex_lock(&making);
        if (!made) {
            if (pthread_key_create(&key, free) != 0) abort();
            __atomic_store_n(&made, 1, __ATOMIC_RELEASE);
        }
        pthread_mutex_unlock(&making);
    }
    struct thread *thread = pthread_getspecific(key);
    if (thread == NULL) {
        thread = calloc(1, sizeof *thread);
        if (thread == NULL) abort();
        thread->error = EGL_SUCCESS;
        pthread_setspecific(key, thread);
    }
    return thread;
}

static unsigned fail(int error) {
    this_thread()->error = error;
    return 0;
}

static int get_error(void) {
    struct thread *thread = this_thread();
    int ours = thread->error;
    thread->error = EGL_SUCCESS;
    int theirs = kd_egl()->get_error();
    return ours != EGL_SUCCESS ? ours : theirs;
}

static void bury(struct context *owner, unsigned framebuffer, unsigned colour, unsigned depth) {
    struct dead *dead = calloc(1, sizeof *dead);
    if (dead == NULL) return;  // the names stay until their context ends
    *dead = (struct dead){NULL, framebuffer, {colour, depth}};
    pthread_mutex_lock(&lock);
    dead->next = owner->dead;
    owner->dead = dead;
    pthread_mutex_unlock(&lock);
}

// Deletes what was buried. The context is current on this thread.
static void clean_up(struct context *context) {
    pthread_mutex_lock(&lock);
    struct dead *dead = context->dead;
    context->dead = NULL;
    pthread_mutex_unlock(&lock);
    while (dead != NULL) {
        struct dead *next = dead->next;
        if (dead->framebuffer) mesa.delete_framebuffers(1, &dead->framebuffer);
        mesa.delete_renderbuffers(2, dead->colours);  // GL leaves out a 0
        free(dead);
        dead = next;
    }
}

static void free_context(struct context *context) {
    while (context->dead != NULL) {  // Mesa's context is gone, and the names with it
        struct dead *next = context->dead->next;
        free(context->dead);
        context->dead = next;
    }
    free(context);
}

static void let_go_of_context(struct context *context) {
    pthread_mutex_lock(&lock);
    int last = --context->users == 0 && context->destroyed;
    pthread_mutex_unlock(&lock);
    if (last) free_context(context);
}

static void forget_slot(struct surface *surface, struct slot *slot) {
    if (slot->id != 0) bury(surface->owner, slot->framebuffer, slot->colour, 0);
    *slot = (struct slot){0};
}

static void forget_all_slots(struct surface *surface) {
    if (surface->owner == NULL) return;
    for (int i = 0; i < MOST_SLOTS; i++) forget_slot(surface, &surface->slots[i]);
    if (surface->depth_buffer) bury(surface->owner, 0, 0, surface->depth_buffer);
    surface->depth_buffer = 0;
    surface->slot = NULL;
    let_go_of_context(surface->owner);
    surface->owner = NULL;
}

// The window frees its buffers when it is resized or disconnected, also one that is being drawn into here:
// a reference of our own keeps `held` there until it is handed back, as a phone's driver does.
static void hold(struct surface *surface, struct window_buffer *buffer) {
    buffer->common.acquire(&buffer->common);
    surface->held = buffer;
}

// Back to the window: to be shown, or unused.
static int hand_back(struct surface *surface, int show, int fence) {
    struct window_buffer *buffer = surface->held;
    surface->held = NULL;
    int problem = show ? surface->window->queue(surface->window, buffer, fence)
                       : surface->window->cancel(surface->window, buffer, fence);
    buffer->common.release(&buffer->common);
    return problem;
}

static void free_surface(struct surface *surface) {
    if (surface->held) hand_back(surface, 0, -1);
    forget_all_slots(surface);
    if (surface->window) surface->window->common.release(&surface->window->common);
    free(surface);
}

static void let_go_of_surface(struct surface *surface) {
    if (surface == NULL) return;
    pthread_mutex_lock(&lock);
    int last = --surface->users == 0 && surface->destroyed;
    pthread_mutex_unlock(&lock);
    if (last) free_surface(surface);
}

// --- Framebuffer objects for buffers. In all of these the context is current. ---

static unsigned storage_format(EGLConfig config) {
    int format = 0;
    kd_get_config_attrib(kd_egl()->display, config, EGL_NATIVE_VISUAL_ID, &format);
    switch (format) {
        case RGB_565: return GL_RGB565;
        case RGBX_8888: return GL_RGB8;
        case RGBA_1010102: return GL_RGB10_A2;
        case RGBA_FP16: return GL_RGBA16F;
        default: return GL_RGBA8;
    }
}

static void make_depth(struct surface *surface) {
    if (!surface->depth) return;
    if (surface->depth_buffer && surface->depth_width == surface->width &&
        surface->depth_height == surface->height)
        return;
    if (!surface->depth_buffer) mesa.gen_renderbuffers(1, &surface->depth_buffer);
    mesa.bind_renderbuffer(GL_RENDERBUFFER, surface->depth_buffer);
    mesa.renderbuffer_storage(GL_RENDERBUFFER, GL_DEPTH24_STENCIL8, surface->width, surface->height);
    surface->depth_width = surface->width;
    surface->depth_height = surface->height;
}

// Fills a slot for the buffer, or for plain storage of Mesa's where there is none. The app's own bindings are
// as they were afterwards.
static int fill_slot(struct surface *surface, struct slot *slot, const struct kd_buffer *buffer) {
    int renderbuffer, drawn_into;
    mesa.get_integer(GL_RENDERBUFFER_BINDING, &renderbuffer);
    mesa.get_integer(GL_DRAW_FRAMEBUFFER_BINDING, &drawn_into);
    make_depth(surface);
    mesa.gen_renderbuffers(1, &slot->colour);
    mesa.bind_renderbuffer(GL_RENDERBUFFER, slot->colour);
    EGLImage image = buffer ? import(buffer) : NULL;
    if (image != NULL) {
        mesa.image_to_renderbuffer(GL_RENDERBUFFER, image);
        // The renderbuffer keeps the memory.
        mesa.destroy_image(kd_egl()->display, image);
    } else {
        mesa.renderbuffer_storage(GL_RENDERBUFFER, storage_format(surface->config), surface->width,
                                  surface->height);
    }
    mesa.gen_framebuffers(1, &slot->framebuffer);
    mesa.bind_framebuffer(GL_DRAW_FRAMEBUFFER, slot->framebuffer);
    mesa.framebuffer_renderbuffer(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, slot->colour);
    if (surface->depth)
        mesa.framebuffer_renderbuffer(GL_DRAW_FRAMEBUFFER, GL_DEPTH_STENCIL_ATTACHMENT, GL_RENDERBUFFER,
                                      surface->depth_buffer);
    // GL counts rows from the bottom, and in a buffer the first one is the uppermost. Mesa turns the drawing
    // over as it does for a window of its own.
    mesa.set_parameter(GL_DRAW_FRAMEBUFFER, GL_FRAMEBUFFER_FLIP_Y_MESA, 1);
    unsigned state = mesa.check_framebuffer(GL_DRAW_FRAMEBUFFER);
    mesa.bind_framebuffer(GL_DRAW_FRAMEBUFFER, (unsigned)drawn_into);
    mesa.bind_renderbuffer(GL_RENDERBUFFER, (unsigned)renderbuffer);
    slot->id = buffer ? kd_whole(buffer->id) : ~0ull;
    if (state != GL_FRAMEBUFFER_COMPLETE || (buffer != NULL && image == NULL)) {
        kd_warn("cannot draw into a buffer of %d x %d (GL says %#x, EGL %#x)", surface->width,
                surface->height, state, kd_egl()->get_error());
        return 0;
    }
    return 1;
}

static struct slot *slot_for(struct surface *surface, const struct kd_buffer *buffer) {
    uint64_t id = buffer ? kd_whole(buffer->id) : ~0ull;
    struct slot *empty = NULL;
    for (int i = 0; i < MOST_SLOTS; i++) {
        if (surface->slots[i].id == id) return &surface->slots[i];
        if (surface->slots[i].id == 0) empty = &surface->slots[i];
    }
    if (empty == NULL) {
        // More buffers than a window has at a time: these are of ones that are gone.
        for (int i = 0; i < MOST_SLOTS; i++) forget_slot(surface, &surface->slots[i]);
        empty = &surface->slots[0];
    }
    fill_slot(surface, empty, buffer);
    return empty;
}

static void set_size(struct surface *surface, int width, int height) {
    if (surface->width == width && surface->height == height) return;
    // Every buffer of the old size is on its way out, so its memory must not be held here.
    for (int i = 0; i < MOST_SLOTS; i++) forget_slot(surface, &surface->slots[i]);
    surface->width = width;
    surface->height = height;
}

// The chip waits for whoever still reads the buffer; the processor does only where Mesa cannot.
static void wait_for(int fence) {
    enum { SYNC_NATIVE_FENCE = 0x3144, SYNC_NATIVE_FENCE_FILE = 0x3145 };
    if (fence < 0) return;
    EGLDisplay display = kd_egl()->display;
    if (mesa.sync_file != NULL && mesa.wait_sync != NULL) {
        int list[] = {SYNC_NATIVE_FENCE_FILE, fence, EGL_NONE};
        EGLSync sync = mesa.create_sync(display, SYNC_NATIVE_FENCE, list);  // takes the file, if it works
        if (sync != NULL) {
            mesa.wait_sync(display, sync, 0);
            mesa.destroy_sync(display, sync);
            return;
        }
    }
    kd_fence_wait(fence);
}

static void ask_sizes(const struct surface *surface, int sizes[4]) {
    static const int names[4] = {WINDOW_WIDTH, WINDOW_HEIGHT, WINDOW_DEFAULT_WIDTH, WINDOW_DEFAULT_HEIGHT};
    for (int i = 0; i < 4; i++) {
        sizes[i] = 0;
        surface->window->query(surface->window, names[i], &sizes[i]);
    }
}

// Takes the window's next free buffer; waits until there is one.
static void take_buffer(struct surface *surface) {
    struct window *window = surface->window;
    surface->asked = 0;
    if (window == NULL) {
        surface->slot = slot_for(surface, NULL);
        return;
    }
    int fence = -1;
    struct window_buffer *given = NULL;
    int problem = window->dequeue(window, &given, &fence);
    const struct kd_buffer *buffer = problem == 0 && given ? kd_buffer_of(given->handle) : NULL;
    if (buffer == NULL) {
        // The window has been closed, as a rule. The app may go on drawing; it learns of it when it swaps.
        if (problem == 0 && given) window->cancel(window, given, fence);
        surface->lost = 1;
        surface->slot = slot_for(surface, NULL);
        return;
    }
    surface->lost = 0;
    hold(surface, given);
    ask_sizes(surface, surface->sizes);
    set_size(surface, buffer->width, buffer->height);
    wait_for(fence);
    surface->slot = slot_for(surface, buffer);
}

static void bind_slots(struct thread *thread) {
    struct context *context = thread->context;
    if (context->draws_0)
        mesa.bind_framebuffer(GL_DRAW_FRAMEBUFFER, thread->draw ? thread->draw->slot->framebuffer : 0);
    if (context->reads_0)
        mesa.bind_framebuffer(GL_READ_FRAMEBUFFER, thread->read ? thread->read->slot->framebuffer : 0);
}

// The surface's names belong to this context from now on.
static void own(struct surface *surface, struct context *context) {
    if (surface->owner != context) {
        forget_all_slots(surface);
        pthread_mutex_lock(&lock);
        context->users++;
        pthread_mutex_unlock(&lock);
        surface->owner = context;
        // The buffer stays; it only needs names in the new context.
        if (surface->held) surface->slot = slot_for(surface, kd_buffer_of(surface->held->handle));
    }
    if (surface->slot == NULL) take_buffer(surface);
}

// A window that was resized since the last picture: the buffer that was taken for the next one is still of
// the old size. An app that draws asks for the size first, and until then nothing is in it.
static void follow_window(struct thread *thread, struct surface *surface) {
    if (surface->window == NULL || surface->held == NULL || surface->asked || surface != thread->draw) return;
    surface->asked = 1;
    // Either may have changed: the window's own size, or the one the app has set for its pictures.
    int now[4];
    ask_sizes(surface, now);
    if (memcmp(now, surface->sizes, sizeof now) == 0) return;
    hand_back(surface, 0, -1);
    take_buffer(surface);
    surface->asked = 1;
    bind_slots(thread);
}

// --- EGL's functions for contexts and surfaces ---

static unsigned yes(void) {
    return 1;
}

static EGLDisplay get_display(void) {
    const struct kd_egl *egl = kd_egl();
    return egl ? egl->display : NULL;
}

static unsigned initialize(UNUSED EGLDisplay display, int *major, int *minor) {
    const struct kd_egl *egl = kd_egl();
    return egl != NULL && mesa.initialize(egl->display, major, minor);
}

static EGLContext create_context(EGLDisplay display, EGLConfig config, EGLContext shared,
                                 const int *attributes) {
    enum { CLIENT_VERSION = 0x3098 };
    int version = 1;
    for (const int *at = attributes; at != NULL && *at != EGL_NONE; at += 2)
        if (at[0] == CLIENT_VERSION) version = at[1];
    if (version < 2) {  // egl_config.c says why
        kd_warn("an app asks for OpenGL ES 1, which is not there");
        fail(EGL_BAD_CONFIG);
        return NULL;
    }
    struct context *context = calloc(1, sizeof *context);
    if (context == NULL) {
        fail(EGL_BAD_ALLOC);
        return NULL;
    }
    context->mesa = mesa.create_context(display, config, shared, attributes);
    if (context->mesa == NULL) {
        free(context);
        return NULL;
    }
    context->draws_0 = context->reads_0 = 1;
    pthread_mutex_lock(&lock);
    context->next = contexts;
    contexts = context;
    pthread_mutex_unlock(&lock);
    return context->mesa;
}

static unsigned destroy_context(EGLDisplay display, EGLContext which) {
    pthread_mutex_lock(&lock);
    struct context **at = &contexts;
    while (*at != NULL && (*at)->mesa != which) at = &(*at)->next;
    struct context *context = *at;
    int last = 0;
    if (context != NULL) {
        *at = context->next;
        context->destroyed = 1;
        last = context->users == 0;
    }
    pthread_mutex_unlock(&lock);
    unsigned done = mesa.destroy_context(display, which);
    if (last) free_context(context);
    return done;
}

static EGLSurface create_surface(EGLConfig config, struct window *window, int width, int height) {
    struct surface *surface = calloc(1, sizeof *surface);
    if (surface == NULL) {
        fail(EGL_BAD_ALLOC);
        return NULL;
    }
    int depth = 0, stencil = 0;
    EGLDisplay display = kd_egl()->display;
    kd_egl()->get_config_attrib(display, config, EGL_DEPTH_SIZE, &depth);
    kd_egl()->get_config_attrib(display, config, EGL_STENCIL_SIZE, &stencil);
    surface->config = config;
    surface->depth = depth > 0 || stencil > 0;
    surface->width = width > 0 ? width : 1;
    surface->height = height > 0 ? height : 1;
    surface->window = window;
    if (window != NULL) {
        window->common.acquire(&window->common);
        window->perform(window, WINDOW_SET_USAGE, (uint64_t)USED_AS_TARGET);
        window->query(window, WINDOW_DEFAULT_WIDTH, &surface->width);
        window->query(window, WINDOW_DEFAULT_HEIGHT, &surface->height);
    }
    return surface;
}

static EGLSurface create_window_surface(UNUSED EGLDisplay display, EGLConfig config, struct window *window,
                                        UNUSED const void *attributes) {
    return create_surface(config, window, 0, 0);
}

static EGLSurface create_pbuffer_surface(UNUSED EGLDisplay display, EGLConfig config,
                                         const int *attributes) {
    int width = 0, height = 0;
    for (const int *at = attributes; at != NULL && *at != EGL_NONE; at += 2) {
        if (at[0] == EGL_WIDTH) width = at[1];
        if (at[0] == EGL_HEIGHT) height = at[1];
    }
    return create_surface(config, NULL, width, height);
}

static unsigned destroy_surface(UNUSED EGLDisplay display, struct surface *surface) {
    if (surface == NULL) return fail(EGL_BAD_SURFACE);
    pthread_mutex_lock(&lock);
    surface->destroyed = 1;
    int last = surface->users == 0;
    pthread_mutex_unlock(&lock);
    if (last) free_surface(surface);
    return 1;
}

static unsigned make_current(EGLDisplay display, struct surface *draw, struct surface *read,
                             EGLContext which) {
    struct thread *thread = this_thread();
    if (thread->context != NULL && which == thread->context->mesa && draw == thread->draw &&
        read == thread->read)
        return 1;
    // Mesa is not told of the surfaces, so a change of them alone is not asked of it.
    int same = thread->context != NULL && which == thread->context->mesa;
    if (!same && !mesa.make_current(display, NULL, NULL, which)) return 0;
    struct context *before = thread->context, *now = NULL;
    struct surface *drawn = thread->draw, *was_read = thread->read;
    pthread_mutex_lock(&lock);
    for (now = same ? before : contexts; now != NULL && now->mesa != which;) now = now->next;
    if (now) now->users++;
    if (draw) draw->users++;
    if (read) read->users++;
    pthread_mutex_unlock(&lock);
    thread->context = now;
    thread->draw = now ? draw : NULL;
    thread->read = now ? read : NULL;
    if (now != NULL) {
        clean_up(now);
        if (draw) own(draw, now);
        if (read && read != draw) own(read, now);
        bind_slots(thread);
        if (!now->used && draw) {
            now->used = 1;
            mesa.viewport(0, 0, draw->width, draw->height);
            mesa.scissor(0, 0, draw->width, draw->height);
        }
    }
    let_go_of_surface(drawn);
    let_go_of_surface(was_read);
    if (before) let_go_of_context(before);
    return 1;
}

static unsigned release_thread(void) {
    return make_current(kd_egl()->display, NULL, NULL, NULL);
}

static EGLSurface get_current_surface(int which) {
    struct thread *thread = this_thread();
    return which == EGL_READ ? thread->read : thread->draw;
}

static unsigned query_surface(EGLDisplay display, struct surface *surface, int what, int *value) {
    if (surface == NULL) return fail(EGL_BAD_SURFACE);
    struct thread *thread = this_thread();
    switch (what) {
        case EGL_WIDTH:
        case EGL_HEIGHT:
            follow_window(thread, surface);
            *value = what == EGL_WIDTH ? surface->width : surface->height;
            return 1;
        case EGL_BUFFER_AGE_EXT:
            *value = 0;
            if (surface != thread->draw) return fail(EGL_BAD_SURFACE);
            follow_window(thread, surface);
            // 0 for a new buffer: nothing in it can be kept.
            if (surface->held) surface->window->query(surface->window, WINDOW_BUFFER_AGE, value);
            return 1;
        case EGL_CONFIG_ID: return kd_egl()->get_config_attrib(display, surface->config, what, value);
        case EGL_SWAP_BEHAVIOR: *value = EGL_BUFFER_DESTROYED; return 1;
        case EGL_RENDER_BUFFER: *value = EGL_BACK_BUFFER; return 1;
        case EGL_TEXTURE_FORMAT:
        case EGL_TEXTURE_TARGET: *value = EGL_NO_TEXTURE; return 1;
        default: return fail(EGL_BAD_ATTRIBUTE);
    }
}

// Everything drawn so far, as a file that is signalled when the chip has done it. -1: it is done already.
static int new_fence(void) {
    enum { SYNC_NATIVE_FENCE = 0x3144 };
    EGLDisplay display = kd_egl()->display;
    int fence = -1;
    if (mesa.sync_file != NULL) {
        EGLSync sync = mesa.create_sync(display, SYNC_NATIVE_FENCE, NULL);
        mesa.flush();  // the fence has no file before that
        if (sync != NULL) {
            fence = mesa.sync_file(display, sync);
            mesa.destroy_sync(display, sync);
        }
    }
    if (fence < 0) mesa.finish();
    return fence;
}

static unsigned swap_buffers(UNUSED EGLDisplay display, struct surface *surface) {
    struct thread *thread = this_thread();
    if (surface == NULL || surface != thread->draw) return fail(EGL_BAD_SURFACE);
    if (surface->window == NULL) return 1;
    if (surface->held == NULL) {
        // The window was gone when the last picture was handed on. It may be back.
        take_buffer(surface);
        bind_slots(thread);
        return surface->lost ? fail(EGL_BAD_NATIVE_WINDOW) : 1;
    }
    int problem = hand_back(surface, 1, new_fence());
    take_buffer(surface);
    bind_slots(thread);
    clean_up(thread->context);
    return problem == 0 ? 1 : fail(EGL_BAD_NATIVE_WINDOW);
}

static unsigned swap_interval(UNUSED EGLDisplay display, int interval) {
    struct surface *surface = this_thread()->draw;
    if (surface == NULL) return fail(EGL_BAD_SURFACE);
    if (surface->window) surface->window->set_interval(surface->window, interval);
    return 1;
}

static unsigned presentation_time(UNUSED EGLDisplay display, struct surface *surface, long time) {
    if (surface == NULL) return fail(EGL_BAD_SURFACE);
    if (surface->window) surface->window->perform(surface->window, WINDOW_SET_TIME, time);
    return 1;
}

// Waiting for one's own work before it was handed to the chip would never end. Android's code leaves the hint
// out where phones do not need it.
static int client_wait_sync(EGLDisplay display, EGLSync sync, int flags, uint64_t time) {
    return mesa.client_wait_sync(display, sync, flags | 1, time);
}

static unsigned client_wait_gl(void *sync, unsigned flags, uint64_t time) {
    return mesa.client_wait_gl(sync, flags | 1, time);
}

// --- GL's functions that tell framebuffer 0 from others ---

// Whether the target is one of our objects, while the app takes it for framebuffer 0.
static int is_0(unsigned target) {
    struct thread *thread = this_thread();
    if (thread->context == NULL) return 0;
    if (target == GL_READ_FRAMEBUFFER) return thread->read != NULL && thread->context->reads_0;
    return thread->draw != NULL && thread->context->draws_0;
}

static void bind_framebuffer(unsigned target, unsigned name) {
    struct thread *thread = this_thread();
    struct context *context = thread->context;
    if (context != NULL) {
        if (target != GL_READ_FRAMEBUFFER) context->draws_0 = name == 0;
        if (target != GL_DRAW_FRAMEBUFFER) context->reads_0 = name == 0;
        if (name == 0) {
            bind_slots(thread);
            return;
        }
    }
    mesa.bind_framebuffer(target, name);
}

static void delete_framebuffers(int count, const unsigned *names) {
    struct thread *thread = this_thread();
    mesa.delete_framebuffers(count, names);
    if (thread->context == NULL) return;
    // Whoever deletes the one that is bound gets framebuffer 0.
    int bound;
    mesa.get_integer(GL_DRAW_FRAMEBUFFER_BINDING, &bound);
    if (bound == 0) thread->context->draws_0 = 1;
    mesa.get_integer(GL_READ_FRAMEBUFFER_BINDING, &bound);
    if (bound == 0) thread->context->reads_0 = 1;
    bind_slots(thread);
}

static void get_integer(unsigned what, int *value) {
    if ((what == GL_DRAW_FRAMEBUFFER_BINDING && is_0(GL_DRAW_FRAMEBUFFER)) ||
        (what == GL_READ_FRAMEBUFFER_BINDING && is_0(GL_READ_FRAMEBUFFER)))
        *value = 0;
    else
        mesa.get_integer(what, value);
}

// The parts of framebuffer 0 have names of their own; an object's are called attachments.
static unsigned part(unsigned name) {
    switch (name) {
        case GL_BACK:
        case GL_COLOR: return GL_COLOR_ATTACHMENT0;
        case GL_DEPTH: return GL_DEPTH_ATTACHMENT;
        case GL_STENCIL: return GL_STENCIL_ATTACHMENT;
        default: return name;
    }
}

static const unsigned *parts(unsigned target, int count, const unsigned *names, unsigned *into) {
    if (count > 8 || !is_0(target)) return names;
    for (int i = 0; i < count; i++) into[i] = part(names[i]);
    return into;
}

static void get_attachment(unsigned target, unsigned name, unsigned what, int *value) {
    int zero = is_0(target);
    mesa.get_attachment(target, zero ? part(name) : name, what, value);
    if (zero && what == GL_ATTACHMENT_OBJECT_TYPE && *value != 0) *value = GL_FRAMEBUFFER_DEFAULT;
}

static void invalidate(unsigned target, int count, const unsigned *names) {
    unsigned ours[8];
    mesa.invalidate(target, count, parts(target, count, names, ours));
}

static void invalidate_part(unsigned target, int count, const unsigned *names, int x, int y, int width,
                            int height) {
    unsigned ours[8];
    mesa.invalidate_part(target, count, parts(target, count, names, ours), x, y, width, height);
}

static void discard(unsigned target, int count, const unsigned *names) {
    unsigned ours[8];
    mesa.discard(target, count, parts(target, count, names, ours));
}

static void draw_buffers(int count, const unsigned *names) {
    unsigned ours[8];
    mesa.draw_buffers(count, parts(GL_DRAW_FRAMEBUFFER, count, names, ours));
}

static void read_buffer(unsigned name) {
    mesa.read_buffer(is_0(GL_READ_FRAMEBUFFER) ? part(name) : name);
}

// Would give Mesa a function of Android's to call (docs/bridge.md).
static void no_messages(void) {
}

// --- The table libEGL gets ---

#define FUNCTION(name, function) {name, (void *)(function)}
static const struct {
    const char *name;
    void *function;  // NULL: there is none, whatever Mesa says
} ours[] = {
    FUNCTION("eglChooseConfig", kd_choose_config),
    FUNCTION("eglClientWaitSync", client_wait_sync),
    FUNCTION("eglClientWaitSyncKHR", client_wait_sync),
    FUNCTION("eglCreateContext", create_context),
    FUNCTION("eglCreateImage", create_image_15),
    FUNCTION("eglCreateImageKHR", create_image),
    FUNCTION("eglCreatePbufferSurface", create_pbuffer_surface),
    FUNCTION("eglCreatePlatformWindowSurface", create_window_surface),
    FUNCTION("eglCreatePlatformWindowSurfaceEXT", create_window_surface),
    FUNCTION("eglCreateWindowSurface", create_window_surface),
    FUNCTION("eglDebugMessageControlKHR", NULL),
    FUNCTION("eglDestroyContext", destroy_context),
    FUNCTION("eglDestroyImage", destroy_image),
    FUNCTION("eglDestroyImageKHR", destroy_image),
    FUNCTION("eglDestroySurface", destroy_surface),
    FUNCTION("eglGetConfigAttrib", kd_get_config_attrib),
    FUNCTION("eglGetConfigs", kd_get_configs),
    FUNCTION("eglGetCurrentSurface", get_current_surface),
    FUNCTION("eglGetDisplay", get_display),
    FUNCTION("eglGetError", get_error),
    FUNCTION("eglGetPlatformDisplay", get_display),
    FUNCTION("eglGetPlatformDisplayEXT", get_display),
    FUNCTION("eglInitialize", initialize),
    FUNCTION("eglMakeCurrent", make_current),
    FUNCTION("eglPresentationTimeANDROID", presentation_time),
    FUNCTION("eglQueryString", kd_query_string),
    FUNCTION("eglQuerySurface", query_surface),
    FUNCTION("eglReleaseThread", release_thread),
    FUNCTION("eglSetBlobCacheFuncsANDROID", NULL),
    // Nothing that can be set changes how we draw: only the swap behaviour, and ours is the usual one.
    FUNCTION("eglSurfaceAttrib", yes),
    FUNCTION("eglSwapBuffers", swap_buffers),
    FUNCTION("eglSwapBuffersWithDamageEXT", swap_buffers),
    FUNCTION("eglSwapBuffersWithDamageKHR", swap_buffers),
    FUNCTION("eglSwapInterval", swap_interval),
    // One display for the whole process: another part of the app may still use it.
    FUNCTION("eglTerminate", yes),
    FUNCTION("glBindFramebuffer", bind_framebuffer),
    FUNCTION("glBindFramebufferOES", bind_framebuffer),
    FUNCTION("glClientWaitSync", client_wait_gl),
    FUNCTION("glDebugMessageCallback", no_messages),
    FUNCTION("glDebugMessageCallbackKHR", no_messages),
    FUNCTION("glDeleteFramebuffers", delete_framebuffers),
    FUNCTION("glDiscardFramebufferEXT", discard),
    FUNCTION("glDrawBuffers", draw_buffers),
    FUNCTION("glDrawBuffersEXT", draw_buffers),
    FUNCTION("glGetFramebufferAttachmentParameteriv", get_attachment),
    FUNCTION("glGetIntegerv", get_integer),
    FUNCTION("glInvalidateFramebuffer", invalidate),
    FUNCTION("glInvalidateSubFramebuffer", invalidate_part),
    FUNCTION("glReadBuffer", read_buffer),
};

KD_EXPORT void *kd_graphics_find(const char *name) {
    for (size_t i = 0; i < sizeof ours / sizeof *ours; i++)
        if (strcmp(ours[i].name, name) == 0) return ours[i].function;
    const struct kd_egl *egl = kd_egl();
    if (egl == NULL) return NULL;
    // Android's own functions, for which the library's front would make up an address.
    if (strncmp(name, "egl", 3) == 0 && strstr(name, "ANDROID") != NULL &&
        !(mesa.sync_file != NULL && strcmp(name, "eglDupNativeFenceFDANDROID") == 0))
        return NULL;
    return kd_bridge_wrap(egl->get_proc_address(name));
}

// --- Reading a picture back ---

// One context for that, used by one thread at a time under its lock.
static struct {
    pthread_mutex_t lock;
    EGLContext context;
} reader;

static int copy_out(const struct kd_buffer *buffer, void *rgba) {
    unsigned colour = 0, framebuffer = 0;
    EGLImage image = import(buffer);
    if (image == NULL) return 0;
    mesa.gen_renderbuffers(1, &colour);
    mesa.bind_renderbuffer(GL_RENDERBUFFER, colour);
    mesa.image_to_renderbuffer(GL_RENDERBUFFER, image);
    mesa.destroy_image(kd_egl()->display, image);
    mesa.gen_framebuffers(1, &framebuffer);
    mesa.bind_framebuffer(GL_FRAMEBUFFER, framebuffer);
    mesa.framebuffer_renderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, colour);
    int whole = mesa.check_framebuffer(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    mesa.pixel_store(GL_PACK_ALIGNMENT, 1);
    // Rows as they lie in the buffer, which is the uppermost first.
    if (whole) mesa.read_pixels(0, 0, buffer->width, buffer->height, GL_RGBA, GL_UNSIGNED_BYTE, rgba);
    mesa.delete_framebuffers(1, &framebuffer);
    mesa.delete_renderbuffers(1, &colour);
    return whole;
}

KD_EXPORT int kd_picture_read(const struct kd_buffer *buffer, int fence, void *rgba) {
    enum { CLIENT_VERSION = 0x3098 };
    static const int version_3[] = {CLIENT_VERSION, 3, EGL_NONE};
    kd_fence_wait(fence);
    if (buffer->plain) {
        if (buffer->format != RGBA_8888 && buffer->format != RGBX_8888) return 0;
        const char *rows = kd_buffer_map((struct kd_buffer *)buffer);
        if (rows == NULL) return 0;
        for (int y = 0; y < buffer->height; y++)
            memcpy((char *)rgba + (size_t)y * (size_t)buffer->width * 4,
                   rows + (size_t)y * (size_t)buffer->pitches[0], (size_t)buffer->width * 4);
        return 1;
    }
    const struct kd_egl *egl = kd_egl();
    if (egl == NULL) return 0;
    struct context *before = this_thread()->context;
    pthread_mutex_lock(&reader.lock);
    if (reader.context == NULL) reader.context = mesa.create_context(egl->display, NULL, NULL, version_3);
    int done = reader.context != NULL && mesa.make_current(egl->display, NULL, NULL, reader.context);
    if (done) {
        done = copy_out(buffer, rgba);
        mesa.make_current(egl->display, NULL, NULL, before ? before->mesa : NULL);
    }
    pthread_mutex_unlock(&reader.lock);
    return done;
}

// --- How libEGL comes to us ---

// libEGL looks for the driver in the vendor's folder, unless the property ro.egl.apex names a package of the
// system's that has one: then it asks libapexsupport for the library, by this function. There is no such
// package, and the name in the property is ours (platform/props.toml).
KD_EXPORT void *AApexSupport_loadLibrary(const char *name, const char *package, int mode) {
    if (strcmp(package, "kitedroid") != 0) {
        void *next = dlsym(RTLD_NEXT, "AApexSupport_loadLibrary");
        return next ? ((void *(*)(const char *, const char *, int))next)(name, package, mode) : NULL;
    }
    const char *folder = getenv("KD_NATIVE");
    char path[512];
    snprintf(path, sizeof path, "%s/%s", folder ? folder : "/kitedroid/native", name);
    return dlopen(path, mode);
}
