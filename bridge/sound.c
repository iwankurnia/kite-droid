// The app's side of sound: it writes into memory that it shares with the desktop's side, which plays it
// (speaker.c, docs/sound.md). Nothing here knows PipeWire.
#define _GNU_SOURCE
#include <errno.h>
#include <linux/futex.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include "sound_shared.h"

#define EXPORT __attribute__((visibility("default")))
// How long the desktop's side may take to answer.
#define PATIENCE_SECONDS 5

struct sound {
    struct sound_shared *shared;
    uint8_t *ring;
    size_t size;
    int connection;
    uint32_t number;
    int64_t frames;
    int rate, bytes;
    int64_t base;  // where the app's own count began, at the last flush
    int64_t frozen, last;
    int users, closing;
    int record;
};

static pthread_mutex_t asking = PTHREAD_MUTEX_INITIALIZER;
static uint32_t numbers;

static int64_t now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ll + t.tv_nsec;
}

static void ask(const struct sound *s, uint32_t what) {
    struct sound_asked asked = {.what = what, .stream = s->number};
    (void)!send(s->connection, &asked, sizeof asked, MSG_NOSIGNAL);
}

// The shared memory for this stream, or a negative errno.
static int opened(int connection, const struct sound_asked *asked) {
    struct timeval patience = {.tv_sec = PATIENCE_SECONDS};
    setsockopt(connection, SOL_SOCKET, SO_RCVTIMEO, &patience, sizeof patience);
    if (send(connection, asked, sizeof *asked, MSG_NOSIGNAL) != sizeof *asked) return -errno;
    for (;;) {
        struct sound_answer said;
        struct iovec part = {&said, sizeof said};
        union {
            struct cmsghdr head;
            char room[CMSG_SPACE(sizeof(int))];
        } beside = {0};
        struct msghdr message = {.msg_iov = &part,
                                 .msg_iovlen = 1,
                                 .msg_control = beside.room,
                                 .msg_controllen = sizeof beside.room};
        struct cmsghdr *one;
        int file = -1;
        ssize_t got = recvmsg(connection, &message, MSG_CMSG_CLOEXEC);
        if (got < 0 && errno == EINTR) continue;
        if (got != sizeof said) return got < 0 ? -errno : -EPIPE;
        one = CMSG_FIRSTHDR(&message);
        if (one && one->cmsg_type == SCM_RIGHTS) memcpy(&file, CMSG_DATA(one), sizeof file);
        if (said.stream == asked->stream) return said.error ? -said.error : file >= 0 ? file : -EPROTO;
        // The answer to somebody who did not wait for it.
        if (file >= 0) close(file);
    }
}

// A stream on the app's connection. Returns NULL and why if the desktop's side would not take it.
static struct sound *stream_of(int connection, struct sound_asked asked, char *why, size_t size) {
    struct sound *s = calloc(1, sizeof *s);
    int rate = asked.rate, channels = asked.channels, format = asked.format, frames = asked.frames;
    int file;
    if (!s) {
        snprintf(why, size, "no memory");
        return NULL;
    }
    pthread_mutex_lock(&asking);
    asked.stream = ++numbers ? numbers : ++numbers;
    file = opened(connection, &asked);
    pthread_mutex_unlock(&asking);
    s->connection = connection;
    s->number = asked.stream;
    if (file >= 0) {
        s->rate = rate;
        s->frames = frames;
        s->bytes = sound_bytes(channels, format);
        s->record = asked.what == ASK_RECORD;
        s->size = SOUND_RING + (size_t)frames * (size_t)s->bytes;
        s->shared = mmap(NULL, s->size, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0);
        close(file);
        if (s->shared != MAP_FAILED) {
            s->ring = (uint8_t *)s->shared + SOUND_RING;
            return s;
        }
        ask(s, ASK_CLOSE);
        file = -ENOMEM;
    }
    snprintf(why, size, "no sound: %s", strerror(-file));
    free(s);
    return NULL;
}

// `frames` is the room the app has to write ahead. The desktop's side says what its volume control shows.
EXPORT struct sound *kd_sound_open(int connection, const char *name, const char *icon, int rate,
                                   int channels, int format, int frames, char *why, size_t size) {
    (void)name;
    (void)icon;
    return stream_of(connection,
                     (struct sound_asked){.what = ASK_OPEN, .rate = rate, .channels = channels,
                                          .format = format, .frames = frames},
                     why, size);
}

// A recording: `frames` is the room the desktop's side has ahead of the app.
EXPORT struct sound *kd_sound_record_open(int connection, int rate, int channels, int format, int frames,
                                          int talk, char *why, size_t size) {
    return stream_of(connection,
                     (struct sound_asked){.what = ASK_RECORD, .rate = rate, .channels = channels,
                                          .format = format, .frames = frames, .talk = talk},
                     why, size);
}

static int64_t gone(const struct sound *s) {
    int64_t played = GET(s->shared->played), skip = GET(s->shared->skip);
    return played > skip ? played : skip;
}

// The frames the app has heard: where the ear is, not where the desktop's side has read to.
EXPORT long kd_sound_heard(struct sound *s) {
    struct sound_shared *shared = s->shared;
    int64_t frame = 0, ns = 0, p, played;
    uint32_t a;
    if (!GET(shared->on)) return s->frozen;
    // It writes a mark in far less than a microsecond, unless it ended in the middle of one.
    for (int i = 0;; i++) {
        a = GET(shared->seq);
        frame = GET(shared->mark_frame);
        ns = GET(shared->mark_ns);
        if (!(a & 1) && a == GET(shared->seq)) break;
        if (i == 100000) return s->frozen;
    }
    if (!ns) return s->frozen;
    p = frame + (now_ns() - ns) * s->rate / 1000000000ll;
    played = GET(shared->played);
    p = (p > played ? played : p) - s->base;
    if (p < s->last) p = s->last;
    s->last = p;
    return (long)p;
}

static void wake(struct sound *s) { syscall(SYS_futex, &s->shared->room, FUTEX_WAKE, 1, NULL, NULL, 0); }

EXPORT void kd_sound_start(struct sound *s) {
    if (GET(s->shared->on) && !GET(s->shared->ending)) return;
    // What was recorded before this is old.
    if (s->record) PUT(s->shared->taken, GET(s->shared->recorded));
    PUT(s->shared->ending, 0);
    PUT(s->shared->mark_ns, 0);
    s->frozen = s->last;
    PUT(s->shared->on, 1);
    ask(s, ASK_PLAY);
}

EXPORT void kd_sound_pause(struct sound *s) {
    s->frozen = s->last = kd_sound_heard(s);
    PUT(s->shared->on, 0);
    ask(s, ASK_PAUSE);
    wake(s);
}

EXPORT void kd_sound_flush(struct sound *s) {
    s->base = s->shared->written;
    PUT(s->shared->skip, s->shared->written);
    PUT(s->shared->mark_ns, 0);
    s->last = s->frozen = 0;
    wake(s);
}

// What is written still plays to its end.
EXPORT void kd_sound_stop(struct sound *s) { PUT(s->shared->ending, 1); }

EXPORT void kd_sound_volume(struct sound *s, float left, float right) {
    s->shared->left = left;
    s->shared->right = right;
}

// Writes frames into the ring, waiting for room when `wait` is set. Returns the frames taken, or -1.
EXPORT long kd_sound_write(struct sound *s, const void *data, long frames, int wait) {
    struct sound_shared *shared = s->shared;
    const uint8_t *from = data;
    long done = 0;
    __atomic_add_fetch(&s->users, 1, __ATOMIC_SEQ_CST);
    while (done < frames) {
        uint32_t seen = GET(shared->room);
        int64_t written = shared->written, room = s->frames - (written - gone(s));
        int64_t k = frames - done < room ? frames - done : room;
        if (GET(shared->dead) || GET(s->closing)) {
            if (!done) done = -1;
            break;
        }
        if (k > 0) {
            int64_t at = written % s->frames, m = s->frames - at < k ? s->frames - at : k;
            memcpy(s->ring + at * s->bytes, from + done * s->bytes, (size_t)(m * s->bytes));
            memcpy(s->ring, from + (done + m) * s->bytes, (size_t)((k - m) * s->bytes));
            PUT(shared->written, written + k);
            done += k;
            // It had nothing to play for a while, or the app was frozen.
            if (GET(shared->on) && GET(shared->asleep)) ask(s, ASK_PLAY);
        }
        if (done == frames || !wait || !GET(shared->on)) break;
        {
            struct timespec most = {.tv_nsec = 100000000};
            PUT(shared->waiting, 1);
            syscall(SYS_futex, &shared->room, FUTEX_WAIT, seen, &most, NULL, 0);
            PUT(shared->waiting, 0);
        }
    }
    __atomic_sub_fetch(&s->users, 1, __ATOMIC_SEQ_CST);
    return done;
}

// Reads recorded frames, waiting for them when `wait` is set. Returns the frames read, or -1.
EXPORT long kd_sound_read(struct sound *s, void *data, long frames, int wait) {
    struct sound_shared *shared = s->shared;
    uint8_t *into = data;
    long done = 0;
    __atomic_add_fetch(&s->users, 1, __ATOMIC_SEQ_CST);
    while (done < frames) {
        uint32_t seen = GET(shared->room);
        int64_t taken = GET(shared->taken), have = GET(shared->recorded) - taken;
        int64_t k = have < frames - done ? have : frames - done;
        if (GET(shared->dead) || GET(s->closing)) {
            if (!done) done = -1;
            break;
        }
        if (k > 0 && have <= s->frames) {
            int64_t at = taken % s->frames, m = s->frames - at < k ? s->frames - at : k;
            memcpy(into + done * s->bytes, s->ring + at * s->bytes, (size_t)(m * s->bytes));
            memcpy(into + (done + m) * s->bytes, s->ring, (size_t)((k - m) * s->bytes));
            PUT(shared->taken, taken + k);
            done += k;
            continue;
        }
        if (!wait || !GET(shared->on)) break;
        {
            struct timespec most = {.tv_nsec = 100000000};
            PUT(shared->waiting, 1);
            syscall(SYS_futex, &shared->room, FUTEX_WAIT, seen, &most, NULL, 0);
            PUT(shared->waiting, 0);
        }
    }
    __atomic_sub_fetch(&s->users, 1, __ATOMIC_SEQ_CST);
    return done;
}

EXPORT long kd_sound_written(struct sound *s) { return (long)(s->shared->written - s->base); }

EXPORT int kd_sound_gaps(struct sound *s) { return GET(s->shared->gaps); }

EXPORT void kd_sound_close(struct sound *s) {
    PUT(s->closing, 1);
    PUT(s->shared->on, 0);
    ask(s, ASK_CLOSE);
    // Somebody may still be writing.
    while (GET(s->users)) {
        struct timespec moment = {.tv_nsec = 1000000};
        wake(s);
        nanosleep(&moment, NULL);
    }
    munmap(s->shared, s->size);
    free(s);
}
