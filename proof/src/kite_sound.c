/* KiteOS side of Android's sound: one PipeWire stream for each AudioTrack. Built against KiteOS's own C library. */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <pipewire/pipewire.h>
#include <spa/param/audio/format-utils.h>
#include <spa/utils/result.h>
#define E __attribute__((visibility("default")))
#define GET(x) __atomic_load_n(&(x), __ATOMIC_ACQUIRE)
#define PUT(x, v) __atomic_store_n(&(x), v, __ATOMIC_RELEASE)
struct snd {
    struct pw_stream *s; struct spa_hook hook; uint8_t *ring; int64_t cap, size, wr, rd; int rate, ch, bytes, fmt, fixed; int on, ending, dead, gaps; float left, right; sem_t room;
    int64_t loop_a, loop_b, loops; int64_t mark_frame, mark_ns, frozen, last; unsigned seq; int wakes;   /* mark: this frame reaches the ear at this moment */
};
static struct pw_thread_loop *loop; static struct pw_context *ctx; static struct pw_core *core; static pthread_mutex_t once = PTHREAD_MUTEX_INITIALIZER; static int broken; static struct spa_hook core_hook;
static int64_t now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000000ll + t.tv_nsec; }
static void copy(struct snd *t, uint8_t *out, int64_t at, int64_t n) {
    while (n > 0) { int64_t p = at % t->size, k = t->size - p < n ? t->size - p : n; memcpy(out, t->ring + p * t->bytes, k * t->bytes); out += k * t->bytes; at += k; n -= k; }
}
static void louder(struct snd *t, void *d, int64_t n) {
    float l = t->left, r = t->right; if (l == 1 && r == 1) return; int64_t m = n * t->ch;
    if (t->fmt == 4) { float *f = d; for (int64_t i = 0; i < m; i++) f[i] *= i % t->ch & 1 ? r : l; } else if (t->fmt == 2) { int16_t *f = d; for (int64_t i = 0; i < m; i++) f[i] = f[i] * (i % t->ch & 1 ? r : l); }
    else if (t->fmt == 22) { int32_t *f = d; for (int64_t i = 0; i < m; i++) f[i] = (double)f[i] * (i % t->ch & 1 ? r : l); } else if (t->fmt == 3) { uint8_t *f = d; for (int64_t i = 0; i < m; i++) f[i] = 128 + (f[i] - 128) * (i % t->ch & 1 ? r : l); }
}
static void process(void *u) {
    struct snd *t = u; struct pw_buffer *b = pw_stream_dequeue_buffer(t->s); if (!b) return; struct spa_data *d = b->buffer->datas; if (!d->data) { pw_stream_queue_buffer(t->s, b); return; } t->wakes++;
    int64_t n = d->maxsize / t->bytes; if (b->requested && (int64_t)b->requested < n) n = b->requested; int64_t rd = t->rd, done = 0; uint8_t *o = d->data;
    struct pw_time c; if (!pw_stream_get_time_n(t->s, &c, sizeof c)) { int64_t ns = c.now + (c.rate.denom ? c.delay * 1000000000ll * c.rate.num / c.rate.denom : 0) + (int64_t)(c.queued + c.buffered) * 1000000000ll / t->rate; PUT(t->seq, t->seq + 1); __atomic_thread_fence(__ATOMIC_SEQ_CST); t->mark_frame = rd; t->mark_ns = ns; __atomic_thread_fence(__ATOMIC_SEQ_CST); PUT(t->seq, t->seq + 1); }
    if (GET(t->on)) while (done < n) {
        int64_t have = GET(t->wr) - rd; int looping = t->fixed && t->loops && rd < t->loop_b; if (looping && t->loop_b - rd < have) have = t->loop_b - rd; if (have > n - done) have = n - done;
        if (have <= 0) { if (looping) { rd = t->loop_a; if (t->loops > 0) t->loops--; continue; } break; }
        copy(t, o + done * t->bytes, rd, have); rd += have; done += have; if (looping && rd == t->loop_b) { rd = t->loop_a; if (t->loops > 0) t->loops--; }
    }
    louder(t, o, done); if (done < n) { memset(o + done * t->bytes, t->fmt == 3 ? 128 : 0, (n - done) * t->bytes); if (t->on && !t->ending && !t->fixed && rd) t->gaps++; }
    PUT(t->rd, rd); d->chunk->offset = 0; d->chunk->stride = t->bytes; d->chunk->size = n * t->bytes; pw_stream_queue_buffer(t->s, b); int v; if (!sem_getvalue(&t->room, &v) && v < 1) sem_post(&t->room);
}
static void state(void *u, enum pw_stream_state a, enum pw_stream_state b, const char *e) { if (b == PW_STREAM_STATE_ERROR) { fprintf(stderr, "sound: %s\n", e ? e : "?"); PUT(((struct snd *)u)->dead, 1); } }
static const struct pw_stream_events events = {PW_VERSION_STREAM_EVENTS, .process = process, .state_changed = state};
static void lost(void *u, uint32_t id, int seq, int res, const char *m) { if (id == PW_ID_CORE && res == -EPIPE) broken = 1; }
static const struct pw_core_events core_events = {PW_VERSION_CORE_EVENTS, .error = lost};
static int begin(void) {
    pthread_mutex_lock(&once);
    if (!loop) { pw_init(0, 0); loop = pw_thread_loop_new("sound", 0); if (loop) ctx = pw_context_new(pw_thread_loop_get_loop(loop), pw_properties_new(PW_KEY_CONFIG_NAME, "client.conf", NULL), 0); if (ctx) pw_thread_loop_start(loop); }
    if (ctx && (!core || broken)) { pw_thread_loop_lock(loop); core = pw_context_connect(ctx, 0, 0); if (core) { broken = 0; spa_zero(core_hook); pw_core_add_listener(core, &core_hook, &core_events, 0); } else fprintf(stderr, "sound: no PipeWire: %s\n", strerror(errno)); pw_thread_loop_unlock(loop); }
    pthread_mutex_unlock(&once); return core != 0;
}
/* fixed: the whole sound is written first and may be played again and again */
E struct snd *ks_open(const char *name, int rate, int ch, int fmt, long frames, int fixed) {
    if (!begin()) return 0; struct snd *t = calloc(1, sizeof *t); t->rate = rate; t->ch = ch; t->fmt = fmt; t->fixed = fixed; t->left = t->right = 1; t->bytes = ch * (fmt == 4 || fmt == 22 ? 4 : fmt == 3 ? 1 : fmt == 21 ? 3 : 2); t->cap = t->size = frames; t->ring = calloc(frames, t->bytes); sem_init(&t->room, 0, 0);
    /* a long buffer means the app does not mind waiting: fewer wake-ups, longer battery */
    long q = frames / 4 < 256 ? 256 : frames / 4 > 8192 ? 8192 : frames / 4; char lat[40]; snprintf(lat, 40, "%ld/%d", q, rate);
    struct pw_properties *p = pw_properties_new(PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CATEGORY, "Playback", PW_KEY_MEDIA_ROLE, "Music", PW_KEY_APP_NAME, name, PW_KEY_NODE_NAME, name, PW_KEY_NODE_DESCRIPTION, name, PW_KEY_NODE_LATENCY, lat, NULL); const char *to = getenv("SOUND_TO"); if (to) pw_properties_set(p, PW_KEY_TARGET_OBJECT, to);
    uint8_t buf[1024]; struct spa_pod_builder b = SPA_POD_BUILDER_INIT(buf, sizeof buf); struct spa_audio_info_raw i = {.format = fmt == 4 ? SPA_AUDIO_FORMAT_F32_LE : fmt == 22 ? SPA_AUDIO_FORMAT_S32_LE : fmt == 21 ? SPA_AUDIO_FORMAT_S24_LE : fmt == 3 ? SPA_AUDIO_FORMAT_U8 : SPA_AUDIO_FORMAT_S16_LE, .rate = rate, .channels = ch};
    static const uint32_t six[8] = {SPA_AUDIO_CHANNEL_FL, SPA_AUDIO_CHANNEL_FR, SPA_AUDIO_CHANNEL_FC, SPA_AUDIO_CHANNEL_LFE, SPA_AUDIO_CHANNEL_RL, SPA_AUDIO_CHANNEL_RR, SPA_AUDIO_CHANNEL_SL, SPA_AUDIO_CHANNEL_SR}; if (ch == 1) i.position[0] = SPA_AUDIO_CHANNEL_MONO; else for (int k = 0; k < ch && k < 8; k++) i.position[k] = six[k];
    const struct spa_pod *f = spa_format_audio_raw_build(&b, SPA_PARAM_EnumFormat, &i); pw_thread_loop_lock(loop); t->s = pw_stream_new(core, name, p); int r = -1; if (t->s) { pw_stream_add_listener(t->s, &t->hook, &events, t); r = pw_stream_connect(t->s, PW_DIRECTION_OUTPUT, PW_ID_ANY, PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS | PW_STREAM_FLAG_RT_PROCESS | PW_STREAM_FLAG_INACTIVE, &f, 1); } pw_thread_loop_unlock(loop);
    if (r < 0) { fprintf(stderr, "sound: %s\n", spa_strerror(r)); return 0; } return t;
}
E long ks_heard(struct snd *t) {
    if (!GET(t->on)) return t->frozen; int64_t f, ns; unsigned a; do { a = GET(t->seq); f = t->mark_frame; ns = t->mark_ns; __atomic_thread_fence(__ATOMIC_SEQ_CST); } while (a & 1 || a != GET(t->seq)); if (!ns) return t->frozen;
    int64_t p = f + (now() - ns) * t->rate / 1000000000ll, rd = GET(t->rd); if (p > rd) p = rd; if (t->fixed && t->loops) return p < 0 ? 0 : p; if (p < t->last) p = t->last; t->last = p; return p;
}
static void active(struct snd *t, int on) { pw_thread_loop_lock(loop); pw_stream_set_active(t->s, on); pw_thread_loop_unlock(loop); }
E void ks_start(struct snd *t) { if (t->on && !t->ending) return; if (t->ending && t->fixed) { t->on = 0; PUT(t->rd, 0); t->last = t->frozen = 0; } t->ending = 0; t->mark_ns = 0; t->frozen = t->fixed ? 0 : t->last; PUT(t->on, 1); active(t, 1); }
E void ks_pause(struct snd *t) { long p = ks_heard(t); t->frozen = t->last = p; PUT(t->on, 0); active(t, 0); sem_post(&t->room); }
E void ks_flush(struct snd *t) { pw_thread_loop_lock(loop); if (t->fixed) t->rd = 0; else t->rd = t->wr = 0; t->last = t->frozen = t->mark_frame = 0; t->mark_ns = 0; pw_thread_loop_unlock(loop); sem_post(&t->room); }
/* stop: what is written still plays to its end */
E void ks_stop(struct snd *t) { if (t->fixed) { ks_pause(t); ks_flush(t); } else PUT(t->ending, 1); }
E void ks_loop(struct snd *t, long a, long b, long n) { t->loop_a = a; t->loop_b = b; t->loops = n; }
E void ks_seek(struct snd *t, long at) { PUT(t->rd, at); t->last = t->frozen = at; }
E void ks_volume(struct snd *t, int l1000, int r1000) { t->left = l1000 / 1000.f; t->right = r1000 / 1000.f; }
E long ks_write(struct snd *t, const uint8_t *p, long n, int wait) {
    long done = 0; while (done < n) { if (GET(t->dead)) return done ? done : -6; int64_t room = t->fixed ? t->size - t->wr % t->size : t->cap - (t->wr - GET(t->rd)), k = n - done < room ? n - done : room;
        if (k > 0) { int64_t at = t->wr % t->size, m = t->size - at < k ? t->size - at : k; memcpy(t->ring + at * t->bytes, p + done * t->bytes, m * t->bytes); memcpy(t->ring, p + (done + m) * t->bytes, (k - m) * t->bytes); PUT(t->wr, t->wr + k); done += k; if (t->fixed) break; }
        if (done == n || !wait || !GET(t->on)) break; struct timespec w; clock_gettime(CLOCK_REALTIME, &w); w.tv_nsec += 100000000; if (w.tv_nsec >= 1000000000) w.tv_sec++, w.tv_nsec -= 1000000000; sem_timedwait(&t->room, &w); } return done;
}
E long ks_written(struct snd *t) { return t->wr; }
E int ks_gaps(struct snd *t) { return t->gaps; }
E int ks_wakes(struct snd *t) { return t->wakes; }
E void ks_close(struct snd *t) { PUT(t->dead, 1); PUT(t->on, 0); sem_post(&t->room); pw_thread_loop_lock(loop); pw_stream_destroy(t->s); pw_thread_loop_unlock(loop); struct timespec w = {0, 2000000}; nanosleep(&w, 0); free(t->ring); free(t); }
