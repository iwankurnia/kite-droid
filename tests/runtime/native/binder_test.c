// Asks the binder stand-in what Android's libraries ask, with Android's own library and by hand.
//
//     binder_test NAME      one check; prints what went wrong, and nothing where all is well
//     binder_test idle      two threads wait for work, one of them in Android's own thread pool
//
// tests/runtime/test_binder.py starts it with LD_PRELOAD=libkd_binder.so, and once without.
#include "binder_protocol.h"
#include "program.h"

static int wrong;

#define EXPECT(what, actual, expected)                                                                \
    do {                                                                                              \
        long is_ = (long)(actual), should_ = (long)(expected);                                        \
        if (is_ != should_) {                                                                         \
            printf("%s: %ld, not %ld\n", what, is_, should_);                                         \
            wrong = 1;                                                                                \
        }                                                                                             \
    } while (0)

enum { READ_WRITE = 2, MAKE = 0102, CLOSE_ON_EXEC = 02000000, GET_FD_FLAGS = 1, SYS_FSTAT = 5 };

static int opened(void) {
    int fd = open("/dev/binder", READ_WRITE | CLOSE_ON_EXEC);
    if (fd < 0) {
        printf("the driver does not open: %d\n", errno);
        wrong = 1;
    }
    return fd;
}

static int exchange(int fd, const void *commands, uint64_t size, uint32_t *answer, uint64_t room,
                    struct binder_write_read *done) {
    *done = (struct binder_write_read){.write_size = size, .write_buffer = (uint64_t)commands,
                                       .read_size = room, .read_buffer = (uint64_t)answer};
    errno = 0;
    return ioctl(fd, (int)BINDER_WRITE_READ, done);
}

struct __attribute__((packed)) call {
    uint32_t command;
    struct binder_transaction_data data;
};

static void driver(void) {
    static const char *const names[] = {"/dev/binder", "/dev/hwbinder", "/dev/vndbinder"};
    EXPECT("the number an app is told it has", getuid(), 10100);
    EXPECT("and the one in effect", geteuid(), 10100);
    for (int i = 0; i < 3; i++) {
        int32_t version = 0;
        EXPECT("is there", access(names[i], 4), 0);
        int fd = __open_2(names[i], READ_WRITE | CLOSE_ON_EXEC);
        EXPECT(names[i], fd >= 0, 1);
        EXPECT("version call", ioctl(fd, (int)BINDER_VERSION, &version), 0);
        EXPECT("version", version, 8);
        EXPECT("close on exec", fcntl(fd, GET_FD_FLAGS), 1);
        close(fd);
    }
    int fd = openat(AT_FDCWD, "/dev/binder", READ_WRITE);
    EXPECT("openat", fd >= 0, 1);
    EXPECT("kept on exec", fcntl(fd, GET_FD_FLAGS), 0);
    errno = 0;
    EXPECT("an unknown request", ioctl(fd, (int)IOC(IOC_WRITE, 'b', 99, 4), &fd), -1);
    EXPECT("its errno", errno, EINVAL);
}

// Everything that is not the driver has to behave as if the library were not there.
static void others(const char *folder) {
    char path[256];
    size_t length = strlen(folder);
    memcpy(path, folder, length);
    memcpy(path + length, "/file", 6);
    errno = 0;
    EXPECT("a missing file", open(path, 0), -1);
    EXPECT("its errno", errno, ENOENT);
    errno = 0;
    EXPECT("a binder feature", open("/dev/binderfs/features/oneway_spam_detection", 0), -1);
    EXPECT("its errno", errno, ENOENT);
    errno = 0;
    EXPECT("looking for it", access(path, 0), -1);
    EXPECT("its errno", errno, ENOENT);
    int fd = open(path, MAKE, 0640);
    EXPECT("a new file", fd >= 0, 1);
    static uint32_t status[36];  // struct stat; the mode is its seventh number
    EXPECT("fstat", syscall(SYS_FSTAT, fd, status), 0);
    EXPECT("the new file's mode", status[6] & 0777, 0640);
    int32_t version = 0;
    errno = 0;
    EXPECT("a binder request to a file", ioctl(fd, (int)BINDER_VERSION, &version), -1);
    EXPECT("its errno", errno, ENOTTY);
    close(fd);

    // The driver's number, given to another file, is that file's.
    int gone = opened();
    close(gone);
    fd = open(path, 0);
    EXPECT("the number is used again", fd, gone);
    EXPECT("and is not the driver", ioctl(fd, (int)BINDER_VERSION, &version), -1);
    int unsealed = memfd_create("somebody else's", 0);
    EXPECT("nor is another memfd", ioctl(unsealed, (int)BINDER_VERSION, &version), -1);
}

static void calls(void) {
    int fd = opened();
    uint32_t answer[32];
    struct binder_write_read done;
    struct call call = {.command = BC_TRANSACTION, .data = {.target = 7}};

    EXPECT("a call", exchange(fd, &call, sizeof call, answer, sizeof answer, &done), 0);
    EXPECT("is read whole", done.write_consumed, sizeof call);
    EXPECT("has an answer of one word", done.read_consumed, 4);
    EXPECT("which is 'dead'", answer[0], BR_DEAD_REPLY);

    call.data.flags = TF_ONE_WAY;
    EXPECT("a one-way call", exchange(fd, &call, sizeof call, answer, sizeof answer, &done), 0);
    EXPECT("is 'sent'", answer[0], BR_TRANSACTION_COMPLETE);

    call.data = (struct binder_transaction_data){.target = SERVICE_MANAGER, .code = 1};
    EXPECT("the service list", exchange(fd, &call, sizeof call, answer, sizeof answer, &done), 0);
    EXPECT("answers", answer[0], BR_REPLY);
    EXPECT("with a transaction", done.read_consumed, sizeof call);
    struct binder_transaction_data reply;
    memcpy(&reply, answer + 1, sizeof reply);
    EXPECT("that is empty", reply.data_size + reply.offsets_size, 0);
    EXPECT("and has an address", reply.buffer != 0, 1);

    // What the real driver would refuse, or what would go past the end of a buffer.
    static const char *const names[] = {"a cut command", "half a command word", "no command"};
    uint32_t unknown = IOC(IOC_WRITE, 'x', 1, 4);
    const void *what[] = {&call, &call, &unknown};
    uint64_t sizes[] = {sizeof call - 1, 2, sizeof unknown};
    for (int i = 0; i < 3; i++) {
        EXPECT(names[i], exchange(fd, what[i], sizes[i], answer, sizeof answer, &done), -1);
        EXPECT("its errno", errno, EINVAL);
        EXPECT("nothing was read of it", done.write_consumed, 0);
    }
    answer[1] = 0x5afe;
    EXPECT("too little room", exchange(fd, &call, sizeof call, answer, 4, &done), -1);
    EXPECT("is not written past", answer[1], 0x5afe);
    EXPECT("nothing at all", exchange(fd, NULL, 0, NULL, 0, &done), 0);
}

typedef void *(*service_by_name)(const char *);

static void *ndk(const char *name) {
    void *library = dlopen("libbinder_ndk.so", RTLD_NOW);
    void *found = library ? dlsym(library, name) : NULL;
    if (found == NULL) {
        printf("%s\n", dlerror());
        wrong = 1;
    }
    return found;
}

// Android's own library asks for a service that nobody has.
static void service(void) {
    service_by_name check = (service_by_name)ndk("AServiceManager_checkService");
    if (check == NULL) {
        return;
    }
    // The first call sets the library up; the second shows what each later one costs.
    for (int i = 0; i < 2; i++) {
        struct timespec before, after;
        clock_gettime(CLOCK_MONOTONIC, &before);
        void *found = check("no.such.service");
        clock_gettime(CLOCK_MONOTONIC, &after);
        EXPECT("the service", found, NULL);
        long took = (after.tv_sec - before.tv_sec) * 1000000 + (after.tv_nsec - before.tv_nsec) / 1000;
        printf("took %ld us\n", took);
    }
}

static void *wait_for_work(void *unused) {
    (void)unused;
    static const uint32_t enter = BC_ENTER_LOOPER;
    static uint32_t answer[32];
    struct binder_write_read done;
    exchange(opened(), &enter, sizeof enter, answer, sizeof answer, &done);
    printf("a waiting thread came back\n");
    return NULL;
}

static void idle(void) {
    void (*start_pool)(void) = (void (*)(void))ndk("ABinderProcess_startThreadPool");
    long thread;
    if (start_pool == NULL || pthread_create(&thread, NULL, wait_for_work, NULL) != 0) {
        return;
    }
    start_pool();
    printf("waiting\n");
    fflush(NULL);
    for (;;) {
        pause();
    }
}

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    const char *name = argc > 1 ? argv[1] : "";
    if (strcmp(name, "driver") == 0) {
        driver();
    } else if (strcmp(name, "others") == 0 && argc > 2) {
        others(argv[2]);
    } else if (strcmp(name, "calls") == 0) {
        calls();
    } else if (strcmp(name, "service") == 0) {
        service();
    } else if (strcmp(name, "idle") == 0) {
        idle();
    } else {
        printf("usage: binder_test driver|others FOLDER|calls|service|idle\n");
        return 2;
    }
    return wrong;
}
