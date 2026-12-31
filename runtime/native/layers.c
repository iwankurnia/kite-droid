// What a window of Android's draws into. On a phone android.graphics.BLASTBufferQueue holds the window's
// queue and hands each picture to SurfaceFlinger; its native methods are replaced here by ones that open a
// window of ours (native_window.c). org.kitedroid.window.Layers is the Java side.
#include "graphics.h"

#define UNUSED __attribute__((unused))

// The Java Native Interface: a table of functions, of which these are ours to call (jni.h has the numbers).
typedef void *const *const *java;
enum {
    JNI_FIND_CLASS = 6,
    JNI_GLOBAL_REF = 21,
    JNI_NEW_OBJECT = 30,
    JNI_METHOD_ID = 33,
    JNI_SET_LONGS = 212,
    JNI_REGISTER_NATIVES = 215,
    JNI_BUFFER_ADDRESS = 230,
    JNI_BUFFER_CAPACITY = 231,
};
#define JNI(env, number, result, ...) (((result(*)(java, __VA_ARGS__))(*(env))[number]))

// Where the main thread waits for news; -1 before Java says. Written once, before the first window.
static int wake_fd = -1;

// 'p': a picture is there. 'v': somebody wants the next frame. A full pipe has news enough.
static void wake(char what) {
    if (wake_fd >= 0) (void)!write(wake_fd, &what, 1);
}

struct layer {
    long number;  // what the desktop calls it
    struct kd_window *window;
    void *control;  // the SurfaceControl it draws for: only compared, never looked into
    pthread_mutex_t lock;
    struct kd_picture *shown;  // the last one, kept until the next
    struct kd_picture *old;    // one before it that the desktop still has
    int sent;                  // the desktop has `shown`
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
    struct kd_picture *before = layer->shown, *let_go = before;
    if (before != NULL && layer->sent) {
        // The desktop reads it until it says so.
        let_go = layer->old;
        layer->old = before;
    }
    layer->shown = picture;
    layer->sent = 0;
    layer->pictures++;
    pthread_mutex_unlock(&layer->lock);
    wake('p');
    if (let_go == NULL) return;
    if (let_go->fence >= 0) close(let_go->fence);
    kd_picture_release(let_go, -1);
}

// --- BLASTBufferQueue's native methods ---

static long create(UNUSED java env, UNUSED void *class, UNUSED void *name, UNUSED unsigned char follow) {
    static long last_number;
    struct layer *layer = calloc(1, sizeof *layer);
    if (layer == NULL) return 0;
    layer->number = __atomic_add_fetch(&last_number, 1, __ATOMIC_RELAXED);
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
    if (layer->old != NULL && layer->old->fence >= 0) close(layer->old->fence);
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

// --- DisplayEventReceiver's native methods: Choreographer's way to ask for the next frame ---

// There is no SurfaceFlinger to tell the time: org.kitedroid.window.FrameClock does, when the desktop says.
static long receiver_new(void) {
    return 1;
}

static void receiver_free(void *receiver) {
    (void)receiver;
}

static long receiver_finalizer(void) {
    return (long)receiver_free;
}

static void schedule_frame(void) {
    wake('v');
}

// DisplayEventReceiver.VsyncEventData and its constructor, found once, before the first frame.
static void *frame_data_class, *frame_data_new;

static int find_frame_data(java env) {
    void *found = JNI(env, JNI_FIND_CLASS, void *, const char *)(
        env, "android/view/DisplayEventReceiver$VsyncEventData");
    if (found == NULL) return 0;
    frame_data_class = JNI(env, JNI_GLOBAL_REF, void *, void *)(env, found);
    frame_data_new = JNI(env, JNI_METHOD_ID, void *, void *, const char *, const char *)(
        env, found, "<init>", "()V");
    return frame_data_class != NULL && frame_data_new != NULL;
}

// Android asks when what it has is out of date. Its class fills a new one with times from now on.
static void *latest_frame(java env) {
    return JNI(env, JNI_NEW_OBJECT, void *, void *, void *, const void *)(env, frame_data_class,
                                                                          frame_data_new, NULL);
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

#define WEAK "Ljava/lang/ref/WeakReference;"
#define EVENTS "Landroid/view/DisplayEventReceiver$VsyncEventData;"
static const struct native_method receiver_methods[] = {
    METHOD("nativeInit", "(" WEAK WEAK "Landroid/os/MessageQueue;IJ)J", receiver_new),
    METHOD("nativeGetDisplayEventReceiverFinalizer", "()J", receiver_finalizer),
    METHOD("nativeScheduleVsync", "(J)V", schedule_frame),
    METHOD("nativeGetLatestVsyncEventData", "(J)" EVENTS, latest_frame),
};

// --- org.kitedroid.window.Layers ---

static int register_all(java env, void *class, const struct native_method *all, int count) {
    return JNI(env, JNI_REGISTER_NATIVES, int, void *, const struct native_method *, int)(env, class, all,
                                                                                          count);
}

// 0, or JNI's error: Java has the exception then.
KD_EXPORT int Java_org_kitedroid_window_Layers_replace(java env, UNUSED void *class, void *queue,
                                                       void *renderer, void *receiver, int fd) {
    wake_fd = fd;
    if (kd_frames_start() != NULL || !find_frame_data(env)) return -1;
    int error = register_all(env, queue, methods, sizeof methods / sizeof *methods);
    if (error != 0) return error;
    error = register_all(env, receiver, receiver_methods, sizeof receiver_methods / sizeof *receiver_methods);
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

// What the desktop is to hear of the layer's last picture, into 18 numbers: layer, buffer, width, height,
// format, modifier, plain, planes, offset and stride of four planes, a copy of the buffer's file, and a copy
// of the fence or -1. The files are the caller's to close. 0 before the first picture. From now on the
// picture is kept until Layers.released.
KD_EXPORT unsigned char Java_org_kitedroid_window_Layers_describe(
    java env, UNUSED void *class, struct layer *layer, void *into) {
    long about[18] = {0};
    pthread_mutex_lock(&layer->lock);
    struct kd_picture *picture = layer->shown;
    if (picture != NULL) {
        const struct kd_buffer *buffer = picture->buffer;
        const long head[] = {layer->number,       buffer->id[0],    buffer->width,
                             buffer->height,      buffer->fourcc,   (long)kd_whole(buffer->modifier),
                             buffer->plain,       buffer->planes};
        memcpy(about, head, sizeof head);
        for (int i = 0; i < buffer->planes; i++) {
            about[8 + 2 * i] = buffer->offsets[i];
            about[9 + 2 * i] = buffer->pitches[i];
        }
        about[16] = dup(buffer->fd);
        about[17] = picture->fence < 0 ? -1 : dup(picture->fence);
        layer->sent = 1;
    }
    pthread_mutex_unlock(&layer->lock);
    if (picture != NULL)
        JNI(env, JNI_SET_LONGS, void, void *, int, int, const long *)(env, into, 0, 18, about);
    return picture != NULL;
}

KD_EXPORT long Java_org_kitedroid_window_Layers_number(UNUSED java env, UNUSED void *class,
                                                       struct layer *layer) {
    return layer->number;
}

// The desktop has finished with this buffer. The last picture stays ours; an older one goes back.
KD_EXPORT void Java_org_kitedroid_window_Layers_released(UNUSED java env, UNUSED void *class,
                                                         struct layer *layer, long buffer) {
    struct kd_picture *back = NULL;
    pthread_mutex_lock(&layer->lock);
    if (layer->shown != NULL && layer->shown->buffer->id[0] == buffer) {
        layer->sent = 0;
    } else if (layer->old != NULL && layer->old->buffer->id[0] == buffer) {
        back = layer->old;
        layer->old = NULL;
    }
    pthread_mutex_unlock(&layer->lock);
    if (back == NULL) return;
    if (back->fence >= 0) close(back->fence);
    kd_picture_release(back, -1);
}
