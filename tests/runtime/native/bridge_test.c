// The bridge to the desktop's C library, asked from Android's threads: the usage at the end says how
#include "bridge.h"
#include "program.h"

#define SIGUSR1 10
#define SIGUSR2 12

#define check(true_thing, ...)                          \
    do {                                                \
        if (!(true_thing)) {                            \
            dprintf(1, "line %d: ", __LINE__);          \
            dprintf(1, __VA_ARGS__);                    \
            dprintf(1, "\n");                           \
            abort();                                    \
        }                                               \
    } while (0)

static void *find(const char *library, const char *function) {
    void *found = kd_bridge_find(library, function);
    check(found != NULL, "%s: %s", function, kd_bridge_problem());
    return found;
}

static double now(void) {
    struct timespec time;
    clock_gettime(CLOCK_MONOTONIC, &time);
    return (double)time.tv_sec + (double)time.tv_nsec / 1e9;
}

// What a handler finds must be its own thread's: Bionic's idea of who it is, and its errno.

static pthread_key_t mine;
static long arrived, wrong;

static void look(int signal) {
    (void)signal;
    int kept = errno;
    long *thread = pthread_getspecific(mine);
    // A wrong thread register gives another thread's data or none, if it does not crash here.
    if (thread == NULL || *thread != gettid()) __atomic_fetch_add(&wrong, 1, __ATOMIC_RELAXED);
    __atomic_fetch_add(&arrived, 1, __ATOMIC_RELAXED);
    errno = kept;
}

static void handle(int signal) {
    struct sigaction action = {.sa_handler = look};
    check(sigaction(signal, &action, NULL) == 0, "no handler");
}

struct {
    double (*fma)(double, double, double);
    int (*ffsll)(long long);
    int (*snprintf)(char *, size_t, const char *, ...);
    long (*strtol)(const char *, char **, int);
    int *(*errno_location)(void);
} desktop;

static void find_functions(void) {
    desktop.fma = find("libm.so.6", "fma");
    desktop.ffsll = find("libc.so.6", "ffsll");
    desktop.snprintf = find("libc.so.6", "snprintf");
    desktop.strtol = find("libc.so.6", "strtol");
    desktop.errno_location = find("libc.so.6", "__errno_location");
}

static long calls_each;
static int worker_count, workers_ready, workers_at_work;

static void wait_until(int *number, int wanted) {
    while (__atomic_load_n(number, __ATOMIC_SEQ_CST) != wanted) {
        struct timespec moment = {0, 1000000};
        nanosleep(&moment, NULL);
    }
}

static void *worker(void *argument) {
    long number = (long)argument, thread = gettid();
    pthread_setspecific(mine, &thread);
    // All start together: the first must not be done before the last is there.
    __atomic_fetch_add(&workers_ready, 1, __ATOMIC_SEQ_CST);
    wait_until(&workers_ready, worker_count);
    int *theirs = NULL;
    for (long i = 0; i < calls_each; i++) {
        if (i & 1) {
            double x = (double)(number + i);
            double got = desktop.fma(x, 3, 0.5);
            check(got == x * 3 + 0.5, "fma: %f", got);
        } else {
            int bit = (int)(i / 2 % 64);
            int got = desktop.ffsll((long long)(1ull << bit));
            check(got == bit + 1, "ffsll: %d", got);
        }
        if (i % 1000 != 0) continue;
        // More than the registers hold: the rest is on the stack.
        const char *many = "%ld %d %d %d %d %d %.1f %.1f %.1f %.1f %.1f %.1f %.1f %.1f %.1f";
        char text[128];
        int size = desktop.snprintf(text, sizeof text, many,
                                    number, 1, 2, 3, 4, 5, .1, .2, .3, .4, .5, .6, .7, .8, .9);
        char expected[128];
        snprintf(expected, sizeof expected, "%ld 1 2 3 4 5 0.1 0.2 0.3 0.4 0.5 0.6 0.7 0.8 0.9", number);
        check(size == (int)strlen(expected) && strcmp(text, expected) == 0, "snprintf: %s", text);
        // glibc's errno is this thread's own there, and Bionic's is not touched.
        errno = 77;
        int *location = desktop.errno_location();
        check(theirs == NULL || theirs == location, "another partner");
        theirs = location;
        *theirs = 0;
        desktop.strtol("99999999999999999999999", NULL, 10);
        check(*theirs == 34, "errno there: %d", *theirs);  // ERANGE
        check(errno == 77, "errno here: %d", errno);
    }
    __atomic_fetch_sub(&workers_at_work, 1, __ATOMIC_SEQ_CST);
    // Joined only when all are done, so a signal never goes to a thread that has ended.
    wait_until(&workers_at_work, 0);
    return NULL;
}

// calls THREADS CALLS SIGNALS: that many calls on each thread, with that many signals a second between them
static int calls(long threads, long each, long signals) {
    handle(SIGUSR1);  // before the bridge starts
    find_functions();
    handle(SIGUSR2);  // and after
    calls_each = each;
    long worker_threads[256];
    check(threads <= 256, "at most 256 threads");
    double started = now();
    worker_count = workers_at_work = (int)threads;
    for (long i = 0; i < threads; i++)
        check(pthread_create(&worker_threads[i], NULL, worker, (void *)i) == 0, "no thread");
    wait_until(&workers_ready, (int)threads);
    long sent = 0;
    while (signals > 0 && __atomic_load_n(&workers_at_work, __ATOMIC_SEQ_CST) == threads) {
        pthread_kill(worker_threads[sent % threads], sent & 1 ? SIGUSR1 : SIGUSR2);
        sent++;
        struct timespec pause = {0, 1000000000 / signals};
        nanosleep(&pause, NULL);
    }
    for (long i = 0; i < threads; i++) pthread_join(worker_threads[i], NULL);
    printf("%ld threads, %ld calls each, %ld signals sent, %ld arrived, %ld wrong, %.1f s\n", threads, each,
           sent, arrived, wrong, now() - started);
    return wrong != 0 || (signals > 0 && arrived == 0);
}

// cost: nanoseconds for one call that does next to nothing
static int cost(void) {
    find_functions();
    double best = 1e9;
    for (int round = 0; round < 10; round++) {
        double started = now();
        for (int i = 0; i < 1000000; i++) desktop.ffsll(i);
        double each = (now() - started) * 1e3;
        if (each < best) best = each;
    }
    printf("%.1f ns\n", best);
    return 0;
}

static void *one_call(void *unused) {
    (void)unused;
    return desktop.errno_location();
}

// threads COUNT: one after the other, they all get the same partner
static int threads(long count) {
    find_functions();
    void *first = NULL;
    for (long i = 0; i < count; i++) {
        long thread;
        void *partner;
        check(pthread_create(&thread, NULL, one_call, NULL) == 0, "no thread");
        pthread_join(thread, &partner);
        if (first == NULL) first = partner;
        check(partner == first, "thread %ld has another partner", i);
    }
    printf("same partner\n");
    return 0;
}

// control: the floating-point units are as they were, whatever the other side did to them
static int control(void) {
    int (*set_rounding)(int) = find("libm.so.6", "fesetround");
    int (*rounding)(void) = find("libm.so.6", "fegetround");
    unsigned before = __builtin_ia32_stmxcsr(), after;
    unsigned short x87_before, x87_after;
    __asm__("fnstcw %0" : "=m"(x87_before));
    check(set_rounding(0xc00) == 0, "fesetround");  // FE_TOWARDZERO
    after = __builtin_ia32_stmxcsr();
    __asm__("fnstcw %0" : "=m"(x87_after));
    check((before & ~0x3fu) == (after & ~0x3fu), "MXCSR %x, was %x", after, before);
    check(x87_before == x87_after, "x87 %x, was %x", x87_after, x87_before);
    check(rounding() == 0, "the next call starts with the caller's");
    printf("kept\n");
    return 0;
}

// handlers: asking for a handler gives the real one, before and after the bridge starts
static int handlers(void) {
    struct sigaction got;
    handle(SIGUSR1);
    find_functions();
    check(sigaction(SIGUSR1, NULL, &got) == 0 && got.sa_handler == look, "the old handler");
    handle(SIGUSR2);
    check(sigaction(SIGUSR2, NULL, &got) == 0 && got.sa_handler == look, "the new handler");
    struct sigaction ignored = {.sa_handler = (void (*)(int))1};
    check(sigaction(SIGUSR2, &ignored, &got) == 0 && got.sa_handler == look, "the replaced handler");
    check(sigaction(SIGUSR2, NULL, &got) == 0 && got.sa_handler == ignored.sa_handler, "ignored");
    check(sigaction(99, &ignored, NULL) == -1 && errno == EINVAL, "no such signal");
    check(sigaction(9, &got, NULL) == -1 && errno == EINVAL, "SIGKILL has no handler");
    printf("real\n");
    return 0;
}

// missing: says what is not there
static int missing(void) {
    check(kd_bridge_find("libkd-nothing.so.1", "x") == NULL, "found");
    printf("%s\n", kd_bridge_problem());
    check(kd_bridge_find("libc.so.6", "kd_nothing") == NULL, "found");
    printf("%s\n", kd_bridge_problem());
    return 0;
}

// renderer: the desktop's driver starts without a window, and says what it draws with
static int renderer(void) {
    void *(*display_of)(unsigned, void *, const long *) = find("libEGL.so.1", "eglGetPlatformDisplay");
    unsigned (*initialize)(void *, int *, int *) = find("libEGL.so.1", "eglInitialize");
    unsigned (*bind)(unsigned) = find("libEGL.so.1", "eglBindAPI");
    unsigned (*choose)(void *, const int *, void **, int, int *) = find("libEGL.so.1", "eglChooseConfig");
    void *(*create)(void *, void *, void *, const int *) = find("libEGL.so.1", "eglCreateContext");
    unsigned (*make_current)(void *, void *, void *, void *) = find("libEGL.so.1", "eglMakeCurrent");
    int (*error)(void) = find("libEGL.so.1", "eglGetError");
    const char *(*string)(unsigned) = find("libGLESv2.so.2", "glGetString");
    void *display = display_of(0x31DD, NULL, NULL);  // EGL_PLATFORM_SURFACELESS_MESA
    int major = 0, minor = 0, count = 0;
    check(initialize(display, &major, &minor), "eglInitialize: %x", error());
    check(bind(0x30A0), "eglBindAPI: %x", error());  // EGL_OPENGL_ES_API
    const int wanted[] = {0x3040, 0x40, 0x3033, 0, 0x3038};  // for OpenGL ES 3, with any kind of surface
    void *config;
    check(choose(display, wanted, &config, 1, &count) && count == 1, "eglChooseConfig: %x", error());
    const int version[] = {0x3098, 3, 0x3038};
    void *context = create(display, config, NULL, version);
    check(context != NULL, "eglCreateContext: %x", error());
    check(make_current(display, NULL, NULL, context), "eglMakeCurrent: %x", error());
    printf("EGL %d.%d, %s\n", major, minor, string(0x1F01));
    fflush(NULL);
    // Then every file this process has open as memory, for the check that all of it came from /host.
    char line[4096];
    int fd = open("/proc/self/maps", 0);
    for (long size; (size = syscall(0, fd, line, sizeof line)) > 0;) syscall(1, 1, line, size);
    close(fd);
    return 0;
}

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    pthread_key_create(&mine, NULL);
    const char *what = argc > 1 ? argv[1] : "";
    long numbers[3] = {0};
    for (int i = 2; i < argc && i < 5; i++) numbers[i - 2] = strtol(argv[i], NULL, 10);
    if (strcmp(what, "calls") == 0) return calls(numbers[0], numbers[1], numbers[2]);
    if (strcmp(what, "cost") == 0) return cost();
    if (strcmp(what, "threads") == 0) return threads(numbers[0]);
    if (strcmp(what, "control") == 0) return control();
    if (strcmp(what, "handlers") == 0) return handlers();
    if (strcmp(what, "missing") == 0) return missing();
    if (strcmp(what, "renderer") == 0) return renderer();
    printf("usage: bridge_test calls THREADS CALLS SIGNALS | cost | threads COUNT | control | handlers | "
           "missing | renderer\n");
    return 2;
}
