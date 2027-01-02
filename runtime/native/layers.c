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
    JNI_CALL_VOID = 61,
    JNI_FIELD_ID = 94,
    JNI_GET_LONG = 101,
    JNI_STRING_LENGTH = 164,
    JNI_SET_LONGS = 212,
    JNI_REGISTER_NATIVES = 215,
    JNI_STRING_REGION = 221,  // in UTF-8
    JNI_BUFFER_ADDRESS = 230,
    JNI_BUFFER_CAPACITY = 231,
};
#define JNI(env, number, result, ...) (((result(*)(java, __VA_ARGS__))(*(env))[number]))

// Where the main thread waits for news; -1 before Java says. Written once, before the first window.
static int wake_fd = -1;

// 'p': a window has a picture. 'i': something with a pace of its own has one. 'v': somebody wants the next
// frame. A full pipe has news enough.
static void wake(char what) {
    if (wake_fd >= 0) (void)!write(wake_fd, &what, 1);
}

enum { WITH_DESKTOP = 2 };

struct layer {
    struct layer *next;
    long number;  // what the desktop calls it
    struct kd_window *window;
    void *control;  // the SurfaceControl it draws for: only compared, never looked into
    pthread_mutex_t lock;
    pthread_cond_t sent;       // or closed
    struct kd_picture *newest;  // kept until the next, also when the desktop has given it back
    // What the desktop has been sent and has not released: nobody may draw into these. The newest can be one
    // of them.
    struct kd_picture *with_desktop[WITH_DESKTOP];
    long pictures, sent_number;
    int late;   // the newest waits until the desktop gives one back
    int paced;  // whoever draws keeps the desktop's pace; Choreographer does it for the others
    int closed;
    int nowhere;  // what is drawn into it is never seen
};

// Every layer there is, for the desktop knows them by number.
static struct {
    pthread_mutex_t lock;
    struct layer *first;
} all;

static int has(const struct layer *layer, const struct kd_picture *picture) {
    for (int i = 0; i < WITH_DESKTOP; i++)
        if (layer->with_desktop[i] == picture) return 1;
    return 0;
}

static void give_back(struct kd_picture *picture) {
    if (picture == NULL) return;
    if (picture->fence >= 0) close(picture->fence);
    // Nobody waits for this one: two are with the desktop at most and one is the newest, of four.
    kd_picture_return(picture, -1);
}

// Nobody sees the windows: see keep_pace.
static int unseen;

// An app that draws as fast as it can (a game, a video) is to wait for the desktop, and it does when the
// queue is full: so nothing more is taken from it before this picture was sent. But never for longer than a
// frame: whoever draws with a canvas holds the surface's Java lock while it waits, and the main thread, which
// does the sending, asks for the same lock whenever a surface is moved (T99). Where nothing is sent, because
// nobody sees it, ten pictures a second are enough.
static void keep_pace(struct layer *layer, long number) {
    enum { FRAME = 17000000, UNSEEN = 100000000, SECOND = 1000000000 };
    struct timespec until;
    clock_gettime(CLOCK_MONOTONIC, &until);
    until.tv_nsec += __atomic_load_n(&unseen, __ATOMIC_RELAXED) ? UNSEEN : FRAME;
    if (until.tv_nsec >= SECOND) {
        until.tv_nsec -= SECOND;
        until.tv_sec++;
    }
    while (layer->paced && !layer->closed && layer->sent_number < number)
        if (pthread_cond_timedwait_monotonic_np(&layer->sent, &layer->lock, &until) != 0) break;
}

KD_EXPORT void Java_org_kitedroid_window_Layers_unseen(UNUSED java env, UNUSED void *class,
                                                       unsigned char now) {
    __atomic_store_n(&unseen, now, __ATOMIC_RELAXED);
}

static void show(void *receiver, struct kd_picture *picture) {
    struct layer *layer = receiver;
    if (picture->buffer->plain && picture->buffer->format == RGB_565) {
        kd_fence_wait(picture->fence);
        picture->fence = -1;
        kd_buffer_widen(picture->buffer);
    }
    if (layer->nowhere) {
        give_back(picture);
        return;
    }
    pthread_mutex_lock(&layer->lock);
    if (layer->closed) {
        if (picture->fence >= 0) close(picture->fence);
        pthread_mutex_unlock(&layer->lock);
        return;
    }
    // The desktop reads what it was sent until it says that it has finished.
    struct kd_picture *let_go = has(layer, layer->newest) ? NULL : layer->newest;
    long number = picture->number = ++layer->pictures;
    layer->newest = picture;
    char news = layer->paced ? 'i' : 'p';
    pthread_mutex_unlock(&layer->lock);
    wake(news);
    give_back(let_go);
    pthread_mutex_lock(&layer->lock);
    keep_pace(layer, number);
    pthread_mutex_unlock(&layer->lock);
}

// --- BLASTBufferQueue's native methods ---

// T19: a window's queue is named after its view root. Every other belongs to a view inside a window.
static int is_window(java env, void *name) {
    static const char start[] = "VRI[";
    enum { LENGTH = sizeof start - 1 };
    char read[8 * LENGTH] = {0};
    if (name == NULL || JNI(env, JNI_STRING_LENGTH, int, void *)(env, name) < LENGTH) return 0;
    JNI(env, JNI_STRING_REGION, void, void *, int, int, char *)(env, name, 0, LENGTH, read);
    return strncmp(read, start, LENGTH) == 0;
}

static long create(java env, UNUSED void *class, void *name, UNUSED unsigned char follow) {
    static long last_number;
    struct layer *layer = calloc(1, sizeof *layer);
    if (layer == NULL) return 0;
    layer->number = __atomic_add_fetch(&last_number, 1, __ATOMIC_RELAXED);
    layer->paced = !is_window(env, name);
    // Its size comes with the first update.
    layer->window = kd_window_open(1, 1, show, layer);
    if (layer->window == NULL) {
        free(layer);
        return 0;
    }
    pthread_mutex_lock(&all.lock);
    layer->next = all.first;
    all.first = layer;
    pthread_mutex_unlock(&all.lock);
    return (long)layer;
}

static void destroy(UNUSED java env, UNUSED void *class, struct layer *layer) {
    pthread_mutex_lock(&all.lock);
    struct layer **at = &all.first;
    while (*at != NULL && *at != layer) at = &(*at)->next;
    if (*at != NULL) *at = layer->next;
    pthread_mutex_unlock(&all.lock);
    pthread_mutex_lock(&layer->lock);
    layer->closed = 1;
    if (layer->newest != NULL && !has(layer, layer->newest) && layer->newest->fence >= 0)
        close(layer->newest->fence);
    for (int i = 0; i < WITH_DESKTOP; i++)
        if (layer->with_desktop[i] != NULL && layer->with_desktop[i]->fence >= 0)
            close(layer->with_desktop[i]->fence);
    pthread_cond_broadcast(&layer->sent);
    pthread_mutex_unlock(&layer->lock);
    // And with it every picture. The desktop has files of its own for what it still shows, and nobody draws
    // into that memory any more.
    kd_window_close(layer->window);
    free(layer);
}

static void update(UNUSED java env, UNUSED void *class, struct layer *layer, void *control, long width,
                   long height, UNUSED int format) {
    layer->control = control;
    kd_window_resize(layer->window, (int)width, (int)height);
}

// android.view.Surface, for the layer's window.
static void *get_surface(java env, UNUSED void *class, struct layer *layer, UNUSED unsigned char control) {
    static void *(*to_surface)(java, struct window *);  // the same for every thread that finds it
    if (to_surface == NULL) {
        void *library = dlopen("libandroid.so", RTLD_NOW);
        *(void **)&to_surface = library ? dlsym(library, "ANativeWindow_toSurface") : NULL;
        if (to_surface == NULL) return NULL;
    }
    return to_surface(env, kd_window_native(layer->window));
}

// The field Surface.mNativeObject and the method release(), found once, before the first window.
static void *surface_object, *surface_release;

// Surface.copyFrom(queue): the libgui object that the Java Surface is to hold from now on, with a reference
// for it. On a phone this looks into the queue, which is not libgui's here.
static long surface_of_queue(java env, UNUSED void *class, long had, struct layer *layer) {
    void *surface = get_surface(env, NULL, layer, 0);
    if (surface == NULL) return 0;
    long object = JNI(env, JNI_GET_LONG, long, void *, void *)(env, surface, surface_object);
    if (object != had) {
        struct window *native = kd_window_native(layer->window);
        native->common.acquire(&native->common);
    }
    // The Java object made here has a reference of its own.
    JNI(env, JNI_CALL_VOID, void, void *, void *, ...)(env, surface, surface_release);
    return object;
}

// Surface.copyFrom(control), which only a drag's shadow and its like use: on a phone SurfaceFlinger shows
// what is drawn there. The desktop draws its own icon for a drag, so one surface for all of them takes the
// drawing and shows it nowhere. Libgui would follow the control into an object that is not there.
static long surface_of_control(java env, UNUSED void *class, long had, UNUSED long control) {
    static struct layer nowhere = {.nowhere = 1};  // used by the main thread alone
    if (nowhere.window == NULL) nowhere.window = kd_window_open(1, 1, show, &nowhere);
    return nowhere.window == NULL ? 0 : surface_of_queue(env, NULL, had, &nowhere);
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

// SurfaceControl.Transaction and ITransactionReadyCallback, found once, before the first window.
static struct {
    void *transaction, *make, *on_ready;
} ready;

static int find_ready(java env) {
    void *class = JNI(env, JNI_FIND_CLASS, void *, const char *)(
        env, "android/view/SurfaceControl$Transaction");
    void *callback = JNI(env, JNI_FIND_CLASS, void *, const char *)(
        env, "android/gui/ITransactionReadyCallback");
    if (class == NULL || callback == NULL) return 0;
    ready.transaction = JNI(env, JNI_GLOBAL_REF, void *, void *)(env, class);
    ready.make = JNI(env, JNI_METHOD_ID, void *, void *, const char *, const char *)(env, class, "<init>",
                                                                                     "()V");
    ready.on_ready = JNI(env, JNI_METHOD_ID, void *, void *, const char *, const char *)(
        env, callback, "onTransactionReady", "(Landroid/view/SurfaceControl$Transaction;)V");
    return ready.make != NULL && ready.on_ready != NULL;
}

// Asks for the transaction that brings the next pictures to the screen, so as to do something else in the
// same moment. Here a picture and its place always go together, and a transaction does nothing. A
// SurfaceView of a new size waits for the answer without end (T101), so it comes at once. Whoever wants one
// picture alone understands a plain no.
static unsigned char say_ready(java env, UNUSED void *class, UNUSED struct layer *layer, void *callback,
                               unsigned char one_picture) {
    if (one_picture || callback == NULL) return 0;
    void *empty = JNI(env, JNI_NEW_OBJECT, void *, void *, void *, ...)(env, ready.transaction, ready.make);
    if (empty == NULL) return 0;
    JNI(env, JNI_CALL_VOID, void, void *, void *, ...)(env, callback, ready.on_ready, empty);
    return 1;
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
    METHOD("nativeSyncNextTransaction", "(J" READY "Z)Z", say_ready),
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
    METHOD("nativeAidlSyncNextTransaction", "(J" READY "Z)Z", say_ready),
    METHOD("nativeAidlStopContinuousSyncTransaction", "(J)V", nothing),
    METHOD("nativeAidlUpdate", "(JJJJI)V", nothing),
    METHOD("nativeAidlMergeWithNextTransaction", "(JJ)V", nothing),
    METHOD("nativeAidlGetSurfaceForPixelCopy", "(J)Landroid/view/Surface;", nothing),
};

// android.graphics.HardwareRenderer hands the window's queue and its SurfaceControl to the render thread. It
// would take our layer for a C++ object of libgui's and count its references. Without the two it also does
// not wait for SurfaceFlinger's word on when each picture was shown.
static const struct native_method surface_methods[] = {
    METHOD("nativeGetFromBlastBufferQueue", "(JJ)J", surface_of_queue),
    METHOD("nativeGetFromSurfaceControl", "(JJ)J", surface_of_control),
};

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

static int register_all(java env, void *class, const struct native_method *methods, int count) {
    return JNI(env, JNI_REGISTER_NATIVES, int, void *, const struct native_method *, int)(env, class,
                                                                                          methods, count);
}

// 0, or JNI's error: Java has the exception then.
KD_EXPORT int Java_org_kitedroid_window_Layers_replace(java env, UNUSED void *class, void *queue,
                                                       void *surface, void *renderer, void *receiver,
                                                       int fd) {
    wake_fd = fd;
    const char *problem = kd_frames_start();
    if (problem != NULL) {
        __android_log_print(6, "kitedroid", "%s", problem);
        return -1;
    }
    if (!find_frame_data(env) || !find_ready(env)) return -1;
    surface_object = JNI(env, JNI_FIELD_ID, void *, void *, const char *, const char *)(
        env, surface, "mNativeObject", "J");
    surface_release = JNI(env, JNI_METHOD_ID, void *, void *, const char *, const char *)(
        env, surface, "release", "()V");
    if (surface_object == NULL || surface_release == NULL) return -1;
    int error = register_all(env, queue, methods, sizeof methods / sizeof *methods);
    if (error != 0) return error;
    error = register_all(env, surface, surface_methods, sizeof surface_methods / sizeof *surface_methods);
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
    const struct kd_buffer *buffer = layer->newest ? layer->newest->buffer : NULL;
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
    struct kd_picture *picture = layer->newest;
    int done = 0;
    if (at != NULL && picture != NULL && room == 4L * picture->buffer->width * picture->buffer->height) {
        done = kd_picture_read(picture->buffer, picture->fence, at);
        picture->fence = -1;  // waited for, and closed
    }
    pthread_mutex_unlock(&layer->lock);
    return done != 0;
}

// The picture to send now: the newest, unless the desktop has not yet given back two others. Then it is the
// last one sent, and the newest follows when one comes back.
static struct kd_picture *to_send(struct layer *layer) {
    if (layer->newest == NULL || has(layer, layer->newest)) return layer->newest;
    struct kd_picture *last = NULL;
    for (int i = 0; i < WITH_DESKTOP; i++) {
        struct kd_picture *one = layer->with_desktop[i];
        if (one == NULL) return layer->with_desktop[i] = layer->newest;
        if (last == NULL || one->number > last->number) last = one;
    }
    layer->late = 1;
    return last;
}

// What the desktop is to hear of the layer's last picture in the `present` with this number, into 20
// numbers: layer, buffer, width, height, format, modifier, plain, planes, offset and stride of four planes,
// a copy of the buffer's file, a copy of the fence or -1, which picture of the layer it is, from 1, and
// whether it is new to the desktop. The files are the caller's to close. 0 before the first picture. From
// now on nobody draws into the picture until Layers.released: a new one that is not sent after all must be
// given back that way too.
KD_EXPORT unsigned char Java_org_kitedroid_window_Layers_describe(
    java env, UNUSED void *class, struct layer *layer, long present, void *into) {
    enum { COUNT = 20, XB24 = 0x34324258 };
    long about[COUNT] = {0};
    pthread_mutex_lock(&layer->lock);
    int had = layer->newest != NULL && has(layer, layer->newest);
    struct kd_picture *picture = to_send(layer);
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
        if (buffer->plain && buffer->format == RGB_565) {
            // As kd_buffer_widen left it.
            about[4] = XB24;
            about[8] = 0;
            about[9] = 4L * buffer->stride;
        }
        about[16] = dup(buffer->fd);
        about[17] = picture->fence < 0 ? -1 : dup(picture->fence);
        about[18] = picture->number;
        about[19] = !had && picture == layer->newest;
        picture->sent_in = present;
        if (layer->sent_number < picture->number) layer->sent_number = picture->number;
        pthread_cond_broadcast(&layer->sent);
    }
    pthread_mutex_unlock(&layer->lock);
    if (picture != NULL)
        JNI(env, JNI_SET_LONGS, void, void *, int, int, const long *)(env, into, 0, COUNT, about);
    return picture != NULL;
}

// For what draws straight into a window, without Choreographer: a native activity.
KD_EXPORT void Java_org_kitedroid_window_Layers_pace(UNUSED java env, UNUSED void *class,
                                                     struct layer *layer) {
    pthread_mutex_lock(&layer->lock);
    layer->paced = 1;
    pthread_mutex_unlock(&layer->lock);
}

static void released(struct layer *layer, long buffer, long present) {
    struct kd_picture *back = NULL;
    pthread_mutex_lock(&layer->lock);
    for (int i = 0; i < WITH_DESKTOP; i++) {
        struct kd_picture *one = layer->with_desktop[i];
        // Sent once more while this was on its way: it is about an earlier time.
        if (one == NULL || one->buffer->id[0] != buffer || one->sent_in > present) continue;
        layer->with_desktop[i] = NULL;
        // The newest stays ours: nothing has taken its place.
        if (one != layer->newest) back = one;
    }
    char news = !layer->late ? 0 : layer->paced ? 'i' : 'p';
    if (back != NULL) layer->late = 0;
    pthread_mutex_unlock(&layer->lock);
    if (back == NULL) return;
    if (news) wake(news);
    give_back(back);
}

// The desktop has finished with this buffer of the layer with this number, as of that `present`. The layer
// may be gone by now.
KD_EXPORT void Java_org_kitedroid_window_Layers_released(UNUSED java env, UNUSED void *class, long number,
                                                         long buffer, long present) {
    pthread_mutex_lock(&all.lock);
    struct layer *layer = all.first;
    while (layer != NULL && layer->number != number) layer = layer->next;
    // The lock is kept, so that the layer stays.
    if (layer != NULL) released(layer, buffer, present);
    pthread_mutex_unlock(&all.lock);
}

// One fence for both, which it closes.
KD_EXPORT int Java_org_kitedroid_window_Layers_merge(UNUSED java env, UNUSED void *class, int one,
                                                     int other) {
    enum { SYNC_IOC_MERGE = (int)0xc0303e03 };
    struct {
        char name[32];
        int other, merged;
        uint32_t flags, unused;
    } both = {.name = "kite-droid", .other = other, .merged = -1};
    if (ioctl(one, SYNC_IOC_MERGE, &both) != 0) {
        // Slower, and as right.
        kd_fence_wait(other);
        return one;
    }
    close(one);
    close(other);
    return both.merged;
}
