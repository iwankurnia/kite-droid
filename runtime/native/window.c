/* Android's libandroid_runtime asks libgui for what SurfaceFlinger does on a phone, and there is none: the
 * desktop puts the windows together. Preloaded, so these answers are found before libgui's. The names are
 * the ones the C++ compiler gave the methods.
 */
#include <stdint.h>

#include "bionic.h"

/* android::sp<T>: one pointer. */
struct strong {
    void *to;
};

/* libc++'s std::string, as large as it is; all zeros is the empty one. */
struct text {
    long words[3];
};

/* Android's own functions, looked up once each. */
static void *androids(void **known, const char *name) {
    if (*known == NULL) *known = dlsym(RTLD_DEFAULT, name);
    if (*known == NULL) {
        printf("kite-droid: Android has no %s\n", name);
        abort();
    }
    return *known;
}

/* C++'s operator new: what is made here is deleted there. */
static void *new_object(size_t size) {
    static void *function;
    void *made = ((void *(*)(size_t))androids(&function, "_Znwm"))(size);
    return memset(made, 0, size);
}

static void *new_token(void) {
    enum { MORE_THAN_A_BBINDER = 128 };
    static void *start;
    void *token = new_object(MORE_THAN_A_BBINDER);
    ((void (*)(void *))androids(&start, "_ZN7android7BBinderC1Ev"))(token);
    return token;
}

/* SurfaceComposerClient::createSurfaceChecked. Every window has one of these, and so has much that an app
 * makes itself. SurfaceFlinger would make a layer and give back a token for it; Android's code then only
 * passes the token on, so a token that nobody else knows will do. What is drawn goes the way of layers.c. */
KD_EXPORT int create_surface(void *client, const void *name, uint32_t width, uint32_t height, int format,
                             struct strong *into, int flags, const void *parent, const void *metadata,
                             uint32_t *hint) __asm__("_ZN7android21SurfaceComposerClient20createSurfaceChecked"
                                                     "ERKNS_7String8EjjiPNS_2spINS_14SurfaceControlEEEiRKNS4_"
                                                     "INS_7IBinderEEERKNS_3gui13LayerMetadataEPj");

int create_surface(void *client, const void *name, uint32_t width, uint32_t height, int format,
                   struct strong *into, int flags, const void *parent, const void *metadata, uint32_t *hint) {
    enum { MORE_THAN_A_SURFACE_CONTROL = 1024 };
    typedef void start(void *self, const struct strong *client, const struct strong *token, int number,
                       const struct text *name, uint32_t width, uint32_t height, int format, uint32_t hint,
                       uint32_t flags);
    typedef void hold(const void *self, const void *who);
    static void *start_control, *hold_control;
    static int last_number;
    static const struct text no_name;
    (void)name, (void)parent, (void)metadata;
    struct strong ours = {client}, token = {new_token()};
    void *control = new_object(MORE_THAN_A_SURFACE_CONTROL);
    ((start *)androids(&start_control,
                       "_ZN7android14SurfaceControlC1ERKNS_2spINS_21SurfaceComposerClientEEERKNS1_INS_"
                       "7IBinderEEEiRKNSt3__112basic_stringIcNSA_11char_traitsIcEENSA_9allocatorIcEEEEjjijj"))(
        control, &ours, &token, __atomic_add_fetch(&last_number, 1, __ATOMIC_RELAXED), &no_name, width, height,
        format, 0, (uint32_t)flags);
    ((hold *)androids(&hold_control, "_ZNK7android7RefBase9incStrongEPKv"))(control, into);
    into->to = control;  /* it was empty */
    if (hint != NULL) *hint = 0;
    return 0;
}

/* SurfaceComposerClient::Transaction::apply: hands changes of surfaces to SurfaceFlinger, and crashes
 * where there is none. Where a window lies is the window service's to say (org.kitedroid.window), so the
 * changes are dropped; and forgotten, as after a real apply, for one transaction is used over and over. */
KD_EXPORT int apply_transaction(void *self) __asm__("_ZN7android21SurfaceComposerClient11Transaction5applyEbb");

int apply_transaction(void *self) {
    static void *clear;
    ((void (*)(void *))androids(&clear, "_ZN7android21SurfaceComposerClient11Transaction5clearEv"))(self);
    return 0;
}
