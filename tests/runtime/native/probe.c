// What a hostile app could try, one system call after the other, for tests/runtime/test_box_escape.py.
//
//     probe call NUMBER ARGUMENT... , NUMBER ARGUMENT...
//
// prints for each call what it gave, or minus the error's number. An argument is a number, s:TEXT, x:BYTES in
// hexadecimal, or $ for what the call before gave. Further:
//
//     probe low NUMBER     a call without arguments through the 32-bit way into the kernel
//     probe fork           how many processes can be had
//
// for the door (docs/PROTOCOL.md, "Files"):
//
//     probe door LINE      sends LINE to the desktop side, and with the file that comes back tries to write
//                          to it and to change its mode: prints what each gave
//
// and for tests/runtime/test_network.py:
//
//     probe fetch NAME PORT [4|6]    for each address of the name, what a connection to it gave

#include "program.h"

enum { ARGUMENTS = 6, BYTES = 256, CLONE = 56, FORK = 57 };

unsigned long strtoul(const char *text, char **end, int base);

static long value(char *word, long before) {
    static unsigned char bytes[ARGUMENTS][BYTES];
    static int used;
    if (word[0] == '$')
        return before;
    if (word[0] == 's' && word[1] == ':')
        return (long)(word + 2);
    if (word[0] != 'x' || word[1] != ':')
        return (long)strtoul(word, NULL, 0);
    unsigned char *into = bytes[used++ % ARGUMENTS];
    for (int i = 0; i < BYTES && word[2 + 2 * i] && word[3 + 2 * i]; i++) {
        char two[3] = {word[2 + 2 * i], word[3 + 2 * i], 0};
        into[i] = (unsigned char)strtoul(two, NULL, 16);
    }
    return (long)into;
}

static void calls(int count, char **words) {
    long given = 0;
    for (int at = 0; at < count; at++) {
        long number = value(words[at++], given), all[ARGUMENTS] = {0};
        for (int i = 0; at < count && words[at][0] != ','; at++)
            if (i < ARGUMENTS)
                all[i++] = value(words[at], given);
        given = syscall(number, all[0], all[1], all[2], all[3], all[4], all[5]);
        if (number == CLONE && given == 0)
            _exit(0);
        if (given == -1)
            given = -errno;
        printf("%ld\n", given);
    }
}

static int low(int number) {
    int given;
    __asm__ volatile("int $0x80" : "=a"(given) : "a"(number), "b"(0), "c"(0), "d"(0)
                     : "r8", "r9", "r10", "r11", "memory");
    return given;
}

static int forks(void) {
    int had = 0;
    for (; had < 5000; had++) {
        long child = syscall(FORK);
        if (child < 0)
            break;
        if (!child)
            pause();
    }
    return had;
}

// netdb.h, as Android's C library has it.
struct addrinfo {
    int flags, family, socktype, protocol;
    unsigned length;
    char *canonical;
    void *address;
    struct addrinfo *next;
};

int getaddrinfo(const char *name, const char *service, const struct addrinfo *hints, struct addrinfo **found);
int socket(int family, int type, int protocol);
int connect(int fd, const void *address, unsigned length);
int setsockopt(int fd, int level, int name, const void *value, unsigned length);
const char *inet_ntop(int family, const void *address, char *into, unsigned length);

static void fetch(const char *name, const char *port, int family) {
    struct addrinfo hints = {0}, *found = NULL;
    hints.family = family;
    hints.socktype = 1;
    int failed = getaddrinfo(name, port, &hints, &found);
    if (failed) {
        printf("unknown %d\n", failed);
        return;
    }
    for (struct addrinfo *one = found; one; one = one->next) {
        char text[64] = {0}, got[32] = {0};
        const unsigned char *address = one->address;
        inet_ntop(one->family, address + (one->family == 2 ? 4 : 8), text, sizeof text);
        int fd = socket(one->family, 1, 0);
        // SOL_SOCKET, SO_SNDTIMEO: nothing here may hang.
        long limit[2] = {5, 0};
        setsockopt(fd, 1, 21, limit, sizeof limit);
        setsockopt(fd, 1, 20, limit, sizeof limit);
        if (connect(fd, one->address, one->length))
            printf("%s no %d\n", text, errno);
        else if (read(fd, got, sizeof got - 1) > 0)
            printf("%s got %s\n", text, got);
        else
            printf("%s silent\n", text);
        close(fd);
    }
}

// sys/socket.h, as the kernel has it.
struct part {
    void *base;
    unsigned long length;
};
struct message {
    void *name;
    unsigned name_length;
    struct part *parts;
    unsigned long count;
    void *control;
    unsigned long control_length;
    int flags;
};
struct rights {
    unsigned long length;
    int level, type, fd;
};

static long given(long result) { return result < 0 ? -errno : result; }

static int door(const char *line) {
    struct {
        unsigned short family;
        char path[32];
    } to = {1, "/kite/desktop"};
    int link = socket(1, 1, 0);
    if (connect(link, &to, sizeof to))
        return printf("no door %d\n", errno), 1;
    int length = 0;
    while (line[length])
        length++;
    if (write(link, line, length) != length || write(link, "\n", 1) != 1)
        return 1;
    char answer[512] = {0};
    struct part part = {answer, sizeof answer - 1};
    struct rights rights = {0};
    struct message message = {.parts = &part, .count = 1};
    message.control = &rights;
    message.control_length = sizeof rights;
    long had = syscall(47, link, &message, 0); // recvmsg
    if (had <= 0 || message.control_length < 20)
        return printf("no file: %s\n", answer), 1;
    char again[32];
    snprintf(again, sizeof again, "/proc/self/fd/%d", rights.fd);
    printf("write %ld\n", given(syscall(2, again, 1)));        // open, O_WRONLY
    printf("mode %ld\n", given(syscall(91, rights.fd, 0666))); // fchmod
    printf("set-id %ld\n", given(syscall(91, rights.fd, 04755)));
    return 0;
}

static int run(int argc, char **argv, char **environment) {
    (void)environment;
    if (argc < 2)
        return 2;
    const char *what = argv[1];
    if (what[0] == 'f' && what[1] == 'e' && argc > 3) {
        fetch(argv[2], argv[3], argc > 4 ? (argv[4][0] == '4' ? 2 : 10) : 0);
        return 0;
    }
    if (what[0] == 'd' && argc > 2) {
        int failed = door(argv[2]);
        fflush(NULL);
        return failed;
    }
    if (what[0] == 'c')
        calls(argc - 2, argv + 2);
    else if (what[0] == 'l' && argc > 2)
        printf("%d\n", low((int)value(argv[2], 0)));
    else if (what[0] == 'f')
        // Its children end with it: it is the box's last program.
        printf("%d\n", forks());
    else
        return 2;
    fflush(NULL);
    return 0;
}
