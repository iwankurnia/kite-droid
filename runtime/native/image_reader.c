// android.media.ImageReader's native methods, on the image reader of Android's own NDK (docs/camera.md):
// Android's libmedia_jni.so, which has the original, cannot be loaded here (media_jni.c). The Java side is
// org.kitedroid.media.ImageReaders.
#include <stdint.h>

#include "bionic.h"
#include "graphics.h"
#include "jni.h"

struct image_listener {
    void *receiver;
    void (*available)(void *receiver, void *reader);
};

// Written once, by the class's static block.
static struct {
    int (*new_reader)(int width, int height, uint64_t usage, int most, uint32_t format, int colours,
                      void **reader);
    void (*delete_reader)(void *reader);
    int (*set_listener)(void *reader, struct image_listener *listener);
    int (*get_window)(void *reader, struct window **window);
    int (*acquire)(void *reader, void **image);
    void (*delete_image)(void *image);
    int (*time)(const void *image, int64_t *ns);
    int (*width)(const void *image, int *width);
    int (*height)(const void *image, int *height);
    int (*plane)(const void *image, int plane, uint8_t **data, int *length);
    int (*row)(const void *image, int plane, int *bytes);
    int (*pixel)(const void *image, int plane, int *bytes);
    int (*buffer)(const void *image, void **hardware_buffer);
    jobject (*to_surface)(kd_jni, struct window *);
    jobject (*to_hardware_buffer)(kd_jni, void *);
} android;
// These too.
static void *machine;  // JavaVM *
static jclass answers;
static jmethodID arrived;
static pthread_key_t leaving;  // its value makes a thread say goodbye to Java as it ends

enum { VM_DETACH = 5, VM_ATTACH_AS_DAEMON = 7 };
enum { ACQUIRE_SUCCESS, ACQUIRE_NO_BUFS, ACQUIRE_MAX_IMAGES };  // ImageReader.java
enum { NO_BUFFER = -30001, MAX_IMAGES = -30002 };               // NdkMediaError.h

struct reader {
    void *reader;
    struct window *window;
    jobject weak;  // a global reference to the reader's own weak one
    // T91: held around each call that takes the reader's lock, so that after `closing` nobody waits for it.
    pthread_mutex_t lock;
    int closing;
};

static void **vm_table(void) {
    return *(void ***)machine;
}

static void say_goodbye(void *ignored) {
    (void)ignored;
    ((int (*)(void *))vm_table()[VM_DETACH])(machine);
}

// For a thread of ours or of the reader's own. Attached again, it is given the same.
static kd_jni attached(void) {
    kd_jni env = NULL;
    if (((int (*)(void *, kd_jni *, void *))vm_table()[VM_ATTACH_AS_DAEMON])(machine, &env, NULL) != 0)
        return NULL;
    pthread_setspecific(leaving, machine);
    return env;
}

static void available(void *receiver, void *ignored) {
    struct reader *r = receiver;
    (void)ignored;
    pthread_mutex_lock(&r->lock);
    int closing = r->closing;
    pthread_mutex_unlock(&r->lock);
    kd_jni env = closing ? NULL : attached();
    if (env) KD_JNI(env, JNI_CALL_STATIC_VOID, void, jclass, jmethodID, ...)(env, answers, arrived, r->weak);
}

KD_EXPORT jint Java_org_kitedroid_media_ImageReaders_nativeFind(kd_jni env, jclass self) {
    static const struct {
        const char *library, *name;
        void *into;
    } wanted[] = {
        {"libmediandk.so", "AImageReader_newWithDataSpace", &android.new_reader},
        {"libmediandk.so", "AImageReader_delete", &android.delete_reader},
        {"libmediandk.so", "AImageReader_setImageListener", &android.set_listener},
        {"libmediandk.so", "AImageReader_getWindow", &android.get_window},
        {"libmediandk.so", "AImageReader_acquireNextImage", &android.acquire},
        {"libmediandk.so", "AImage_delete", &android.delete_image},
        {"libmediandk.so", "AImage_getTimestamp", &android.time},
        {"libmediandk.so", "AImage_getWidth", &android.width},
        {"libmediandk.so", "AImage_getHeight", &android.height},
        {"libmediandk.so", "AImage_getPlaneData", &android.plane},
        {"libmediandk.so", "AImage_getPlaneRowStride", &android.row},
        {"libmediandk.so", "AImage_getPlanePixelStride", &android.pixel},
        {"libmediandk.so", "AImage_getHardwareBuffer", &android.buffer},
        {"libandroid.so", "ANativeWindow_toSurface", &android.to_surface},
        {"libandroid.so", "AHardwareBuffer_toHardwareBuffer", &android.to_hardware_buffer},
    };
    for (size_t i = 0; i < sizeof wanted / sizeof *wanted; i++) {
        void *library = dlopen(wanted[i].library, RTLD_NOW);
        void *function = library ? dlsym(library, wanted[i].name) : NULL;
        if (function == NULL) {
            kd_warn("no image readers: %s", dlerror());
            return -1;
        }
        memcpy(wanted[i].into, &function, sizeof function);
    }
    KD_JNI(env, JNI_GET_JAVA_VM, int, void **)(env, &machine);
    answers = KD_JNI(env, JNI_NEW_GLOBAL_REF, jobject, jobject)(env, self);
    arrived = KD_JNI(env, JNI_GET_STATIC_METHOD_ID, jmethodID, jclass, const char *, const char *)(
        env, self, "arrived", "(Ljava/lang/Object;)V");
    return arrived && pthread_key_create(&leaving, say_goodbye) == 0 ? 0 : -1;
}

KD_EXPORT jlong Java_org_kitedroid_media_ImageReaders_nativeOpen(kd_jni env, jclass self, jobject weak,
                                                                 jint width, jint height, jint most,
                                                                 jlong usage, jint format, jint colours) {
    (void)self;
    struct reader *r = calloc(1, sizeof *r);
    if (r == NULL) return 0;
    int problem =
        android.new_reader(width, height, (uint64_t)usage, most, (uint32_t)format, colours, &r->reader);
    if (problem != 0) {
        kd_warn("no image reader of %d x %d, format %#x, usage %#lx: %d", width, height, format, usage,
                problem);
        free(r);
        return 0;
    }
    r->weak = KD_JNI(env, JNI_NEW_GLOBAL_REF, jobject, jobject)(env, weak);
    android.get_window(r->reader, &r->window);
    struct image_listener listener = {r, available};
    android.set_listener(r->reader, &listener);
    return (jlong)(intptr_t)r;
}

static void *delete(void *given) {
    struct reader *r = given;
    android.delete_reader(r->reader);
    kd_jni env = attached();
    if (env) KD_JNI(env, JNI_DELETE_GLOBAL_REF, void, jobject)(env, r->weak);
    free(r);
    return NULL;
}

KD_EXPORT void Java_org_kitedroid_media_ImageReaders_nativeShut(kd_jni env, jclass self, jlong handle) {
    struct reader *r = (struct reader *)(intptr_t)handle;
    long thread;
    (void)env;
    (void)self;
    pthread_mutex_lock(&r->lock);
    r->closing = 1;
    pthread_mutex_unlock(&r->lock);
    // It waits for the thread that tells of pictures, and the app's listener may be running on that one and
    // waiting for the Java reader, which whoever closes it holds.
    if (pthread_create(&thread, NULL, delete, r) == 0) pthread_detach(thread);
}

KD_EXPORT jobject Java_org_kitedroid_media_ImageReaders_nativeSurface(kd_jni env, jclass self,
                                                                      jlong handle) {
    (void)self;
    return android.to_surface(env, ((struct reader *)(intptr_t)handle)->window);
}

KD_EXPORT jint Java_org_kitedroid_media_ImageReaders_nativeWidth(kd_jni env, jclass self, jlong image) {
    int width = 0;
    (void)env;
    (void)self;
    android.width((void *)(intptr_t)image, &width);
    return width;
}

KD_EXPORT jint Java_org_kitedroid_media_ImageReaders_nativeHeight(kd_jni env, jclass self, jlong image) {
    int height = 0;
    (void)env;
    (void)self;
    android.height((void *)(intptr_t)image, &height);
    return height;
}

// into = {the image, its time, then for each of `planes`: address, bytes, row, pixel}
KD_EXPORT jint Java_org_kitedroid_media_ImageReaders_nativeAcquire(kd_jni env, jclass self, jlong handle,
                                                                   jint planes, jobject into) {
    struct reader *r = (struct reader *)(intptr_t)handle;
    (void)self;
    int64_t *words = KD_JNI(env, JNI_GET_DIRECT_BUFFER_ADDRESS, void *, jobject)(env, into);
    void *image = NULL;
    pthread_mutex_lock(&r->lock);
    int got = r->closing ? NO_BUFFER : android.acquire(r->reader, &image);
    pthread_mutex_unlock(&r->lock);
    if (got != 0 || image == NULL) return got == MAX_IMAGES ? ACQUIRE_MAX_IMAGES : ACQUIRE_NO_BUFS;
    words[0] = (int64_t)(intptr_t)image;
    android.time(image, &words[1]);
    for (int i = 0; i < planes; i++) {
        uint8_t *at = NULL;
        int length = 0, row = 0, pixel = 0;
        int problem = android.plane(image, i, &at, &length);
        if (problem != 0) kd_warn("an image's memory cannot be read: %d", problem);
        // A JPEG picture has neither: bytes in a row.
        if (android.row(image, i, &row) != 0) row = 0;
        if (android.pixel(image, i, &pixel) != 0) pixel = 0;
        int64_t plane[] = {(int64_t)(intptr_t)at, at ? length : 0, row, pixel};
        memcpy(words + 2 + 4 * i, plane, sizeof plane);
    }
    return ACQUIRE_SUCCESS;
}

KD_EXPORT jobject Java_org_kitedroid_media_ImageReaders_nativeView(kd_jni env, jclass self, jlong at,
                                                                   jlong size) {
    (void)self;
    return KD_JNI(env, JNI_NEW_DIRECT_BUFFER, jobject, void *, jlong)(env, (void *)(intptr_t)at, size);
}

// The reader is 0 once it is closed: its images may outlive it.
KD_EXPORT void Java_org_kitedroid_media_ImageReaders_nativeRelease(kd_jni env, jclass self, jlong handle,
                                                                   jlong image) {
    struct reader *r = (struct reader *)(intptr_t)handle;
    (void)env;
    (void)self;
    if (r) pthread_mutex_lock(&r->lock);
    android.delete_image((void *)(intptr_t)image);
    if (r) pthread_mutex_unlock(&r->lock);
}

KD_EXPORT jobject Java_org_kitedroid_media_ImageReaders_nativeBuffer(kd_jni env, jclass self, jlong image) {
    void *buffer = NULL;
    (void)self;
    if (android.buffer((void *)(intptr_t)image, &buffer) != 0 || buffer == NULL) return NULL;
    return android.to_hardware_buffer(env, buffer);
}
