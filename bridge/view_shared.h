// What the two sides of a camera say to each other (docs/camera.md): the app's side is media/camera.c, the
// desktop's view.c. The app is not trusted: view.c takes each value once and checks it. A shared screen
// (M6.4) is one more kind of source behind the same words.
#pragma once

#include <stddef.h>
#include <stdint.h>

// One message is one packet on the app's socket.
enum {
    ASK_LOOK = 1,  // which cameras are there? They are told at the start and after each change as well
    ASK_OPEN,      // pictures of `width` x `height` at least, from this camera
    ASK_CLOSE,
    ASK_RETURN,  // the app has done with a place
};

struct view_asked {
    uint32_t what;
    uint32_t stream;  // the app's own number for it, never 0
    int32_t camera, width, height, rate;  // ASK_OPEN; ASK_RETURN has the place in `camera`
};

enum {
    TOLD_CAMERA = 1,  // one camera and its sizes
    TOLD_LIST,        // the cameras told since the last of these, `count` of them, are all there are
    TOLD_OPEN,        // the memory comes along; or `error`
    TOLD_PICTURE,     // in `place`, which is the app's until ASK_RETURN
    TOLD_CLOSED,      // no more pictures: `error` says why
};

// From the one who looks at the computer's screen, as Android's LENS_FACING counts them.
enum { FACING_PERSON = 0, FACING_AWAY = 1, FACING_ANYWHERE = 2 };

enum { VIEW_MODES = 32, VIEW_PLACES = 4 };
enum { VIEW_WIDEST = 8192 };

enum view_format { VIEW_NONE, VIEW_NV12, VIEW_I420, VIEW_YUY2, VIEW_UYVY, VIEW_RGBX, VIEW_BGRX, VIEW_MJPG };

struct view_mode {
    int32_t width, height, rate;  // the most pictures a second
};

struct view_told {
    uint32_t what, stream;
    int32_t error;  // an errno, or 0
    int32_t camera, facing;
    int32_t width, height, format;
    int32_t full_range, bt709;
    int32_t place, count;
    int64_t size;  // TOLD_OPEN: of each place; TOLD_PICTURE: the bytes used
    int64_t ns;    // CLOCK_MONOTONIC
    struct view_mode modes[VIEW_MODES];  // TOLD_CAMERA alone; the others stop before it
};
#define VIEW_TOLD_HEAD offsetof(struct view_told, modes)

// Where the parts of a picture are in its place. Gives the bytes it needs, 0 for what is no picture.
static inline int64_t view_layout(int format, int width, int height, int64_t at[3], int line[3]) {
    int64_t across = (width + 63) & ~63, high = (height + 1) & ~1;
    at[0] = at[1] = at[2] = 0;
    line[0] = line[1] = line[2] = 0;
    if (width < 16 || height < 16 || width > VIEW_WIDEST || height > VIEW_WIDEST) return 0;
    switch (format) {
        case VIEW_NV12:
            line[0] = line[1] = (int)across;
            at[1] = across * high;
            return across * high * 3 / 2;
        case VIEW_I420:
            line[0] = (int)across;
            line[1] = line[2] = (int)across / 2;
            at[1] = across * high;
            at[2] = at[1] + across * high / 4;
            return across * high * 3 / 2;
        case VIEW_YUY2:
        case VIEW_UYVY:
            line[0] = (int)across * 2;
            return across * 2 * high;
        case VIEW_RGBX:
        case VIEW_BGRX:
            line[0] = (int)across * 4;
            return across * 4 * high;
        case VIEW_MJPG:
            return across * high * 2;
        default:
            return 0;
    }
}
