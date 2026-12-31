// What a window of Android's draws into. On a phone android.graphics.BLASTBufferQueue holds the window's
// queue and hands each picture to SurfaceFlinger; its native methods are replaced here by ones that open a
// window of ours (native_window.c). org.kitedroid.window.Layers is the Java side.
#include "graphics.h"

#define UNUSED __attribute__((unused))

// The Java Native Interface: a table of functions, of which these are ours to call (jni.h has the numbers).
typedef void *const *const *java;
enum { JNI_REGISTER_NATIVES = 215, JNI_BUFFER_ADDRESS = 230, JNI_BUFFER_CAPACITY = 231 };
#define JNI(env, number, result, ...) (((result(*)(java, __VA_ARGS__))(*(env))[number]))

struct layer {
    struct kd_window *window;
    void *control;  // the SurfaceControl it draws for: only compared, never looked into
    pthread_mutex_t lock;
    struct kd_picture *shown;  // the last one, kept until the next
    long pictures;
    int closed;
};

static void show(void *receiver, struct kd_picture *picture) {
    struct layer *layer = receiver;
    pthread_mutex_lock(&layer->lock);
    if (layer->closed) {
        if (picture->fence >= 0) close(picture->fence);
        pthread_mutex_unlock(&layer->lock);
        return;
    }
    struct kd_picture *before = layer->shown;
    layer->shown = picture;
    layer->pictures++;
    pthread_mutex_unlock(&layer->lock);
    if (before == NULL) return;
    if (before->fence >= 0) close(before->fence);
    kd_picture_release(before, -1);
}

// --- BLASTBufferQueue's native methods ---

static long create(UNUSED java env, UNUSED void *class, UNUSED void *name, UNUSED unsigned char follow) {
    struct layer *layer = calloc(1, sizeof *layer);
    if (layer == NULL) return 0;
    // Its size comes with the first update.
    layer->window = kd_window_open(1, 1, show, layer);
    if (layer->window == NULL) {
        free(layer);
        return 0;
    }
    return (long)layer;
}

static void destroy(UNUSED java env, UNUSED void *class, struct layer *layer) {
    pthread_mutex_lock(&layer->lock);
    layer->closed = 1;
    if (layer->shown != NULL && layer->shown->fence >= 0) close(layer->shown->fence);
    pthread_mutex_unlock(&layer->lock);
    kd_window_close(layer->window);  // and with it every picture
    free(layer);
}

static void update(UNUSED java env, UNUSED void *class, struct layer *layer, void *control, long width,
                   long height, UNUSED int format) {
    layer->control = control;
    kd_window_resize(layer->window, (int)width, (int)height);
}

static void *get_surface(java env, UNUSED void *class, struct layer *layer, UNUSED unsigned char control) {
    static void *(*to_surface)(java, struct window *);  // the same for every thread that finds it
    if (to_surface == NULL) {
        void *library = dlopen("libandroid.so", RTLD_NOW);
        *(void **)&to_surface = library ? dlsym(library, "ANativeWindow_toSurface") : NULL;
        if (to_surface == NULL) return NULL;
    }
    return to_surface(env, kd_window_native(layer->window));
}

static unsigned char is_same(UNUSED java env, UNUSED void *class, struct layer *layer, void *control) {
    return layer->control == control;
}

static long count(UNUSED java env, UNUSED void *class, struct layer *layer) {
    pthread_mutex_lock(&layer->lock);
    long pictures = layer->pictures;
    pthread_mutex_unlock(&layer->lock);
    return pictures;
}

// The rest is about handing a picture to SurfaceFlinger together with other changes of the screen. Each
// window's pictures go their own way here, so there is nothing to hold back or to add: false, null, nothing.
static void *nothing(void) {
    return NULL;
}

struct native_method {
    const char *name, *signature;
    void *function;
};

#define TRANSACTION "Landroid/view/SurfaceControl$Transaction;"
#define READY "Landroid/gui/ITransactionReadyCallback;"
#define BINDER "Landroid/os/IBinder;"
#define QUEUE_S "Landroid/graphics/BLASTBufferQueue$"
#define METHOD(name, signature, function) {name, signature, (void *)(function)}
static const struct native_method methods[] = {
    METHOD("nativeCreate", "(Ljava/lang/String;Z)J", create),
    METHOD("nativeDestroy", "(J)V", destroy),
    METHOD("nativeUpdate", "(JJJJI)V", update),
    METHOD("nativeGetSurface", "(JZ)Landroid/view/Surface;", get_surface),
    METHOD("nativeIsSameSurfaceControl", "(JJ)Z", is_same),
    METHOD("nativeGetLastAcquiredFrameNum", "(J)J", count),
    METHOD("nativeSyncNextTransaction", "(J" READY "Z)Z", nothing),
    METHOD("nativeStopContinuousSyncTransaction", "(J)V", nothing),
    METHOD("nativeClearSyncTransaction", "(J)V", nothing),
    METHOD("nativeMergeWithNextTransaction", "(JJJ)V", nothing),
    METHOD("nativeApplyPendingTransactions", "(JJ)V", nothing),
    METHOD("nativeGatherPendingTransactions", "(JJ)" TRANSACTION, nothing),
    METHOD("nativeSetTransactionHangCallback", "(JLandroid/gui/ITransactionHangCallback;)V", nothing),
    METHOD("nativeSetApplyToken", "(J" BINDER ")V", nothing),
    METHOD("nativeSetWaitForBufferReleaseCallback", "(J" QUEUE_S "WaitForBufferReleaseCallback;)V", nothing),
    METHOD("nativeSetCornerRadiiCallback", "(J" QUEUE_S "CornerRadiiCallback;)V", nothing),
    METHOD("nativeGetIBinder", "(J)" BINDER, nothing),
    METHOD("nativeAidlSyncNextTransaction", "(J" READY "Z)Z", nothing),
    METHOD("nativeAidlStopContinuousSyncTransaction", "(J)V", nothing),
    METHOD("nativeAidlUpdate", "(JJJJI)V", nothing),
    METHOD("nativeAidlMergeWithNextTransaction", "(JJ)V", nothing),
    METHOD("nativeAidlGetSurfaceForPixelCopy", "(J)Landroid/view/Surface;", nothing),
};

// android.graphics.HardwareRenderer hands the window's queue and its SurfaceControl to the render thread. It
// would take our layer for a C++ object of libgui's and count its references. Without the two it also does
// not wait for SurfaceFlinger's word on when each picture was shown.
static const struct native_method renderer_methods[] = {
    METHOD("nSetBLASTBufferQueue", "(JJ)V", nothing),
    METHOD("nSetSurfaceControl", "(JJ)V", nothing),
};

// --- org.kitedroid.window.Layers ---

static int register_all(java env, void *class, const struct native_method *all, int count) {
    return JNI(env, JNI_REGISTER_NATIVES, int, void *, const struct native_method *, int)(env, class, all,
                                                                                          count);
}

// 0, or JNI's error: Java has the exception then.
KD_EXPORT int Java_org_kitedroid_window_Layers_replace(java env, UNUSED void *class, void *queue,
                                                       void *renderer) {
    int error = register_all(env, queue, methods, sizeof methods / sizeof *methods);
    if (error != 0) return error;
    return register_all(env, renderer, renderer_methods, sizeof renderer_methods / sizeof *renderer_methods);
}

KD_EXPORT unsigned char Java_org_kitedroid_window_Layers_hasChip(UNUSED java env, UNUSED void *class) {
    return kd_egl() != NULL;
}

// The width of the last picture in the upper half, the height in the lower one; 0 before the first.
KD_EXPORT long Java_org_kitedroid_window_Layers_size(UNUSED java env, UNUSED void *class,
                                                     struct layer *layer) {
    pthread_mutex_lock(&layer->lock);
    const struct kd_buffer *buffer = layer->shown ? layer->shown->buffer : NULL;
    long size = buffer ? (long)buffer->width << 32 | buffer->height : 0;
    pthread_mutex_unlock(&layer->lock);
    return size;
}

// Copies the last picture into a direct buffer of exactly its size.
KD_EXPORT unsigned char Java_org_kitedroid_window_Layers_read(java env, UNUSED void *class,
                                                              struct layer *layer, void *into) {
    void *at = JNI(env, JNI_BUFFER_ADDRESS, void *, void *)(env, into);
    long room = JNI(env, JNI_BUFFER_CAPACITY, long, void *)(env, into);
    pthread_mutex_lock(&layer->lock);
    struct kd_picture *picture = layer->shown;
    int done = 0;
    if (at != NULL && picture != NULL && room == 4L * picture->buffer->width * picture->buffer->height) {
        done = kd_picture_read(picture->buffer, picture->fence, at);
        picture->fence = -1;  // waited for, and closed
    }
    pthread_mutex_unlock(&layer->lock);
    return done != 0;
}
