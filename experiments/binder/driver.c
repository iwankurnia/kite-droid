// The stand-in driver of runtime/native/binder.c with somebody at the other end (M11.1, an experiment).
//
// Android's libbinder stays as it is: it writes its commands to "the driver", and this turns them into
// messages to the broker (wire.h). Without KD_BROKER_FD it is the product's driver, unchanged.
//
// Here are the two things the real driver keeps for an app about itself: which of its own objects others
// hold (so that it does not free them), and how often it uses a handle (so that it can let go of it).
// Nothing here protects anybody: an app can put any code in this place. All checks are the broker's.
#define ioctl product_ioctl
#include "../../runtime/native/binder.c"
#undef ioctl

#include "wire.h"

enum { SEQPACKET = 5, CLOEXEC = 02000000, NOSIGNAL = 0x4000, INTERRUPTED = 4 };
enum { FILES_COME_CLOEXEC = 0x40000000 };
enum { STATUS_CODE = 8 };

#define BC_FREE_BUFFER IOC(IOC_WRITE, 'c', 3, 8)
#define BC_INCREFS IOC(IOC_WRITE, 'c', 4, 4)
#define BC_ACQUIRE IOC(IOC_WRITE, 'c', 5, 4)
#define BC_RELEASE IOC(IOC_WRITE, 'c', 6, 4)
#define BC_DECREFS IOC(IOC_WRITE, 'c', 7, 4)
#define BC_REGISTER_LOOPER IOC(IOC_NONE, 'c', 11, 0)
#define BC_EXIT_LOOPER IOC(IOC_NONE, 'c', 13, 0)
#define BC_REQUEST_DEATH IOC(IOC_WRITE, 'c', 14, 12)
#define BC_CLEAR_DEATH IOC(IOC_WRITE, 'c', 15, 12)
#define BC_DEAD_DONE IOC(IOC_WRITE, 'c', 16, 8)
#define BR_TRANSACTION IOC(IOC_READ, 'r', 2, 64)
#define BR_INCREFS IOC(IOC_READ, 'r', 7, 16)
#define BR_ACQUIRE IOC(IOC_READ, 'r', 8, 16)
#define BR_RELEASE IOC(IOC_READ, 'r', 9, 16)
#define BR_DECREFS IOC(IOC_READ, 'r', 10, 16)
#define BR_SPAWN_LOOPER IOC(IOC_NONE, 'r', 13, 0)
#define BR_DEAD_BINDER IOC(IOC_READ, 'r', 15, 8)
#define BR_CLEAR_DEATH_DONE IOC(IOC_READ, 'r', 16, 8)
#define BR_FAILED_REPLY IOC(IOC_NONE, 'r', 17, 0)

struct part { void *at; size_t length; };
struct packet {
    void *name; uint32_t name_length; struct part *parts; size_t count;
    void *beside; size_t beside_length; int flags;
};
struct beside { size_t length; int level, type; int files[MOST_FILES + 2]; };
long sendmsg(int fd, const struct packet *packet, int flags);
long recvmsg(int fd, struct packet *packet, int flags);
int socketpair(int family, int type, int protocol, int ends[2]);
int getpid(void);
long pread(int fd, void *into, size_t count, long at);

// What one thread has to hear from "the driver", commands as libbinder reads them.
struct thread {
    int fd, looper, waiting, deep, told_idle;
    uint32_t owed;
    _Alignas(8) char commands[4096];
};

// A parcel that came, before its bytes.
struct parcel {
    uint64_t done_with;  // the object of a one-way call
    uint32_t size, objects;
    _Alignas(16) char data[];
};

struct own { uint64_t object, cookie; uint32_t serial; int held; };
struct used { uint32_t seen, in_parcels, strong, weak; uint64_t watch; int dead, clearing; };

static const uint64_t no_services;  // the answer of handle 0; never freed
static pthread_mutex_t lock;
static pthread_key_t threads;
static int broker = -2, most_loopers = 15, loopers, asked_for;
static struct own *own;
static uint32_t own_count;
static struct used *used;
static uint32_t used_count;

static void thread_ends(void *given) {
    struct thread *thread = given;
    close(thread->fd);
    free(thread);
}

static int broker_fd(void) {
    if (broker == -2) {
        const char *text = getenv("KD_BROKER_FD");
        pthread_key_create(&threads, thread_ends);
        broker = text ? atoi(text) : -1;
    }
    return broker;
}

static int send_packet(int fd, struct message *head, const void *data, uint32_t size, const uint64_t *places,
                       const uint32_t *serials, const int *files, int count) {
    static const uint64_t nothing;
    struct part parts[] = {
        {head, sizeof *head}, {(void *)data, size}, {(void *)&nothing, filled_up(size) - size},
        {(void *)places, head->objects * 8ul}, {(void *)serials, head->objects * 4ul},
    };
    struct beside beside = {.length = 16 + 4ul * (unsigned)count, .level = 1, .type = 1};
    memcpy(beside.files, files, sizeof(int) * (size_t)count);
    struct packet packet = {.parts = parts, .count = 5};
    if (count) {
        packet.beside = &beside;
        packet.beside_length = (beside.length + 7) & ~7ul;
    }
    for (;;) {
        long sent = sendmsg(fd, &packet, NOSIGNAL);
        if (sent >= 0 || errno != INTERRUPTED) {
            return sent >= 0;
        }
    }
}

static void tell(struct thread *thread, struct message head) {
    send_packet(thread->fd, &head, NULL, 0, NULL, NULL, NULL, 0);
}

static struct thread *this_thread(void) {
    struct thread *thread = pthread_getspecific(threads);
    if (!thread) {
        int ends[2];
        thread = calloc(1, sizeof *thread);
        if (!thread || socketpair(1, SEQPACKET | CLOEXEC, 0, ends)) {
            return NULL;
        }
        thread->fd = ends[0];
        struct message head = {.kind = NEW_THREAD};
        send_packet(broker, &head, NULL, 0, NULL, NULL, &ends[1], 1);
        close(ends[1]);
        pthread_setspecific(threads, thread);
    }
    return thread;
}

static void owe(struct thread *thread, uint32_t command, const void *more) {
    if (thread->owed + 4 + IOC_SIZE(command) <= sizeof thread->commands) {
        memcpy(thread->commands + thread->owed, &command, 4);
        memcpy(thread->commands + thread->owed + 4, more, IOC_SIZE(command));
        thread->owed += 4 + IOC_SIZE(command);
    }
}

static struct used *use_of(uint32_t handle) {  // with the lock
    if (handle >= used_count) {
        uint32_t more = handle * 2 + 16;
        used = realloc(used, more * sizeof *used);
        memset(used + used_count, 0, (more - used_count) * sizeof *used);
        used_count = more;
    }
    return &used[handle];
}

static void perhaps_let_go(struct thread *thread, uint32_t handle) {  // with the lock
    struct used *use = use_of(handle);
    if (handle && !use->in_parcels && !use->strong && !use->weak) {
        use->watch = 0;
        use->dead = 0;
        tell(thread, (struct message){.kind = LET_GO, .handle = handle, .serial = use->seen});
        thread->told_idle = 0;
    }
}

// Others are about to get one of our objects: libbinder must keep it from now on.
static uint32_t lend(struct thread *thread, const struct object *object) {  // with the lock
    struct own *free_one = NULL;
    for (uint32_t i = 0; i < own_count; i++) {
        if (own[i].held && own[i].object == object->value) {
            return ++own[i].serial;
        }
        if (!own[i].held) {
            free_one = &own[i];
        }
    }
    if (!free_one) {
        uint32_t more = own_count * 2 + 16;
        own = realloc(own, more * sizeof *own);
        memset(own + own_count, 0, (more - own_count) * sizeof *own);
        free_one = own + own_count;
        own_count = more;
    }
    // The serial goes on: an old FORGOTTEN must not fit a new object at the same address.
    *free_one = (struct own){object->value, object->cookie, free_one->serial + 1, 1};
    uint64_t both[] = {object->value, object->cookie};
    owe(thread, BR_INCREFS, both);
    owe(thread, BR_ACQUIRE, both);
    return free_one->serial;
}

static int send_parcel(struct thread *thread, struct message head,
                       const struct binder_transaction_data *call) {
    const char *data = (const char *)call->buffer;
    const uint64_t *places = (const uint64_t *)call->offsets;
    uint32_t serials[MOST_OBJECTS];
    int files[MOST_FILES + 2], count = 0, first = 0;
    head.size = (uint32_t)call->data_size;
    head.objects = (uint32_t)(call->offsets_size / 8);
    head.call_flags = call->flags;
    if (call->data_size > LONGEST || head.objects > MOST_OBJECTS) {
        return 0;
    }
    uint32_t length = filled_up(head.size) + head.objects * 12;
    if (length > INLINE) {
        int file = memfd_create("parcel", 1);
        write(file, data, head.size);
        static const uint64_t nothing;
        write(file, &nothing, filled_up(head.size) - head.size);
        files[count++] = file;
        first = 1;
    }
    pthread_mutex_lock(&lock);
    for (uint32_t i = 0; i < head.objects; i++) {
        struct object object;
        memcpy(&object, data + places[i], sizeof object);
        serials[i] = object.type == OWN || object.type == OWN_WEAK ? lend(thread, &object) : 0;
        if (object.type == DESCRIPTOR && count < MOST_FILES + 1) {
            files[count++] = (int)object.value;
        }
    }
    pthread_mutex_unlock(&lock);
    int sent;
    if (first) {
        write(files[0], places, head.objects * 8ul);
        write(files[0], serials, head.objects * 4ul);
        head.flags |= LONG;
        uint32_t objects = head.objects;
        uint32_t size = head.size;
        struct message alone = head;
        struct part part = {&alone, sizeof alone};
        struct beside beside = {.length = 16 + 4ul * (unsigned)count, .level = 1, .type = 1};
        memcpy(beside.files, files, sizeof(int) * (size_t)count);
        struct packet packet = {.parts = &part, .count = 1, .beside = &beside,
                                .beside_length = (beside.length + 7) & ~7ul};
        alone.objects = objects;
        alone.size = size;
        sent = sendmsg(thread->fd, &packet, NOSIGNAL) >= 0;
        close(files[0]);
    } else {
        sent = send_packet(thread->fd, &head, data, head.size, places, serials, files, count);
    }
    return sent;
}

static void free_parcel(struct thread *thread, uint64_t data) {
    if (data == (uint64_t)&no_services) {
        return;
    }
    static const uint64_t nothing;
    if (!data || data == (uint64_t)&nothing) {
        return;
    }
    struct parcel *parcel = (struct parcel *)(data - __builtin_offsetof(struct parcel, data));
    const uint64_t *places = (const uint64_t *)(parcel->data + filled_up(parcel->size));
    for (uint32_t i = 0; i < parcel->objects; i++) {
        struct object object;
        memcpy(&object, parcel->data + places[i], sizeof object);
        if (object.type == OWN || object.type == OWN_WEAK) {
            tell(thread, (struct message){.kind = DONE, .object = object.value});
            thread->told_idle = 0;
        } else if (object.type == HANDLE || object.type == HANDLE_WEAK) {
            pthread_mutex_lock(&lock);
            use_of((uint32_t)object.value)->in_parcels--;
            perhaps_let_go(thread, (uint32_t)object.value);
            pthread_mutex_unlock(&lock);
        }
    }
    if (parcel->done_with) {
        int idle = thread->looper && !thread->waiting && !thread->deep;
        tell(thread, (struct message){.kind = DONE, .code = 1, .flags = idle ? IDLE : 0,
                                      .object = parcel->done_with});
        thread->told_idle = idle;
    }
    free(parcel);
}

static void count_use(struct thread *thread, uint32_t command, uint32_t handle) {
    if (!handle) {
        return;
    }
    pthread_mutex_lock(&lock);
    struct used *use = use_of(handle);
    switch (command) {
        case BC_INCREFS: use->weak++; break;
        case BC_ACQUIRE: use->strong++; break;
        case BC_RELEASE: use->strong -= use->strong > 0; break;
        default: use->weak -= use->weak > 0; break;
    }
    if (command == BC_RELEASE || command == BC_DECREFS) {
        perhaps_let_go(thread, handle);
    }
    pthread_mutex_unlock(&lock);
}

static void watch(struct thread *thread, uint32_t command, const char *more) {
    uint32_t handle;
    uint64_t cookie;
    memcpy(&handle, more, 4);
    memcpy(&cookie, more + 4, 8);
    pthread_mutex_lock(&lock);
    struct used *use = use_of(handle);
    if (command == BC_REQUEST_DEATH) {
        use->watch = cookie;
        use->dead = use->clearing = 0;
        tell(thread, (struct message){.kind = WATCH, .handle = handle, .cookie = cookie});
        thread->told_idle = 0;
    } else if (use->dead) {
        use->clearing = 1;  // libbinder is still dealing with the news: it may forget after that
    } else {
        use->watch = 0;
        owe(thread, BR_CLEAR_DEATH_DONE, &cookie);
    }
    pthread_mutex_unlock(&lock);
}

static void news_is_dealt_with(struct thread *thread, uint64_t cookie) {
    pthread_mutex_lock(&lock);
    for (uint32_t i = 0; i < used_count; i++) {
        if (used[i].watch == cookie && used[i].dead) {
            if (used[i].clearing) {
                owe(thread, BR_CLEAR_DEATH_DONE, &cookie);
            }
            used[i].watch = 0;
            used[i].dead = used[i].clearing = 0;
        }
    }
    pthread_mutex_unlock(&lock);
}

static void call(struct thread *thread, const struct binder_transaction_data *data) {
    int one_way = data->flags & TF_ONE_WAY;
    uint32_t handle = (uint32_t)data->target;
    if (handle == SERVICE_MANAGER && data->code != OFFER && data->code != FIND) {
        // As in the product: the list of services is there, and empty.
        struct binder_transaction_data empty = {.buffer = (uint64_t)&no_services,
                                                .offsets = (uint64_t)&no_services};
        owe(thread, one_way ? BR_TRANSACTION_COMPLETE : BR_REPLY, &empty);
        return;
    }
    thread->told_idle = 0;
    if (!send_parcel(thread, (struct message){.kind = CALL, .handle = handle, .code = data->code}, data)) {
        owe(thread, BR_FAILED_REPLY, NULL);
        return;
    }
    owe(thread, BR_TRANSACTION_COMPLETE, NULL);
    thread->waiting += !one_way;
}

static void take_commands(struct thread *thread, struct binder_write_read *exchange) {
    while (exchange->write_consumed + 4 <= exchange->write_size) {
        const char *at = (const char *)exchange->write_buffer + exchange->write_consumed;
        uint32_t command, handle;
        uint64_t word;
        struct binder_transaction_data data;
        memcpy(&command, at, 4);
        at += 4;
        switch (command) {
            case BC_TRANSACTION:
                memcpy(&data, at, sizeof data);
                call(thread, &data);
                break;
            case BC_REPLY: {
                memcpy(&data, at, sizeof data);
                thread->deep--;
                int idle = thread->looper && !thread->deep && !thread->waiting;
                if (!send_parcel(thread, (struct message){.kind = ANSWER, .flags = idle ? IDLE : 0}, &data)) {
                    int32_t why = -74;  // BAD_MESSAGE: the caller must not wait for ever
                    data = (struct binder_transaction_data){.flags = STATUS_CODE, .data_size = 4,
                                                            .buffer = (uint64_t)&why};
                    send_parcel(thread, (struct message){.kind = ANSWER, .flags = idle ? IDLE : 0}, &data);
                }
                thread->told_idle = idle;
                owe(thread, BR_TRANSACTION_COMPLETE, NULL);
                break;
            }
            case BC_FREE_BUFFER:
                memcpy(&word, at, 8);
                free_parcel(thread, word);
                break;
            case BC_INCREFS: case BC_ACQUIRE: case BC_RELEASE: case BC_DECREFS:
                memcpy(&handle, at, 4);
                count_use(thread, command, handle);
                break;
            case BC_REQUEST_DEATH: case BC_CLEAR_DEATH:
                watch(thread, command, at);
                break;
            case BC_DEAD_DONE:
                memcpy(&word, at, 8);
                news_is_dealt_with(thread, word);
                break;
            case BC_REGISTER_LOOPER:
                asked_for = 0;
                thread->looper = 1;
                break;
            case BC_ENTER_LOOPER:
                thread->looper = 1;
                break;
            case BC_EXIT_LOOPER:
                thread->looper = 0;
                break;
            default:
                break;
        }
        exchange->write_consumed += 4 + IOC_SIZE(command);
    }
}

static struct parcel *unpack(const struct message *head, const char *rest, const int *files, int count) {
    uint32_t length = filled_up(head->size) + head->objects * 8;
    struct parcel *parcel = malloc(sizeof *parcel + length);
    parcel->done_with = 0;
    parcel->size = head->size;
    parcel->objects = head->objects;
    int file = 0;
    if (head->flags & LONG) {
        pread(files[0], parcel->data, length, 0);
        close(files[file++]);
    } else {
        memcpy(parcel->data, rest, length);
    }
    const uint64_t *places = (const uint64_t *)(parcel->data + filled_up(head->size));
    for (uint32_t i = 0; i < head->objects; i++) {
        struct object *object = (struct object *)(parcel->data + places[i]);
        if (object->type == DESCRIPTOR) {
            object->value = file < count ? (uint32_t)files[file++] : (uint32_t)-1;
        } else if (object->type == HANDLE || object->type == HANDLE_WEAK) {
            pthread_mutex_lock(&lock);
            use_of((uint32_t)object->value)->seen++;
            use_of((uint32_t)object->value)->in_parcels++;
            pthread_mutex_unlock(&lock);
        }
    }
    return parcel;
}

static void wait_for_broker(struct thread *thread) {
    _Alignas(8) char rest[INLINE + 8];
    struct message head;
    struct part parts[] = {{&head, sizeof head}, {rest, sizeof rest}};
    struct beside beside;
    struct packet packet = {.parts = parts, .count = 2, .beside = &beside, .beside_length = sizeof beside};
    long got;
    do {
        got = recvmsg(thread->fd, &packet, FILES_COME_CLOEXEC);
    } while (got < 0 && errno == INTERRUPTED);
    if (got < (long)sizeof head) {
        // The broker is gone. Who waits for an answer hears it; who waits for work waits for ever.
        if (!thread->waiting) {
            for (;;) {
                pause();
            }
        }
        thread->waiting--;
        owe(thread, BR_DEAD_REPLY, NULL);
        return;
    }
    int count = packet.beside_length > 16 ? (int)((beside.length - 16) / 4) : 0;
    struct binder_transaction_data data = {0};
    if (head.kind == WORK || head.kind == RESULT) {
        struct parcel *parcel = unpack(&head, rest, beside.files, count);
        data = (struct binder_transaction_data){
            .target = head.object, .cookie = head.cookie, .code = head.code, .flags = head.call_flags,
            .sender_pid = head.pid, .sender_euid = head.uid, .data_size = head.size,
            .offsets_size = head.objects * 8ul, .buffer = (uint64_t)parcel->data,
            .offsets = (uint64_t)(parcel->data + filled_up(head.size)),
        };
        parcel->done_with = head.kind == WORK && head.call_flags & TF_ONE_WAY ? head.object : 0;
    }
    switch (head.kind) {
        case WORK:
            thread->told_idle = 0;
            thread->deep += !(head.call_flags & TF_ONE_WAY);
            pthread_mutex_lock(&lock);
            if (head.flags & LAST && !asked_for && loopers < most_loopers) {
                asked_for = 1;
                loopers++;
                owe(thread, BR_SPAWN_LOOPER, NULL);
            }
            pthread_mutex_unlock(&lock);
            owe(thread, BR_TRANSACTION, &data);
            break;
        case RESULT:
            thread->waiting--;
            owe(thread, BR_REPLY, &data);
            break;
        case FAILED:
            thread->waiting--;
            owe(thread, head.code == DEAD ? BR_DEAD_REPLY : BR_FAILED_REPLY, NULL);
            break;
        case FORGOTTEN:
            thread->told_idle = 0;
            pthread_mutex_lock(&lock);
            for (uint32_t i = 0; i < own_count; i++) {
                if (own[i].held && own[i].object == head.object && own[i].serial == head.serial) {
                    uint64_t both[] = {own[i].object, own[i].cookie};
                    own[i].held = 0;
                    owe(thread, BR_RELEASE, both);
                    owe(thread, BR_DECREFS, both);
                }
            }
            pthread_mutex_unlock(&lock);
            break;
        case DIED:
            thread->told_idle = 0;
            pthread_mutex_lock(&lock);
            for (uint32_t i = 0; i < used_count; i++) {
                if (used[i].watch == head.cookie && !used[i].dead) {
                    used[i].dead = 1;
                    owe(thread, BR_DEAD_BINDER, &head.cookie);
                }
            }
            pthread_mutex_unlock(&lock);
            break;
        default:
            break;
    }
}

static int exchange_with_broker(struct binder_write_read *exchange) {
    struct thread *thread = this_thread();
    if (!thread) {
        return failed(EINVAL);
    }
    take_commands(thread, exchange);
    uint64_t room = exchange->read_size - exchange->read_consumed;
    if (exchange->read_size == 0) {
        return 0;
    }
    while (!thread->owed) {
        if (!thread->waiting && thread->looper && !thread->told_idle) {
            tell(thread, (struct message){.kind = READY});
            thread->told_idle = 1;
        }
        wait_for_broker(thread);
    }
    uint32_t given = 0;
    while (given < thread->owed) {
        uint32_t command;
        memcpy(&command, thread->commands + given, 4);
        if (given + 4 + IOC_SIZE(command) > room) {
            break;
        }
        given += 4 + IOC_SIZE(command);
    }
    memcpy((char *)exchange->read_buffer + exchange->read_consumed, thread->commands, given);
    exchange->read_consumed += given;
    memmove(thread->commands, thread->commands + given, thread->owed - given);
    thread->owed -= given;
    return 0;
}

KD_EXPORT int ioctl(int fd, int request, ...) {
    va_list more;
    va_start(more, request);
    void *argument = va_arg(more, void *);
    va_end(more);
    if (IOC_LETTER((uint32_t)request) == BINDER_LETTER && broker_fd() >= 0 && is_open_driver(fd)) {
        if ((uint32_t)request == BINDER_WRITE_READ) {
            return exchange_with_broker(argument);
        }
        if ((uint32_t)request == BINDER_SET_MAX_THREADS) {
            most_loopers = (int)*(uint32_t *)argument;
        }
    }
    return product_ioctl(fd, request, argument);
}
