/* Draws pictures into three buffers and sends each over a socket, 60 times a second, as an app would.
 *
 *   producer SOCKET kind=chip|memory [width=] [height=] [seconds=] [bands=] [heavy=] [buffers=]
 *            [still=FILE] [linear=1] [early=1]
 *
 * chip:    buffers of the graphics chip (GBM, drawn with EGL), sent as dmabufs. Nothing waits for the chip.
 * memory:  plain shared memory, painted by the processor: the way back where buffers cannot be shared.
 * still:   one picture of fine detail, also written to FILE as the buffer really holds it (RGBA rows).
 * heavy:   turns of a loop per pixel, so that the chip is still drawing when the picture is sent.
 * early:   memory only: send first and paint afterwards, slowly. A fault on purpose: the check for torn
 *          pictures has to find it.
 *
 * At the end it prints one line of JSON.
 */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>
#include <GLES2/gl2ext.h>
#include <drm_fourcc.h>
#include <errno.h>
#include <fcntl.h>
#include <gbm.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define MOST_BUFFERS 8
#define MOST_MODIFIERS 64
#define PLANES 4

struct buffer_message {
    uint32_t kind; /* 1: a new buffer */
    uint32_t index, width, height, fourcc, planes;
    uint32_t stride[PLANES], offset[PLANES];
    uint64_t modifier;
    uint32_t in_memory, unused;
};

struct frame_message {
    uint32_t kind; /* 2: a picture is in the buffer */
    uint32_t index, number, unused;
    int64_t sent_ns;
};

struct buffer {
    struct buffer_message about;
    int planes[PLANES];
    GLuint target;
    uint8_t *pixels;
    int free;
};

static struct {
    int memory, width, height, seconds, bands, heavy, buffers, linear, early;
    const char *still;
} options = {.width = 1920, .height = 1080, .seconds = 10, .bands = 1, .buffers = 3};

static void fail(const char *what) {
    fprintf(stderr, "producer: %s (errno: %s, EGL: 0x%x)\n", what, strerror(errno), eglGetError());
    exit(1);
}

static int64_t now_ns(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec * 1000000000LL + now.tv_nsec;
}

static void send_buffer(int link, struct buffer *buffer) {
    int count = buffer->about.in_memory ? 1 : (int)buffer->about.planes;
    char control[CMSG_SPACE(sizeof(int) * PLANES)] = {0};
    struct iovec data = {&buffer->about, sizeof buffer->about};
    struct msghdr message = {.msg_iov = &data, .msg_iovlen = 1, .msg_control = control};
    message.msg_controllen = CMSG_SPACE(sizeof(int) * count);
    struct cmsghdr *header = CMSG_FIRSTHDR(&message);
    header->cmsg_level = SOL_SOCKET;
    header->cmsg_type = SCM_RIGHTS;
    header->cmsg_len = CMSG_LEN(sizeof(int) * count);
    memcpy(CMSG_DATA(header), buffer->planes, sizeof(int) * count);
    if (sendmsg(link, &message, MSG_NOSIGNAL) < 0) fail("sending a buffer");
}

/* --- The chip --- */

static const char *VERTEX = "#version 300 es\n"
                            "void main() { gl_Position = vec4(float(gl_VertexID % 2) * 4.0 - 1.0,"
                            " float(gl_VertexID / 2) * 4.0 - 1.0, 0.0, 1.0); }";
/* Red and green say which picture it is, everywhere; blue is a bar that moves. */
static const char *MOVING = "#version 300 es\nprecision highp float; precision highp int;\n"
                            "uniform int number, heavy; out vec4 colour;\n"
                            "void main() { float w = gl_FragCoord.x;\n"
                            "for (int i = 0; i < heavy; i++) w = fract(sin(w) * 43758.5) + gl_FragCoord.x;\n"
                            "int away = (int(gl_FragCoord.x) - number * 8) & 1023;\n"
                            "colour = vec4(float(number & 255), float((number >> 8) & 255),\n"
                            "  away < 64 && w > -1.0 ? 255.0 : 0.0, 255.0) / 255.0; }";
/* Every pixel differs from its neighbours, so any mixing of two shows; no two rows are the same. */
static const char *DETAIL = "#version 300 es\nprecision highp float; precision highp int;\n"
                            "uniform int number, heavy; out vec4 colour;\n"
                            "void main() { int x = int(gl_FragCoord.x), y = int(gl_FragCoord.y);\n"
                            "colour = vec4(float((x * 7 + y * 13) & 255), float((x ^ y) & 255),\n"
                            "  float(((x + y) & 1) * 200 + (y >> 8) * 8), 255.0) / 255.0; }";

static EGLDisplay display;
static struct gbm_device *device;

static GLuint make_program(const char *fragment) {
    GLuint program = glCreateProgram();
    const char *sources[] = {VERTEX, fragment};
    for (int i = 0; i < 2; i++) {
        GLuint shader = glCreateShader(i ? GL_FRAGMENT_SHADER : GL_VERTEX_SHADER);
        glShaderSource(shader, 1, &sources[i], NULL);
        glCompileShader(shader);
        glAttachShader(program, shader);
    }
    glLinkProgram(program);
    GLint linked;
    glGetProgramiv(program, GL_LINK_STATUS, &linked);
    if (!linked) fail("linking the drawing program");
    return program;
}

/* What the viewer can show and this chip can draw into. */
static int common_modifiers(const uint64_t *shown, int count, uint64_t *common) {
    PFNEGLQUERYDMABUFMODIFIERSEXTPROC query = (void *)eglGetProcAddress("eglQueryDmaBufModifiersEXT");
    EGLuint64KHR drawn[MOST_MODIFIERS];
    EGLBoolean external[MOST_MODIFIERS];
    EGLint found = 0;
    int kept = 0;
    if (!query || !query(display, DRM_FORMAT_XBGR8888, MOST_MODIFIERS, drawn, external, &found))
        fail("asking for the chip's buffer layouts");
    for (int i = 0; i < found; i++)
        for (int j = 0; j < count && !external[i]; j++)
            if (drawn[i] == shown[j] && (!options.linear || !drawn[i])) {
                common[kept++] = drawn[i];
                break;
            }
    return kept;
}

static void start_chip(void) {
    int node = open("/dev/dri/renderD128", O_RDWR | O_CLOEXEC);
    device = node < 0 ? NULL : gbm_create_device(node);
    if (!device) fail("opening the graphics chip");
    display = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, device, NULL);
    EGLint attributes[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_NONE};
    eglInitialize(display, NULL, NULL);
    eglBindAPI(EGL_OPENGL_ES_API);
    EGLContext context = eglCreateContext(display, EGL_NO_CONFIG_KHR, EGL_NO_CONTEXT, attributes);
    if (!context || !eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context)) fail("starting EGL");
}

static void make_on_chip(struct buffer *buffer, const uint64_t *modifiers, int count) {
    static const EGLint NAMES[PLANES][5] = {
#define PLANE(n)                                                                                             \
    {EGL_DMA_BUF_PLANE##n##_FD_EXT, EGL_DMA_BUF_PLANE##n##_OFFSET_EXT, EGL_DMA_BUF_PLANE##n##_PITCH_EXT,     \
     EGL_DMA_BUF_PLANE##n##_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE##n##_MODIFIER_HI_EXT}
        PLANE(0), PLANE(1), PLANE(2), PLANE(3)};
    struct buffer_message *about = &buffer->about;
    struct gbm_bo *bo = gbm_bo_create_with_modifiers2(device, options.width, options.height,
                                                      GBM_FORMAT_XBGR8888, modifiers, count,
                                                      GBM_BO_USE_RENDERING);
    if (!bo) fail("making a buffer");
    about->planes = gbm_bo_get_plane_count(bo);
    about->modifier = gbm_bo_get_modifier(bo);
    EGLint list[64] = {EGL_WIDTH, options.width, EGL_HEIGHT, options.height,
                       EGL_LINUX_DRM_FOURCC_EXT, DRM_FORMAT_XBGR8888};
    int at = 6;
    for (int plane = 0; plane < (int)about->planes; plane++) {
        buffer->planes[plane] = gbm_bo_get_fd_for_plane(bo, plane);
        about->stride[plane] = gbm_bo_get_stride_for_plane(bo, plane);
        about->offset[plane] = gbm_bo_get_offset(bo, plane);
        EGLint values[] = {buffer->planes[plane], about->offset[plane], about->stride[plane],
                           about->modifier & 0xffffffff, about->modifier >> 32};
        for (int i = 0; i < 5; i++) {
            list[at++] = NAMES[plane][i];
            list[at++] = values[i];
        }
    }
    list[at] = EGL_NONE;
    PFNEGLCREATEIMAGEKHRPROC create = (void *)eglGetProcAddress("eglCreateImageKHR");
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC take = (void *)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    EGLImageKHR image = create(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, list);
    if (!image) fail("taking the buffer into EGL");
    GLuint texture;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    take(GL_TEXTURE_2D, image);
    glGenFramebuffers(1, &buffer->target);
    glBindFramebuffer(GL_FRAMEBUFFER, buffer->target);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) fail("drawing into the buffer");
}

static void draw_on_chip(struct buffer *buffer, GLuint program, uint32_t number) {
    glBindFramebuffer(GL_FRAMEBUFFER, buffer->target);
    glViewport(0, 0, options.width, options.height);
    glUseProgram(program);
    glUniform1i(glGetUniformLocation(program, "number"), number);
    glUniform1i(glGetUniformLocation(program, "heavy"), options.heavy);
    glEnable(GL_SCISSOR_TEST);
    for (int band = 0; band < options.bands; band++) {
        int from = options.height * band / options.bands, to = options.height * (band + 1) / options.bands;
        glScissor(0, from, options.width, to - from);
        glDrawArrays(GL_TRIANGLES, 0, 3);
        glFlush(); /* Each band is work of its own, so a reader that does not wait finds half a picture. */
    }
}

/* --- Plain memory --- */

static void make_in_memory(struct buffer *buffer) {
    size_t size = (size_t)options.width * 4 * options.height;
    buffer->planes[0] = memfd_create("picture", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    if (buffer->planes[0] < 0 || ftruncate(buffer->planes[0], size)) fail("making shared memory");
    /* The viewer maps this; without the seal an app could shorten it and end the viewer with SIGBUS. */
    if (fcntl(buffer->planes[0], F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_SEAL)) fail("sealing shared memory");
    buffer->pixels = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, buffer->planes[0], 0);
    if (buffer->pixels == MAP_FAILED) fail("mapping shared memory");
    buffer->about.in_memory = 1;
    buffer->about.planes = 1;
    buffer->about.stride[0] = options.width * 4;
}

static void paint(struct buffer *buffer, uint32_t number) {
    for (int y = 0; y < options.height; y++) {
        uint32_t *row = (uint32_t *)(buffer->pixels + (size_t)y * options.width * 4);
        for (int x = 0; x < options.width; x++) {
            if (options.still)
                row[x] = 0xff000000u | (((x + y) & 1) * 200 + (y >> 8) * 8) << 16 | ((x ^ y) & 255) << 8 |
                         ((x * 7 + y * 13) & 255);
            else
                row[x] = (((x - (int)number * 8) & 1023) < 64 ? 0xffff0000u : 0xff000000u) |
                         (number & 0xffff);
        }
        if (options.early && y % 108 == 107) usleep(1000);
    }
}

static void write_still(struct buffer *buffer) {
    size_t size = (size_t)options.width * 4 * options.height;
    uint8_t *pixels = buffer->pixels ? buffer->pixels : malloc(size);
    if (!buffer->pixels)
        glReadPixels(0, 0, options.width, options.height, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    FILE *file = fopen(options.still, "wb");
    if (!file || fwrite(pixels, 1, size, file) != size || fclose(file)) fail("writing the picture");
}

/* --- Sixty times a second --- */

static int take_back(int link, struct buffer *buffers, int wait_ms) {
    struct pollfd look = {link, POLLIN, 0};
    uint32_t index;
    while (poll(&look, 1, wait_ms) > 0) {
        ssize_t length = recv(link, &index, sizeof index, MSG_DONTWAIT);
        if (length <= 0) return 0;
        if (index >= (uint32_t)options.buffers) fail("the viewer gave back a buffer there is none of");
        buffers[index].free = 1;
        wait_ms = 0;
    }
    return 1;
}

static void read_options(int count, char **words) {
    struct {
        const char *name;
        int *value;
    } numbers[] = {{"width=", &options.width},     {"height=", &options.height},
                   {"seconds=", &options.seconds},
                   {"bands=", &options.bands},     {"heavy=", &options.heavy},   {"linear=", &options.linear},
                   {"buffers=", &options.buffers}, {"early=", &options.early}};
    for (int i = 0; i < count; i++) {
        int known = !strcmp(words[i], "kind=chip");
        if (!strcmp(words[i], "kind=memory")) known = options.memory = 1;
        if (!strncmp(words[i], "still=", 6)) known = (options.still = words[i] + 6) != NULL;
        for (size_t j = 0; j < sizeof numbers / sizeof *numbers; j++)
            if (!strncmp(words[i], numbers[j].name, strlen(numbers[j].name))) {
                *numbers[j].value = atoi(words[i] + strlen(numbers[j].name));
                known = 1;
            }
        if (!known) fail(words[i]);
    }
    if (options.buffers > MOST_BUFFERS) fail("too many buffers");
}

int main(int count, char **words) {
    if (count < 3) fail("producer SOCKET kind=chip|memory ...");
    int link = atoi(words[1]);
    read_options(count - 2, words + 2);

    uint64_t shown[MOST_MODIFIERS], common[MOST_MODIFIERS];
    ssize_t length = recv(link, shown, sizeof shown, 0);
    if (length < (ssize_t)(2 * sizeof *shown)) fail("hearing what the viewer can show");
    if (!options.width) { /* None asked for: as many pixels as the viewer's widget covers. */
        options.width = shown[0];
        options.height = shown[1];
    }
    struct buffer buffers[MOST_BUFFERS] = {0};
    GLuint program = 0;
    int layouts = 0;
    if (!options.memory) {
        start_chip();
        layouts = common_modifiers(shown + 2, length / sizeof *shown - 2, common);
        if (!layouts) fail("no buffer layout in common with the viewer");
        program = make_program(options.still ? DETAIL : MOVING);
    }
    for (int i = 0; i < options.buffers; i++) {
        buffers[i].about = (struct buffer_message){.kind = 1, .index = i, .width = options.width,
                                                   .height = options.height, .fourcc = DRM_FORMAT_XBGR8888};
        if (options.memory)
            make_in_memory(&buffers[i]);
        else
            make_on_chip(&buffers[i], common, layouts);
        buffers[i].free = 1;
        send_buffer(link, &buffers[i]);
    }

    int64_t start = now_ns(), step = 1000000000LL / 60;
    uint32_t number = 0, sent = 0, none_free = 0, late = 0;
    uint32_t last = options.still ? 1 : options.seconds * 60;
    for (; number < last && take_back(link, buffers, 0); number++) {
        struct buffer *buffer = NULL;
        for (int i = 0; i < options.buffers && !buffer; i++)
            if (buffers[i].free) buffer = &buffers[i];
        if (buffer) {
            struct frame_message frame = {.kind = 2, .index = buffer - buffers, .number = number};
            if (options.memory && !options.early) paint(buffer, number);
            if (!options.memory) draw_on_chip(buffer, program, number);
            if (options.still) write_still(buffer);
            frame.sent_ns = now_ns();
            buffer->free = 0;
            if (send(link, &frame, sizeof frame, MSG_NOSIGNAL) < 0) break;
            if (options.early) paint(buffer, number);
            sent++;
        } else {
            none_free++;
        }
        int64_t next = start + (number + 1) * step;
        if (now_ns() > next) late++;
        struct timespec until = {next / 1000000000LL, next % 1000000000LL};
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &until, NULL);
    }
    /* A still picture stays until the viewer goes. */
    while (options.still && take_back(link, buffers, -1)) {
    }
    printf("{\"sent\": %u, \"none_free\": %u, \"late\": %u, \"modifier\": \"0x%llx\", \"planes\": %u}\n",
           sent, none_free, late, (unsigned long long)buffers[0].about.modifier, buffers[0].about.planes);
    return 0;
}
