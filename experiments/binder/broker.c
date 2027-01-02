// The broker of M11.1: passes binder calls between apps. An experiment, not the product.
//
//   broker FD:UID:PID... [-- CALLER>OWNER:PART...]      (KD_OPEN=files,rules,... leaves
// those checks out, so that a test can show what each of them keeps away)
//
// Each FD is the first socket of one app, made before the app was started: who is at the other end is known
// by that and by nothing the app says. After "--" stands who may ask for whose part. An object is a pair of
// (app, address in it); a handle is a number in one app's own table and means nothing in another's.
// One thread, which sleeps in epoll_wait unless an app says something.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include "wire.h"

enum { MOST_APPS = 16, MOST_THREADS = 65, MOST_HANDLES = 16384, MOST_WAITING = 2 << 20 };
enum { MOST_COPIED = 8 << 20 };
enum { THREADS = 64, OFFERS = 16 };  // an app's; the place beyond it is for the tests alone
enum { BUCKETS = 4096 };
// Android itself ends an app that has 25,000 objects of others: garbage collection lets them pile up.
enum { MOST_THINGS = 16384, MOST_FILES_WAITING = 256 };  // for each app

struct thing;  // an object of an app
struct app;
struct thread;

struct call {
    struct thread *from;  // who waits for the answer; NULL: nobody
    struct call *below;   // what the same thread was given before
    struct thing *to;
};

struct thing {
    struct app *owner;  // NULL: dead
    struct app *of;     // whose it was, dead or not
    uint64_t object, cookie;
    uint32_t serial, held;
    uint32_t lent;  // of those, how many its own app says DONE to: no more than that is believed
    int busy;  // a one-way call is being dealt with: the next one waits, as with the real driver
    uint32_t handle_in[MOST_APPS];
    struct thing *next;  // in the same bucket
};

struct waiting {
    struct waiting *next;
    struct message head;
    struct call *call;
    struct thing *to;
    int files[MOST_FILES + 1], file_count;
    uint32_t length;
    char rest[];
};

struct handle {
    struct thing *thing;
    uint32_t given;  // never starts again, so that a late LET_GO is known as late
    uint64_t watch;
};

struct thread {
    struct app *app;
    int fd, idle;
    struct call *given;
};

struct app {
    int fd, alive;
    uint32_t uid;
    int32_t pid;
    struct thread *threads[MOST_THREADS];
    struct handle *handles;
    uint32_t handle_count, perhaps_free;
    struct waiting *first, **last;
    uint64_t bytes_waiting;
    int files_waiting, thing_count;
};

static struct app apps[MOST_APPS];
static struct thing *things[BUCKETS];  // so that one app's many objects cost the others no time
static int app_count, poller;
static char **rules;
static struct { struct thing *thing; uint32_t part, stability; } offered[MOST_APPS * (OFFERS + 1)];
static int offered_count;

static int left_out(const char *check) {
    const char *all = getenv("KD_OPEN");
    return all && strstr(all, check);
}

static void send_to(struct thread *thread, struct message *head, const void *rest, uint32_t length,
                    const int *files, int count) {
    char room[CMSG_SPACE(sizeof(int) * (MOST_FILES + 1))] = {0};
    struct iovec parts[] = {{head, sizeof *head}, {(void *)rest, length}};
    struct msghdr packet = {.msg_iov = parts, .msg_iovlen = length ? 2 : 1};
    if (count) {
        packet.msg_control = room;
        packet.msg_controllen = CMSG_SPACE(sizeof(int) * count);
        struct cmsghdr *beside = CMSG_FIRSTHDR(&packet);
        beside->cmsg_level = SOL_SOCKET;
        beside->cmsg_type = SCM_RIGHTS;
        beside->cmsg_len = CMSG_LEN(sizeof(int) * count);
        memcpy(CMSG_DATA(beside), files, sizeof(int) * count);
    }
    // A thread is given one piece of work at a time, so this cannot fill up with an honest app. With
    // another, only that app loses the message.
    if (sendmsg(thread->fd, &packet, MSG_DONTWAIT | MSG_NOSIGNAL) < 0) {
        shutdown(thread->fd, SHUT_RDWR);
    }
}

static void fail(struct thread *thread, uint32_t why) {
    if (thread) {
        struct message head = {.kind = FAILED, .code = why};
        send_to(thread, &head, NULL, 0, NULL, 0);
    }
}

static void free_waiting(struct waiting *one) {
    for (int i = 0; i < one->file_count; i++) {
        close(one->files[i]);
    }
    free(one);
}

static void pump(struct app *app);

static void put_last(struct app *app, struct waiting *one) {
    one->next = NULL;
    *app->last = one;
    app->last = &one->next;
    app->bytes_waiting += sizeof *one + one->length;
    app->files_waiting += one->file_count;
    if (app->bytes_waiting > 2 * MOST_WAITING && !left_out("limits")) {
        shutdown(app->fd, SHUT_RDWR);  // it never listens: its end is dealt with like any other
    }
}

static void note(struct app *app, struct message head) {
    struct waiting *one = calloc(1, sizeof *one);
    one->head = head;
    put_last(app, one);
    pump(app);
}

static struct thing **bucket(const struct app *app, uint64_t object) {
    uint64_t mixed = (object ^ (uint64_t)(app - apps) << 56) * 0x9E3779B97F4A7C15;
    return &things[mixed >> 52];
}

static void release(struct thing *thing) {
    if (--thing->held) {
        return;
    }
    struct thing **at = bucket(thing->of, thing->object);
    while (*at != thing) {
        at = &(*at)->next;
    }
    *at = thing->next;
    if (thing->owner) {
        thing->owner->thing_count--;
        note(thing->owner, (struct message){.kind = FORGOTTEN, .object = thing->object,
                                            .serial = thing->serial});
    }
    free(thing);
}

static struct thread *idle_thread(struct app *app, int *others) {
    struct thread *found = NULL;
    *others = 0;
    for (int i = 0; i < MOST_THREADS; i++) {
        struct thread *thread = app->threads[i];
        if (thread && thread->idle) {
            if (found) {
                *others = 1;
                break;
            }
            found = thread;
        }
    }
    return found;
}

static void give(struct thread *thread, struct waiting *one, int others) {
    thread->idle = 0;
    if (one->head.kind == WORK && !others) {
        one->head.flags |= LAST;
    }
    if (one->call) {
        one->call->below = thread->given;
        thread->given = one->call;
    }
    send_to(thread, &one->head, one->rest, one->length, one->files, one->file_count);
    free_waiting(one);
}

// Gives what waits to threads that wait.
static void pump(struct app *app) {
    struct waiting **at = &app->first;
    while (*at) {
        struct waiting *one = *at;
        int others;
        struct thread *thread = idle_thread(app, &others);
        if (!thread) {
            return;
        }
        int one_way = one->head.kind == WORK && !one->call;
        if (one_way && one->to->busy) {
            at = &one->next;
            continue;
        }
        if (one_way) {
            one->to->busy = 1;
        }
        *at = one->next;
        if (!*at) {
            app->last = at;
        }
        app->bytes_waiting -= sizeof *one + one->length;
        app->files_waiting -= one->file_count;
        give(thread, one, others);
    }
}

static struct thing *known(struct app *app, uint32_t handle) {
    struct thing *thing = handle && handle <= app->handle_count ? app->handles[handle - 1].thing : NULL;
    if (!thing && left_out("handles")) {
        for (int i = 0; !thing && i < BUCKETS; i++) {
            thing = things[i] && !--handle ? things[i] : NULL;
        }
    }
    return thing;
}

// The handle under which an app knows a thing; 0: it has too many.
static uint32_t handle_for(struct app *app, struct thing *thing) {
    uint32_t *known_as = &thing->handle_in[app - apps];
    if (*known_as) {
        app->handles[*known_as - 1].given++;
        return *known_as;
    }
    while (app->perhaps_free < app->handle_count && app->handles[app->perhaps_free].thing) {
        app->perhaps_free++;
    }
    uint32_t empty = app->perhaps_free < app->handle_count ? app->perhaps_free + 1 : 0;
    if (!empty) {
        if (app->handle_count >= MOST_HANDLES && !left_out("table")) {
            return 0;
        }
        uint32_t more = app->handle_count ? app->handle_count * 2 : 16;
        app->handles = realloc(app->handles, more * sizeof *app->handles);
        memset(app->handles + app->handle_count, 0, (more - app->handle_count) * sizeof *app->handles);
        empty = app->handle_count + 1;
        app->handle_count = more;
    }
    app->handles[empty - 1].thing = thing;
    app->handles[empty - 1].given++;
    app->handles[empty - 1].watch = 0;
    thing->held++;
    *known_as = empty;
    return empty;
}

static struct thing *thing_of(struct app *app, const struct object *object, uint32_t serial) {
    struct thing **first = bucket(app, object->value), *thing = *first;
    while (thing && !(thing->owner == app && thing->object == object->value)) {
        thing = thing->next;
    }
    if (!thing) {
        if (app->thing_count >= MOST_THINGS && !left_out("things")) {
            return NULL;
        }
        app->thing_count++;
        thing = calloc(1, sizeof *thing);
        *thing = (struct thing){.owner = app, .of = app, .object = object->value, .next = *first};
        *first = thing;
    }
    thing->cookie = object->cookie;
    thing->serial = serial;
    return thing;
}

// A file that goes to another app. What one app can open must not let the other out of its box, and "only
// for reading" must stay that: the other could open it again through /proc (T121). Gives what to pass on.
static int checked_file(int fd) {
    struct stat status;
    int flags = fcntl(fd, F_GETFL);
    if (left_out("files")) {
        return fd;
    }
    if (flags < 0 || flags & O_PATH || fstat(fd, &status) < 0) {
        return -1;
    }
    if (S_ISFIFO(status.st_mode)) {
        return fd;
    }
    if (!S_ISREG(status.st_mode)) {
        return -1;  // folders lead out of the box, sockets to whoever listens, devices to the hardware
    }
    int seals = fcntl(fd, F_GET_SEALS);
    if ((flags & O_ACCMODE) == O_RDWR || (seals >= 0 && seals & (F_SEAL_WRITE | F_SEAL_FUTURE_WRITE))) {
        return fd;
    }
    if ((flags & O_ACCMODE) == O_WRONLY || status.st_size > MOST_COPIED) {
        return -1;
    }
    // A copy that nobody can change. The product would hand over a mount made for it, as M4 does.
    int copy = memfd_create("copy", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    off_t at = 0;
    while (at < status.st_size && copy_file_range(fd, &at, copy, NULL, status.st_size - at, 0) > 0) {
    }
    if (at < status.st_size) {
        char part[65536];
        for (ssize_t got; (got = pread(fd, part, sizeof part, at)) > 0 && at < MOST_COPIED; at += got) {
            if (pwrite(copy, part, got, at) != got) {
                close(copy);
                return -1;
            }
        }
    }
    lseek(copy, 0, SEEK_SET);
    fcntl(copy, F_ADD_SEALS, F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE);
    close(fd);
    return copy;
}

// Puts the numbers that `to` knows in place of those of `from`. 0: refused, and nothing was changed that
// matters: a handle already given is let go by nobody, which costs a place in a table until the app ends.
static int translate(struct app *from, struct app *to, char *data, uint32_t size, const uint64_t *places,
                     const uint32_t *serials, uint32_t count, int *files, int file_count) {
    uint64_t free_from = 0;
    int file = 0;
    for (uint32_t i = 0; i < count; i++) {
        struct object object;
        uint64_t at = places[i];
        if ((at % 4 || at < free_from || size < sizeof object || at > size - sizeof object) &&
            !left_out("places")) {
            return 0;
        }
        free_from = at + sizeof object;
        memcpy(&object, data + at, sizeof object);
        struct thing *thing = NULL;
        int weak = object.type == OWN_WEAK || object.type == HANDLE_WEAK;
        switch (object.type) {
            case OWN:
            case OWN_WEAK:
                if (!(thing = thing_of(from, &object, serials[i]))) {
                    return 0;
                }
                break;
            case HANDLE:
            case HANDLE_WEAK:
                // Only what the sender was given itself: a guessed number leads nowhere.
                if (!(thing = known(from, (uint32_t)object.value))) {
                    return 0;
                }
                break;
            case DESCRIPTOR: {
                if (file == file_count) {
                    return 0;
                }
                int passed = checked_file(files[file]);
                if (passed < 0) {
                    return 0;
                }
                files[file++] = passed;
                object.value = object.cookie = 0;
                break;
            }
            default:
                return 0;
        }
        if (thing && thing->owner == to) {
            thing->held++;  // until its owner says DONE
            thing->lent++;
            object.type = weak ? OWN_WEAK : OWN;
            object.value = thing->object;
            object.cookie = thing->cookie;
        } else if (thing) {
            object.type = weak ? HANDLE_WEAK : HANDLE;
            object.value = handle_for(to, thing);
            object.cookie = 0;  // an address in the other app is none of this one's business
            if (!object.value) {
                return 0;
            }
        }
        memcpy(data + at, &object, sizeof object);
    }
    return file == file_count;
}

static int may_find(struct app *caller, struct app *owner, uint32_t part) {
    char wanted[64];
    snprintf(wanted, sizeof wanted, "%u>%u:%u", caller->uid, owner->uid, part);
    for (char **rule = rules; rule && *rule; rule++) {
        if (strcmp(*rule, wanted) == 0) {
            return 1;
        }
    }
    return caller == owner || left_out("rules");
}

static int offers_of(const struct app *app) {
    int count = 0;
    for (int i = 0; i < offered_count; i++) {
        count += offered[i].thing->of == app;
    }
    return count;
}

static void ask_broker(struct thread *thread, struct message *head, const char *data, const uint64_t *places,
                       const uint32_t *serials) {
    struct message answer = {.kind = RESULT};
    struct { struct object object; uint32_t stability, filler; uint64_t place; } found = {0};
    uint32_t part = 0;
    if (head->size >= 4) {
        memcpy(&part, data, 4);
    }
    if (head->code == OFFER && head->objects == 1 && head->size == 4 + sizeof(struct object) + 4 &&
        places[0] == 4 && offers_of(thread->app) < OFFERS + !!left_out("offers")) {
        struct object object;
        memcpy(&object, data + 4, sizeof object);
        struct thing *thing = object.type == OWN ? thing_of(thread->app, &object, serials[0]) : NULL;
        if (thing) {
            offered[offered_count].thing = thing;
            offered[offered_count].thing->held++;
            offered[offered_count].part = part;
            memcpy(&offered[offered_count++].stability, data + 4 + sizeof object, 4);
        }
    } else if (head->code == FIND) {
        for (int i = 0; i < offered_count; i++) {
            struct thing *thing = offered[i].thing;
            // Not there and not allowed look the same.
            if (offered[i].part == part && thing->owner && thing->owner != thread->app &&
                may_find(thread->app, thing->owner, part)) {
                found.object = (struct object){.type = HANDLE, .flags = 0x13};
                found.object.value = handle_for(thread->app, thing);
                found.stability = offered[i].stability;
                answer.size = sizeof found.object + 4;
                answer.objects = 1;
                send_to(thread, &answer, &found, sizeof found, NULL, 0);
                return;
            }
        }
    }
    send_to(thread, &answer, NULL, 0, NULL, 0);
}

// The thread of `app` that waits, through however many calls, for what `thread` is doing: a call back has to
// run there, or what it holds locked stays locked.
static struct thread *waiting_for(struct thread *thread, struct app *app) {
    int deep = 0;
    for (struct call *call = thread->given; call && call->from && deep++ < 64; call = call->from->given) {
        if (call->from->app == app) {
            return call->from;
        }
    }
    return NULL;
}

// A parcel for `to`: a CALL or an ANSWER. Takes the files. NULL: refused.
static int senders_own;  // for the test of what reading it once is for

static struct waiting *parcel_for(struct app *from, struct app *to, struct message *head, char *rest,
                                  int *files, int file_count) {
    uint32_t length = filled_up(head->size) + head->objects * 8;
    struct waiting *one = malloc(sizeof *one + length);
    memset(one, 0, sizeof *one);
    const uint32_t *serials = (const uint32_t *)(rest + length);
    const uint64_t *places = (const uint64_t *)(rest + filled_up(head->size));
    one->head = (struct message){.size = head->size, .objects = head->objects, .code = head->code,
                                 .call_flags = head->call_flags, .uid = from->uid, .pid = from->pid};
    if (left_out("identity")) {
        one->head.uid = head->uid;  // what the app says of itself
    }
    if (!translate(from, to, rest, head->size, places, serials, head->objects, files, file_count)) {
        memcpy(one->files, files, sizeof(int) * file_count);
        one->file_count = file_count;
        free_waiting(one);
        return NULL;
    }
    int at = 0;
    if (length > INLINE) {
        int file = left_out("once") ? senders_own : memfd_create("parcel", MFD_CLOEXEC | MFD_ALLOW_SEALING);
        if (!left_out("once") && write(file, rest, length) != (ssize_t)length) {
            head->size = 0;
        }
        fcntl(file, F_ADD_SEALS, F_SEAL_SEAL | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_WRITE);
        one->files[at++] = file;
        one->head.flags |= LONG;
    } else {
        memcpy(one->rest, rest, length);
        one->length = length;
    }
    memcpy(one->files + at, files, sizeof(int) * file_count);
    one->file_count = at + file_count;
    return one;
}

static void close_all(int *files, int count) {
    for (int i = 0; i < count; i++) {
        close(files[i]);
    }
}

static void pass_call(struct thread *thread, struct message *head, char *rest, int *files, int file_count) {
    struct thread *caller = head->call_flags & NO_ANSWER ? NULL : thread;
    struct thing *to = known(thread->app, head->handle);
    if (!to || !to->owner || !to->owner->alive) {
        close_all(files, file_count);
        fail(caller, to ? DEAD : REFUSED);
        return;
    }
    struct app *app = to->owner;
    int full = (app->bytes_waiting > MOST_WAITING ||
                app->files_waiting + file_count > MOST_FILES_WAITING) && !left_out("limits");
    struct waiting *one = full ? (close_all(files, file_count), NULL)
                          : parcel_for(thread->app, app, head, rest, files, file_count);
    if (!one) {
        fail(caller, REFUSED);
        return;
    }
    one->head.kind = WORK;
    one->head.object = to->object;
    one->head.cookie = to->cookie;
    one->to = to;
    to->held++;  // until the ANSWER, or DONE after a one-way call
    to->lent += !caller;
    if (caller) {
        one->call = calloc(1, sizeof *one->call);
        *one->call = (struct call){.from = thread, .to = to};
        struct thread *back = waiting_for(thread, app);
        if (back) {
            give(back, one, 1);
            return;
        }
    }
    put_last(app, one);
    pump(app);
}

static void pass_answer(struct thread *thread, struct message *head, char *rest, int *files, int file_count) {
    for (int i = 0; i < app_count * MOST_THREADS && !thread->given && left_out("answers"); i++) {
        struct thread *other = apps[i / MOST_THREADS].threads[i % MOST_THREADS];
        thread = other && other->given ? other : thread;  // as if anyone could answer anyone's call
    }
    struct call *call = thread->given;
    if (!call) {
        close_all(files, file_count);
        return;
    }
    thread->given = call->below;
    if (!call->from) {
        close_all(files, file_count);
    } else {
        struct waiting *one = parcel_for(thread->app, call->from->app, head, rest, files, file_count);
        if (one) {
            one->head.kind = RESULT;
            send_to(call->from, &one->head, one->rest, one->length, one->files, one->file_count);
            free_waiting(one);
        } else {
            fail(call->from, REFUSED);
        }
    }
    release(call->to);
    free(call);
}

static void forget_calls_from(struct thread *gone) {
    for (int i = 0; i < app_count; i++) {
        for (int j = 0; j < MOST_THREADS; j++) {
            struct thread *other = apps[i].threads[j];
            for (struct call *call = other ? other->given : NULL; call; call = call->below) {
                call->from = call->from == gone ? NULL : call->from;
            }
        }
        for (struct waiting *one = apps[i].first; one; one = one->next) {
            if (one->call && one->call->from == gone) {
                one->call->from = NULL;
            }
        }
    }
}

static void end_thread(struct thread *thread) {
    for (int i = 0; i < MOST_THREADS; i++) {
        if (thread->app->threads[i] == thread) {
            thread->app->threads[i] = NULL;
        }
    }
    forget_calls_from(thread);
    for (struct call *call = thread->given, *below; call; call = below) {
        below = call->below;
        fail(call->from, DEAD);
        release(call->to);
        free(call);
    }
    close(thread->fd);
    free(thread);
}

static void end_app(struct app *app) {
    app->alive = 0;
    close(app->fd);
    for (int i = 0; i < MOST_THREADS; i++) {
        if (app->threads[i]) {
            end_thread(app->threads[i]);
        }
    }
    for (int i = 0; i < BUCKETS; i++) {
        for (struct thing **at = &things[i]; *at;) {
            struct thing *thing = *at;
            thing->owner = thing->owner == app ? NULL : thing->owner;
            if (!thing->owner && !thing->held) {
                *at = thing->next;  // named once, in a call that was refused
                free(thing);
            } else {
                at = &thing->next;
            }
        }
    }
    for (struct waiting *one = app->first, *next; one; one = next) {
        next = one->next;
        if (one->call) {
            fail(one->call->from, DEAD);
            free(one->call);
        }
        if (one->to) {
            release(one->to);
        }
        free_waiting(one);
    }
    app->first = NULL;
    app->last = &app->first;
    for (uint32_t i = 0; i < app->handle_count; i++) {
        if (app->handles[i].thing) {
            release(app->handles[i].thing);
        }
    }
    free(app->handles);
    app->handles = NULL;
    app->handle_count = 0;
    for (int i = 0; i < app_count; i++) {
        for (uint32_t j = 0; apps[i].alive && j < apps[i].handle_count; j++) {
            struct handle *handle = &apps[i].handles[j];
            if (handle->thing && !handle->thing->owner && handle->watch) {
                note(&apps[i], (struct message){.kind = DIED, .cookie = handle->watch});
                handle->watch = 0;
            }
        }
    }
}

static int is_open(const struct app *app, const struct thread *thread) {
    for (int i = 0; i < MOST_THREADS; i++) {
        if (app->threads[i] == thread) {
            return 1;
        }
    }
    return 0;
}

static int hear(struct thread *thread);

static void let_go(struct app *app, uint32_t handle, uint32_t given) {
    // A one-way call on another thread's socket may still name it.
    for (int i = 0; i < MOST_THREADS; i++) {
        // No more than a socket holds: an app that never stops talking must not keep the broker here.
        for (int left = 1024; left && app->threads[i] && hear(app->threads[i]) > 0; left--) {
        }
    }
    struct thing *thing = known(app, handle);
    if (thing && app->handles[handle - 1].given == given) {
        app->handles[handle - 1].thing = NULL;
        app->perhaps_free = handle - 1 < app->perhaps_free ? handle - 1 : app->perhaps_free;
        thing->handle_in[app - apps] = 0;
        release(thing);
    }
}

static struct { uint32_t handle, given; struct app *app; } late[4096];
static int late_count;

// One message of an app's thread. 1: there was one; 0: none waits; -1: the thread is gone.
static int hear(struct thread *thread) {
    static _Alignas(8) char buffer[LONGEST + MOST_OBJECTS * 12 + 8];
    struct message head;
    char room[CMSG_SPACE(sizeof(int) * (MOST_FILES + 1))];
    struct iovec parts[] = {{&head, sizeof head}, {buffer, INLINE + MOST_OBJECTS * 12}};
    struct msghdr packet = {.msg_iov = parts, .msg_iovlen = 2, .msg_control = room,
                            .msg_controllen = sizeof room};
    ssize_t got = recvmsg(thread->fd, &packet, MSG_DONTWAIT | MSG_CMSG_CLOEXEC);
    if (got < 0 && (errno == EAGAIN || errno == EINTR)) {
        return 0;
    }
    int files[MOST_FILES + 1], count = 0;
    struct cmsghdr *beside = got > 0 ? CMSG_FIRSTHDR(&packet) : NULL;
    if (beside && beside->cmsg_type == SCM_RIGHTS) {
        count = (beside->cmsg_len - CMSG_LEN(0)) / sizeof(int);
        memcpy(files, CMSG_DATA(beside), count * sizeof(int));
    }
    struct app *app = thread->app;
    int first = 0;
    int wrong = got < (ssize_t)sizeof head || packet.msg_flags & (MSG_TRUNC | MSG_CTRUNC);
    if (!wrong) {
        uint64_t length = (uint64_t)filled_up(head.size) + (uint64_t)head.objects * 12;
        wrong = (head.size > LONGEST || head.objects > MOST_OBJECTS) && !left_out("sizes");
        if (!wrong && head.flags & LONG && head.kind >= CALL) {
            // Read into our own memory first: the app can go on writing in its file.
            wrong = count < 1 || pread(files[0], buffer, length, 0) != (ssize_t)length;
            first = 1;
        } else if (!wrong) {
            wrong = (uint64_t)got != sizeof head + length && !left_out("sizes");
        }
    }
    if (wrong) {
        close_all(files, count);
        end_thread(thread);
        return -1;
    }
    if (first) {
        senders_own = left_out("once") ? dup(files[0]) : -1;
        close(files[0]);
    }
    thread->idle = 0;
    switch (head.kind) {
        case CALL:
            if (head.handle == 0) {
                const uint64_t *places = (const uint64_t *)(buffer + filled_up(head.size));
                close_all(files + first, count - first);
                ask_broker(thread, &head, buffer, places, (const uint32_t *)(places + head.objects));
            } else {
                pass_call(thread, &head, buffer, files + first, count - first);
            }
            break;
        case ANSWER:
            pass_answer(thread, &head, buffer, files + first, count - first);
            break;
        default:
            close_all(files + first, count - first);
            if (head.kind == LET_GO && late_count < 4096) {
                late[late_count].handle = head.handle;
                late[late_count].given = head.serial;
                late[late_count++].app = app;
            } else if (head.kind == DONE) {
                for (struct thing *thing = *bucket(app, head.object); thing; thing = thing->next) {
                    if (thing->owner == app && thing->object == head.object) {
                        thing->busy = head.code ? 0 : thing->busy;
                        if (thing->lent || left_out("lent")) {
                            thing->lent--;
                            release(thing);
                        }
                        break;
                    }
                }
                pump(app);
            } else if (head.kind == WATCH) {
                struct thing *thing = known(app, head.handle);
                if (thing && !thing->owner) {
                    note(app, (struct message){.kind = DIED, .cookie = head.cookie});
                } else if (thing) {
                    app->handles[head.handle - 1].watch = head.cookie;
                }
            }
    }
    if (is_open(app, thread) && (head.flags & IDLE || head.kind == READY)) {
        thread->idle = 1;
        pump(app);
    }
    return 1;
}

static void hear_app(struct app *app) {
    struct message head;
    char room[CMSG_SPACE(sizeof(int))];
    struct iovec part = {&head, sizeof head};
    struct msghdr packet = {.msg_iov = &part, .msg_iovlen = 1, .msg_control = room,
                            .msg_controllen = sizeof room};
    ssize_t got = recvmsg(app->fd, &packet, MSG_DONTWAIT | MSG_CMSG_CLOEXEC);
    if (got < 0 && errno == EAGAIN) {
        return;
    }
    struct cmsghdr *beside = got > 0 ? CMSG_FIRSTHDR(&packet) : NULL;
    if (got != sizeof head || !beside) {
        end_app(app);
        return;
    }
    int fd;
    memcpy(&fd, CMSG_DATA(beside), sizeof fd);
    for (int i = 0; i < THREADS + !!left_out("threads"); i++) {
        if (!app->threads[i]) {
            struct thread *thread = calloc(1, sizeof *thread);
            *thread = (struct thread){.app = app, .fd = fd};
            app->threads[i] = thread;
            // The low bit tells a thread from an app.
            struct epoll_event event = {.events = EPOLLIN, .data.u64 = (uint64_t)(uintptr_t)thread | 1};
            epoll_ctl(poller, EPOLL_CTL_ADD, fd, &event);
            return;
        }
    }
    close(fd);
}

int main(int count, char **words) {
    struct rlimit files;
    getrlimit(RLIMIT_NOFILE, &files);
    files.rlim_cur = left_out("limits") ? 1024 : files.rlim_max;
    setrlimit(RLIMIT_NOFILE, &files);
    poller = epoll_create1(EPOLL_CLOEXEC);
    for (int i = 1; i < count; i++) {
        struct app *app = &apps[app_count];
        if (strcmp(words[i], "--") == 0) {
            rules = words + i + 1;
            break;
        }
        if (app_count == MOST_APPS || sscanf(words[i], "%d:%u:%d", &app->fd, &app->uid, &app->pid) != 3) {
            fprintf(stderr, "broker: %s is not FD:UID:PID\n", words[i]);
            return 2;
        }
        app->alive = 1;
        app->last = &app->first;
        struct epoll_event event = {.events = EPOLLIN, .data.ptr = app};
        epoll_ctl(poller, EPOLL_CTL_ADD, app->fd, &event);
        app_count++;
    }
    for (;;) {
        // One at a time: what it does may end the thread that the next event is about.
        struct epoll_event event;
        int alive = 0;
        if (epoll_wait(poller, &event, 1, -1) == 1) {
            if (event.data.u64 & 1) {
                hear((struct thread *)(uintptr_t)(event.data.u64 & ~1ull));
            } else {
                hear_app(event.data.ptr);
            }
        }
        while (late_count) {
            late_count--;
            let_go(late[late_count].app, late[late_count].handle, late[late_count].given);
        }
        for (int i = 0; i < app_count; i++) {
            alive |= apps[i].alive;
        }
        if (!alive) {
            return 0;
        }
    }
}
