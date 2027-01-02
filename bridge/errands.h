// What another thread wants done on the thread of a PipeWire loop, where streams must be destroyed (T200).
//
// pw_loop_invoke is not enough: PipeWire itself invokes in the middle of its work on a message, which runs
// everything that waits. A stream or connection that is destroyed there is then used and freed again, and the
// helper ends with every app (T247). An event of our own is only ever looked at between two messages.
#pragma once

#include <pipewire/pipewire.h>
#include <pthread.h>

struct errand_waiting {
    void (*what)(void *about);
    void *about;
    int done;
    struct errand_waiting *next;
};

struct errands {
    pthread_mutex_t lock;
    pthread_cond_t ended;
    // Behind the lock.
    struct errand_waiting *first;
    struct pw_loop *loop;
    struct spa_source *event;
};

#define ERRANDS_INIT {.lock = PTHREAD_MUTEX_INITIALIZER, .ended = PTHREAD_COND_INITIALIZER}

static void errands_on_event(void *data, uint64_t count) {
    struct errands *e = data;
    struct errand_waiting *one;
    (void)count;
    pthread_mutex_lock(&e->lock);
    while ((one = e->first)) {
        e->first = one->next;
        pthread_mutex_unlock(&e->lock);
        one->what(one->about);
        pthread_mutex_lock(&e->lock);
        one->done = 1;
        pthread_cond_broadcast(&e->ended);
    }
    pthread_mutex_unlock(&e->lock);
}

// Before the loop's thread starts. 0 if there is no memory for it.
static int errands_begin(struct errands *e, struct pw_loop *loop) {
    e->loop = loop;
    e->event = pw_loop_add_event(loop, errands_on_event, e);
    return e->event != NULL;
}

// Returns when it has been done. Not from the loop's own thread, which would wait for itself.
static void errands_do(struct errands *e, void (*what)(void *about), void *about) {
    struct errand_waiting mine = {.what = what, .about = about}, **last;
    pthread_mutex_lock(&e->lock);
    for (last = &e->first; *last; last = &(*last)->next);
    *last = &mine;
    pw_loop_signal_event(e->loop, e->event);
    while (!mine.done) pthread_cond_wait(&e->ended, &e->lock);
    pthread_mutex_unlock(&e->lock);
}
