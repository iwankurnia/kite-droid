/* Sound in and out: Android's AudioTrack and AudioRecord calls, answered here instead of by Android's sound server.
   Players go to KiteOS's PipeWire (kite_sound.c); without it they write to /out/sound-N.raw in real time. The microphone is a made-up tone. */
extern int open(const char *, int, ...); extern long write(int, const void *, u64); extern void *malloc(u64);
struct track { int rate, ch, bytes, fmt, cap, fd, on, mode; long wrote, base, played, start; void *k; };
#define K(ret, name, ...) static ret (*name##_)(__VA_ARGS__); if (!name##_) name##_ = kite_wrap(#name);
static int tracks; static void *jf(void **env, int i) { return ((void **)*env)[i]; }
static long now_ns(void) { long t[2]; syscall(228, 1, t); return t[0] * 1000000000 + t[1]; }
static void *fid(void **env, void *o, const char *n, const char *sig) { void *c = ((void *(*)(void *, void *))jf(env, 31))(env, o); return ((void *(*)(void *, void *, const char *, const char *))jf(env, 94))(env, c, n, sig); }
static int geti(void **env, void *o, const char *n) { void *f = fid(env, o, n, "I"); if (!f) { ((void (*)(void *))jf(env, 17))(env); return 0; } return ((int (*)(void *, void *, void *))jf(env, 100))(env, o, f); }
static struct track *tr(void **env, void *o, const char *n) { void *f = fid(env, o, n, "J"); return f ? (struct track *)((long (*)(void *, void *, void *))jf(env, 101))(env, o, f) : 0; }
static void settr(void **env, void *o, const char *n, struct track *t) { void *f = fid(env, o, n, "J"); if (f) ((void (*)(void *, void *, void *, long))jf(env, 110))(env, o, f, (long)t); else dprintf(1, "sound: no field %s\n", n); }
#define TR struct track *t = tr(env, o, "mNativeTrackInJavaObj"); if (!t) return 0;
#define RC struct track *t = tr(env, o, "mNativeAudioRecordHandle"); if (!t) return 0;
static long heard(struct track *t) { if (t->k) { K(long, ks_heard, void *) return ks_heard_(t->k); } long p = t->played; if (t->on) p += (long)((now_ns() - t->start) / 1000 * t->rate / 1000000); return p > t->wrote ? t->wrote : p; }
static struct track *newtrack(void **env, void *o, int *rates, int cap) {
    struct track *t = calloc(1, sizeof *t); int r = 0; ((void (*)(void *, void *, int, int, int *))jf(env, 203))(env, rates, 0, 1, &r); if (r <= 0) r = 48000; ((void (*)(void *, void *, int, int, int *))jf(env, 211))(env, rates, 0, 1, &r);
    t->rate = r; { void *f = fid(env, o, "mChannelMasks", "Landroid/media/AudioFormat$ChannelMasks;"); void *m = f ? ((void *(*)(void *, void *, void *))jf(env, 95))(env, o, f) : 0; t->ch = m ? geti(env, m, "mChannelCount") : 0; } if (t->ch < 1) t->ch = 1; t->fmt = geti(env, o, "mAudioFormat"); t->bytes = t->ch * (t->fmt == 4 || t->fmt == 22 ? 4 : t->fmt == 21 ? 3 : t->fmt == 3 ? 1 : 2); t->cap = cap / t->bytes; if (t->cap < r / 50) t->cap = r / 50; return t;
}
static int t_setup(void **env, void *o, void *weak, void *attr, void *rates, void *masks, int fmt, int size, int mode, void *session, void *parcel, long nat, u8 off, int enc, void *tuner, void *s1, void *s2) {
    struct track *t = newtrack(env, o, rates, size); int one = 17; ((void (*)(void *, void *, int, int, int *))jf(env, 211))(env, session, 0, 1, &one); char n[40]; snprintf(n, 40, "/out/sound-%d.raw", ++tracks); t->mode = mode; t->fd = -1;
    { K(void *, ks_open, const char *, int, int, int, long, int) const char *who = getenv("APPNAME"); if (ks_open_ && !(getenv("NOPIPE") && *getenv("NOPIPE"))) t->k = ks_open_(who && *who ? who : "Android app", t->rate, t->ch, t->fmt, t->cap, mode == 0); } if (!t->k) t->fd = open(n, 0x241, 0644);
    settr(env, o, "mNativeTrackInJavaObj", t); dprintf(1, "sound %d: %d Hz, %d channels, format %d, room for %d ms, mode %d, %s\n", tracks, t->rate, t->ch, t->fmt, t->cap * 1000 / t->rate, mode, t->k ? "to PipeWire" : "to a file"); return 0;
}
static int t_put(struct track *t, const u8 *p, int n, int block) {
    static int says; if (says < 5 && getenv("KEYS")) { says++; dprintf(1, "sound write %d bytes, wrote %ld, heard %ld, block %d\n", n, t->wrote, heard(t), block); } if (t->k) { K(long, ks_write, void *, const u8 *, long, int) long r = ks_write_(t->k, p, n / t->bytes, block); return r < 0 ? (int)r : (int)(r * t->bytes); }
    int done = 0; while (done < n) { long room = t->cap - (t->wrote - heard(t)); if (t->mode == 0) room = n; int k = (n - done) / t->bytes; if (k > room) k = room; if (k > 0) { if (t->fd >= 0) write(t->fd, p + done, k * t->bytes); if (t->wrote == heard(t) && t->on) { t->played = t->wrote; t->start = now_ns(); } t->wrote += k; done += k * t->bytes; }
        if (done + t->bytes > n || !block || !t->on) break; long w[2] = {0, 3000000}; syscall(35, w, 0); } return done; }
#define PUT(name, size) static int name(void **env, void *o, void *a, int off, int n, int fmt, u8 block) { TR u8 *p = malloc(n * size + 1); ((void (*)(void *, void *, int, int, void *))jf(env, size == 1 ? 200 : size == 2 ? 202 : 205))(env, a, off, n, p); int r = t_put(t, p, n * size, block) / size; free(p); return r; }
PUT(t_byte, 1) PUT(t_short, 2) PUT(t_float, 4)
static int t_direct(void **env, void *o, void *b, int off, int n, int fmt, u8 block) { TR u8 *p = ((u8 *(*)(void *, void *))jf(env, 230))(env, b); return p ? t_put(t, p + off, n, block) : -2; }
#define SAY(x) { static int k; if (k < 3 && getenv("KEYS")) { k++; dprintf(1, "sound asks " x ": heard %ld wrote %ld\n", heard(t), t->wrote); } }
#define TO(f) if (t->k) { K(void, f, void *) f##_(t->k); return 0; }
static int t_start(void **env, void *o) { TR TO(ks_start) if (getenv("KEYS")) dprintf(1, "sound start, %ld written\n", t->wrote); if (!t->on) { t->on = 1; t->start = now_ns(); } return 0; }
static int t_stop(void **env, void *o) { TR TO(ks_stop) t->played = heard(t); t->on = 0; return 0; }
static int t_pause(void **env, void *o) { TR TO(ks_pause) if (getenv("KEYS")) dprintf(1, "sound pause or stop, %ld written\n", t->wrote); t->played = heard(t); t->on = 0; return 0; }
static int t_flush(void **env, void *o) { TR SAY("flush") TO(ks_flush) t->wrote = t->played = 0; return 0; }
static int t_release(void **env, void *o) { TR SAY("release") settr(env, o, "mNativeTrackInJavaObj", 0); if (t->k) { K(int, ks_gaps, void *) K(int, ks_wakes, void *) K(void, ks_close, void *) dprintf(1, "sound closed: %ld ms heard, %d gaps, %d wake-ups\n", heard(t) * 1000 / t->rate, ks_gaps_(t->k), ks_wakes_(t->k)); ks_close_(t->k); } if (t->fd >= 0) syscall(3, t->fd); free(t); return 0; }
static int t_pos(void **env, void *o) { TR SAY("position") return (int)heard(t); }
static long t_written(void **env, void *o) { TR if (t->k) { K(long, ks_written, void *) return ks_written_(t->k); } return t->wrote; }
static int t_gaps(void **env, void *o) { TR if (t->k) { K(int, ks_gaps, void *) return ks_gaps_(t->k); } return 0; }
static int t_volume(void **env, void *o, float l, float r) { TR if (getenv("KEYS")) dprintf(1, "sound volume %d %d thousandths\n", (int)(l * 1000), (int)(r * 1000)); if (t->k) { K(void, ks_volume, void *, int, int) ks_volume_(t->k, (int)(l * 1000), (int)(r * 1000)); } return 0; }
static int t_loop(void **env, void *o, int a, int b, int n) { TR if (t->k) { K(void, ks_loop, void *, long, long, long) ks_loop_(t->k, a, b, n); } return 0; }
static int t_seek(void **env, void *o, int at) { TR if (t->k) { K(void, ks_seek, void *, long) ks_seek_(t->k, at); } return 0; }
static int t_again(void **env, void *o) { TR if (t->k) { K(void, ks_seek, void *, long) ks_seek_(t->k, 0); } return 0; }
static int t_cap(void **env, void *o) { TR SAY("room") return t->cap; }
static int t_rate(void **env, void *o) { TR return t->rate; }
static int t_stamp(void **env, void *o, void *a) { TR SAY("time") long v[2] = {heard(t), now_ns()}; if (t->k ? v[0] <= 0 : !t->on) return -3; ((void (*)(void *, void *, int, int, long *))jf(env, 212))(env, a, 0, 2, v); return 0; }
static int s_min(void **env, void *c, int rate, int ch, int fmt) { return rate / 25 * ch * (fmt == 4 ? 4 : fmt == 3 ? 1 : 2); }
static int s_id(void) { static int n = 32; return n += 8; } static int s_48k(void) { return 48000; } static int s_zero(void) { return 0; } static u8 s_yes(void) { return 1; }
/* the microphone */
static int r_setup(void **env, void *o, struct track *t) { settr(env, o, "mNativeAudioRecordHandle", t); dprintf(1, "microphone: %d Hz, %d channels, format %d (a made-up 1000 Hz tone)\n", t->rate, t->ch, t->fmt); return 0; }
static int r_setup1(void **env, void *o, void *weak, void *attr, void *rates, int mask, int index, int fmt, int size, void *session, void *s, long nat, int x) { return r_setup(env, o, newtrack(env, o, rates, size)); }
static int r_setup2(void **env, void *o, void *weak, void *attr, void *rates, void *masks, int fmt, int size, void *session, void *parcel, long nat, int x, int y) { return r_setup(env, o, newtrack(env, o, rates, size)); }
static int r_start(void **env, void *o, int a, int b) { RC t->on = 1; t->start = now_ns(); return 0; }
static int r_stop(void **env, void *o) { RC t->on = 0; return 0; }
static int r_release(void **env, void *o) { RC settr(env, o, "mNativeAudioRecordHandle", 0); free(t); return 0; }
static int r_fill(struct track *t, void *out, int samples, int isfloat, int block) {
    int k = 0; for (; k < samples / t->ch; k++) { while (t->on && (now_ns() - t->start) / 1000 * t->rate / 1000000 <= t->wrote) { if (!block) return k * t->ch; long w[2] = {0, 2000000}; syscall(35, w, 0); } if (!t->on) break;
        int ph = t->wrote++ * 1000 % t->rate; float x = (float)ph / t->rate, y = x < .5f ? 16 * x * (.5f - x) : -16 * (x - .5f) * (1 - x); for (int c = 0; c < t->ch; c++) if (isfloat) ((float *)out)[k * t->ch + c] = y * .5f; else ((short *)out)[k * t->ch + c] = y * 16000; } return k * t->ch; }
static int r_short(void **env, void *o, void *a, int off, int n, u8 block) { RC short *p = malloc(n * 2 + 2); int r = r_fill(t, p, n, 0, block); ((void (*)(void *, void *, int, int, void *))jf(env, 210))(env, a, off, r, p); free(p); return r; }
static int r_float(void **env, void *o, void *a, int off, int n, u8 block) { RC float *p = malloc(n * 4 + 4); int r = r_fill(t, p, n, 1, block); ((void (*)(void *, void *, int, int, void *))jf(env, 213))(env, a, off, r, p); free(p); return r; }
static int r_byte(void **env, void *o, void *a, int off, int n, u8 block) { RC int f = t->fmt == 4; u8 *p = malloc(n + 4); int r = r_fill(t, p, n / (f ? 4 : 2), f, block) * (f ? 4 : 2); ((void (*)(void *, void *, int, int, void *))jf(env, 208))(env, a, off, r, p); free(p); return r; }
static int r_direct(void **env, void *o, void *b, int n, u8 block) { RC int f = t->fmt == 4; u8 *p = ((u8 *(*)(void *, void *))jf(env, 230))(env, b); return p ? r_fill(t, p, n / (f ? 4 : 2), f, block) * (f ? 4 : 2) : -2; }
static struct { const char *n; void *f; } sounds[] = {{"T.native_setup", t_setup}, {"T.native_write_byte", t_byte}, {"T.native_write_short", t_short}, {"T.native_write_float", t_float}, {"T.native_write_native_bytes", t_direct}, {"T.native_start", t_start}, {"T.native_stop", t_stop}, {"T.native_get_underrun_count", t_gaps}, {"T.native_setVolume", t_volume}, {"T.native_set_loop", t_loop}, {"T.native_set_position", t_seek}, {"T.native_reload_static", t_again}, {"T.native_pause", t_pause}, {"T.native_flush", t_flush}, {"T.native_release", t_release}, {"T.native_finalize", t_release},
    {"T.native_get_position", t_pos}, {"T.native_get_written_frames_count", t_written}, {"T.native_get_buffer_size_frames", t_cap}, {"T.native_get_buffer_capacity_frames", t_cap}, {"T.native_get_playback_rate", t_rate}, {"T.native_get_timestamp", t_stamp}, {"T.native_get_min_buff_size", s_min}, {"T.native_get_output_sample_rate", s_48k},
    {"R.native_setup1", r_setup1}, {"R.native_setup2", r_setup2}, {"R.native_start", r_start}, {"R.native_stop", r_stop}, {"R.native_release", r_release}, {"R.native_finalize", r_release}, {"R.native_get_min_buff_size", s_min}, {"R.native_get_buffer_size_in_frames", t_cap}, {"R.native_read_in_byte_array", r_byte}, {"R.native_read_in_short_array", r_short}, {"R.native_read_in_float_array", r_float}, {"R.native_read_in_direct_buffer", r_direct},
    {"S.getPrimaryOutputSamplingRate", s_48k}, {"S.getPrimaryOutputFrameCount", s_48k}, {"S.isSourceActive", s_zero}, {"S.newAudioSessionId", s_id}};
EXPORT int Java_Gl_sound(void **env, void *cls, void *target, void *name, void *sig, void *key) {
    void *fs[] = {jf(env, 169)}; const char *(*chars)(void *, void *, void *) = (void *)fs[0]; struct { const char *n, *s; void *f; } m = {chars(env, name, 0), chars(env, sig, 0), (void *)s_zero}; const char *k = chars(env, key, 0);
    for (u64 i = 0; i < sizeof sounds / sizeof *sounds; i++) if (!strcmp(sounds[i].n, k)) m.f = sounds[i].f; return ((int (*)(void *, void *, void *, int))jf(env, 215))(env, target, &m, 1);
}
/* A service that is not there is not waited for: the call that polls for five seconds becomes the one that looks once. */
static void hurry(void) { u64 b = (u64)dlsym(0, "_ZN7android21defaultServiceManagerEv"); if (!b) return; u64 *slot = (u64 *)(b - 0x5dff0 + 0xd4cd0); if (slot[0] != b - 0x5dff0 + 0xa3630) return; syscall(10, (u64)slot & ~4095ul, 8192, 3); slot[0] = slot[1]; }
