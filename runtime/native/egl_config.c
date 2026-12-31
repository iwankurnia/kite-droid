// What Android asks about the display: its extensions, and the kinds of surface ("configs") it offers.
//
// Mesa's display has no windows ("surfaceless"), so its configs know nothing of them. Ours are the same
// configs with a window's answers added: egl_driver.c makes every surface itself, from any colour format.
#include "graphics.h"

// --- Extensions ---

// Everything else that Mesa has is passed on as it is.
static const struct {
    const char *name;
    enum { ADD, HIDE } what;
} extensions[] = {
    // hwui aborts without it (EglManager::initExtensions). Ours takes the rectangles and needs none of them.
    {"EGL_KHR_swap_buffers_with_damage", ADD},
    // We know how old each buffer's picture is. hwui then draws only what changed.
    {"EGL_EXT_buffer_age", ADD},
    // How Android's buffers become textures: hardware bitmaps, camera and video. eglCreateImage does it.
    {"EGL_ANDROID_image_native_buffer", ADD},
    // MediaCodec's example code, and so many apps, look for a config that can be recorded. All of ours can.
    {"EGL_ANDROID_recordable", ADD},
    // A picture's time. Passed on to the window.
    {"EGL_ANDROID_presentation_time", ADD},
    // Would give Mesa two of Android's functions to call, on a thread that is not Android's then
    // (docs/bridge.md). Mesa keeps its compiled shaders itself.
    {"EGL_ANDROID_blob_cache", HIDE},
    // The same, for messages.
    {"EGL_KHR_debug", HIDE},
    // hwui would ask for windows in another colour space. Ours have one, and nobody converts.
    {"EGL_KHR_gl_colorspace", HIDE},
    // Buffer age is enough, and this one brings a promise: nothing is drawn outside the region named.
    {"EGL_KHR_partial_update", HIDE},
    // Drawing into the buffer that is on the screen. Ours is always handed on first.
    {"EGL_KHR_mutable_render_buffer", HIDE},
    // Mesa's own ways to name a picture's memory. An app could take a buffer's file from them.
    {"EGL_MESA_image_dma_buf_export", HIDE},
    {"EGL_MESA_drm_image", HIDE},
};

enum { ROOM = 4096 };

// Appends the word that starts at `word`, and a blank. Gives the new length; what does not fit is left out.
static size_t append(char *list, size_t length, const char *word, size_t count) {
    if (length + count + 2 > ROOM) return length;
    memcpy(list + length, word, count);
    list[length + count] = ' ';
    list[length + count + 1] = '\0';
    return length + count + 1;
}

static const char *extension_list(const char *mesa) {
    // Built under the lock and then never changed: EGL's texts live as long as the display does.
    static pthread_mutex_t lock;
    static char list[ROOM];
    static size_t length;
    const size_t known = sizeof extensions / sizeof *extensions;
    pthread_mutex_lock(&lock);
    if (length == 0 && mesa != NULL) {
        for (size_t i = 0; i < known; i++)
            if (extensions[i].what == ADD)
                length = append(list, length, extensions[i].name, strlen(extensions[i].name));
        for (const char *at = mesa; *at != '\0';) {
            size_t count = 0;
            while (at[count] != '\0' && at[count] != ' ') count++;
            size_t i = 0;
            while (i < known && (strlen(extensions[i].name) != count ||
                                 strncmp(extensions[i].name, at, count) != 0))
                i++;
            if (i == known && count > 0) length = append(list, length, at, count);
            at += count;
            while (*at == ' ') at++;
        }
    }
    pthread_mutex_unlock(&lock);
    return length ? list : NULL;
}

const char *kd_query_string(EGLDisplay display, int what) {
    const struct kd_egl *egl = kd_egl();
    if (egl == NULL) return NULL;
    const char *said = egl->query_string(display, what);
    // Without a display the question is for the client's extensions, which are Android's own business.
    return what == EGL_EXTENSIONS && display != NULL ? extension_list(said) : said;
}

// --- Configs ---

enum { MOST_CONFIGS = 256, MOST_WANTED = 64 };

static int ask(EGLDisplay display, EGLConfig config, int what) {
    int value = 0;
    kd_egl()->get_config_attrib(display, config, what, &value);
    return value;
}

// Android's number for the colours of a config, or 0 for one that no buffer of Android's has.
static int pixel_format(EGLDisplay display, EGLConfig config) {
    int alpha = ask(display, config, EGL_ALPHA_SIZE);
    switch (ask(display, config, EGL_RED_SIZE) * 100 + ask(display, config, EGL_GREEN_SIZE)) {
        case 808: return alpha ? RGBA_8888 : RGBX_8888;
        case 506: return alpha ? 0 : RGB_565;
        case 1010: return alpha ? RGBA_1010102 : 0;
        case 1616: return alpha ? RGBA_FP16 : 0;
        default: return 0;
    }
}

// Whether a surface of ours can be of this config. Several samples for one pixel would need a second, larger
// buffer that is melted down before each picture is handed on: such configs are not offered.
static int usable(EGLDisplay display, EGLConfig config) {
    return ask(display, config, EGL_SAMPLES) == 0 && pixel_format(display, config) != 0;
}

unsigned kd_get_config_attrib(EGLDisplay display, EGLConfig config, int what, int *value) {
    const struct kd_egl *egl = kd_egl();
    if (egl == NULL) return 0;
    switch (what) {
        case EGL_NATIVE_VISUAL_ID: *value = pixel_format(display, config); return 1;
        case EGL_NATIVE_VISUAL_TYPE: *value = -1; return 1;
        case EGL_NATIVE_RENDERABLE: *value = 0; return 1;
        case EGL_RECORDABLE_ANDROID:
        case EGL_FRAMEBUFFER_TARGET_ANDROID: *value = 1; return 1;
        case EGL_SURFACE_TYPE: *value = EGL_WINDOW_BIT | EGL_PBUFFER_BIT; return 1;
        case EGL_RENDERABLE_TYPE: {
            // Mesa has OpenGL ES 1 as well, but its framebuffer objects cannot be turned over (egl_driver.c),
            // and an app would see itself upside down.
            unsigned known = egl->get_config_attrib(display, config, what, value);
            *value &= ~EGL_OPENGL_ES_BIT;
            return known;
        }
        default: return egl->get_config_attrib(display, config, what, value);
    }
}

// Leaves out what is not ours to offer, and hands on as many as there is room for.
static unsigned hand_on(EGLDisplay display, EGLConfig *found, int count, EGLConfig *into, int most,
                        int *given) {
    int kept = 0;
    for (int i = 0; i < count; i++)
        if (usable(display, found[i])) found[kept++] = found[i];
    if (into == NULL) {
        *given = kept;
        return 1;
    }
    *given = kept < most ? kept : most;
    for (int i = 0; i < *given; i++) into[i] = found[i];
    return 1;
}

unsigned kd_get_configs(EGLDisplay display, EGLConfig *into, int most, int *count) {
    static const int all[] = {EGL_NONE};
    return kd_choose_config(display, all, into, most, count);
}

unsigned kd_choose_config(EGLDisplay display, const int *wanted, EGLConfig *into, int most, int *count) {
    static const int nothing[] = {EGL_NONE};
    const struct kd_egl *egl = kd_egl();
    if (egl == NULL || count == NULL) return 0;
    int asked[MOST_WANTED * 2 + 5];
    int length = 0, format = -1, red = 0, once = 0;
    for (const int *at = wanted ? wanted : nothing; *at != EGL_NONE && length < MOST_WANTED * 2; at += 2) {
        switch (at[0]) {
            // Of a window's making, which Mesa's display does not know. Ours take all of them.
            case EGL_RECORDABLE_ANDROID:
            case EGL_FRAMEBUFFER_TARGET_ANDROID:
            case EGL_NATIVE_RENDERABLE:
            case EGL_NATIVE_VISUAL_TYPE:
            case EGL_SURFACE_TYPE: continue;
            case EGL_NATIVE_VISUAL_ID: format = at[1]; continue;
            case EGL_RED_SIZE: red = at[1]; break;
            case EGL_CONFIG_ID: once = 1; break;
            case EGL_RENDERABLE_TYPE:
                if (at[1] != -1 && (at[1] & EGL_OPENGL_ES_BIT)) {
                    kd_warn("an app asks for OpenGL ES 1, which is not there");
                    *count = 0;
                    return 1;
                }
                break;
        }
        asked[length++] = at[0];
        asked[length++] = at[1];
    }
    // Left out, it means "a window's", and Mesa would find nothing.
    asked[length++] = EGL_SURFACE_TYPE;
    asked[length++] = EGL_PBUFFER_BIT;
    asked[length] = EGL_NONE;

    EGLConfig found[MOST_CONFIGS], sorted[MOST_CONFIGS];
    int all = 0;
    if (!egl->choose_config(display, asked, found, MOST_CONFIGS, &all)) return 0;
    // EGL puts the deepest colours first, and an app that asks for "at least 8" and takes the first one, as
    // hwui does, would get 10 or 16. Phones answer with what was asked for, and so do we.
    int kept = 0;
    for (int deeper = 0; deeper < 2; deeper++)
        for (int i = 0; i < all; i++) {
            if (!once && deeper != (red <= 8 && ask(display, found[i], EGL_RED_SIZE) > 8)) continue;
            if (once && deeper) continue;
            if (format >= 0 && pixel_format(display, found[i]) != format) continue;
            sorted[kept++] = found[i];
        }
    return hand_on(display, sorted, kept, into, most, count);
}
