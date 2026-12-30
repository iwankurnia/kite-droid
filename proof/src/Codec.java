import android.media.*; import java.lang.ref.WeakReference; import java.lang.reflect.*; import java.nio.*; import java.util.*;
/** Android's MediaCodec for playing: takes packed data, lets KiteOS decode it, hands out sound, or puts pictures on an Android surface at the right moment. */
public class Codec {
    static final int EVENT = 1, IN = 1, OUT = 2, ERROR = 3, FORMAT = 4, RENDERED = 3, EOS = 4, CONFIG = 2, TRY = -1, CHANGED = -2; static int count;
    static class Slot { ByteBuffer mem; int n; long pts; int flags; long frame; Map<String, Object> format; boolean out; }
    final WeakReference<Object> self; String name, mime; boolean video, hw, async, running, dead, tellRendered, broken; int gen; long dec, surface; android.view.Surface held; int w, h, rate, ch, pcm = 2, turn, inSize; Map<String, Object> asked = new HashMap<>(), told, shownFormat; final List<byte[]> csd = new ArrayList<>();
    final Slot[] in = new Slot[6], out = new Slot[24]; final ArrayDeque<Integer> freeIn = new ArrayDeque<>(), work = new ArrayDeque<>(), ready = new ArrayDeque<>(); final ArrayDeque<Long> later = new ArrayDeque<>(); int waitingOut; Thread worker; boolean ended, more; long lastEnd, frames, shown, dropped, late, worst;
    Codec(Object s) { self = new WeakReference<>(s); }
    static Codec of(Object s) { Codec c = (Codec) Media.mine(s); if (c == null) throw new IllegalStateException("codec is released"); return c; }
    static RuntimeException wrong(String m) { try { Constructor<?> k = Class.forName("android.media.MediaCodec$CodecException").getDeclaredConstructor(int.class, int.class, String.class); k.setAccessible(true); return (RuntimeException) k.newInstance(-1010, 0, m); } catch (Exception e) { return new IllegalStateException(m); } }
    /* ---- making and setting up ---- */
    static void native_setup(Object s, String n, boolean isType, boolean encoder, int pid, int uid) throws java.io.IOException {
        Codec c = new Codec(s); if (encoder) throw new java.io.IOException("no encoders yet"); if (isType) { String m = n.toLowerCase(); n = Codecs.chip().contains(m) ? Codecs.name(m, true) : Codecs.name(m, false); } if (!Codecs.mimes.containsKey(n)) { if (isType) throw new java.io.IOException("no decoder for " + n); throw new IllegalArgumentException("no decoder " + n); }
        c.name = n; c.mime = Codecs.mimes.get(n); c.hw = n.contains(".chip."); c.video = c.mime.startsWith("video"); Media.mine(s, c);
    }
    static int num(Map<String, Object> m, String k, int d) { Object o = m.get(k); return o instanceof Number ? ((Number) o).intValue() : d; }
    static void native_configure(Object s, String[] k, Object[] v, android.view.Surface to, MediaCrypto crypto, Object cas, int flags) {
        Codec c = of(s); if (crypto != null) throw wrong("protected films are not possible"); c.asked.clear(); c.csd.clear(); for (int i = 0; k != null && i < k.length; i++) c.asked.put(k[i], v[i]);
        c.w = num(c.asked, "width", 0); c.h = num(c.asked, "height", 0); c.rate = num(c.asked, "sample-rate", 48000); c.ch = num(c.asked, "channel-count", 2); c.pcm = num(c.asked, "pcm-encoding", 2) == 4 ? 4 : 2; c.turn = num(c.asked, "rotation-degrees", 0); c.inSize = Math.max(num(c.asked, "max-input-size", 0), c.video ? Math.max(65536, c.w * c.h * 3 / 4) : 16384);
        for (int i = 0; i < 4; i++) { Object b = c.asked.get("csd-" + i); if (b instanceof ByteBuffer) { ByteBuffer x = ((ByteBuffer) b).duplicate(); byte[] a = new byte[x.remaining()]; x.get(a); c.csd.add(a); } } if (to != null) c.attach(to); if (Media.TELL) System.out.println("decoder " + c.name + " set up: " + c.asked.keySet() + (to == null ? ", no surface" : ", on a surface")); c.open();
    }
    /** What the decoder must know before the first data, in the shape KiteOS's decoders expect. */
    byte[] extra() {
        if (csd.isEmpty()) return new byte[0]; if (mime.equals("audio/opus")) return csd.get(0); int n = 0;
        if (mime.equals("audio/vorbis") && csd.size() > 1) { byte[] a = csd.get(0), b = csd.get(1), t = {3, 'v', 'o', 'r', 'b', 'i', 's', 0, 0, 0, 0, 0, 0, 0, 0, 1}; java.io.ByteArrayOutputStream o = new java.io.ByteArrayOutputStream(); o.write(2); for (int l : new int[] {a.length, t.length}) { while (l >= 255) { o.write(255); l -= 255; } o.write(l); } o.write(a, 0, a.length); o.write(t, 0, t.length); o.write(b, 0, b.length); return o.toByteArray(); }
        for (byte[] a : csd) n += a.length; byte[] r = new byte[n]; n = 0; for (byte[] a : csd) { System.arraycopy(a, 0, r, n, a.length); n += a.length; } if (mime.equals("audio/flac") && r.length > 42 && r[0] == 'f') return Arrays.copyOfRange(r, 8, 42); return r;
    }
    void open() { byte[] e = extra(); ByteBuffer x = Media.room(e.length + 64), o = Media.room(48); x.put(e); long[] v = {Media.at(x), e.length, video ? w : rate, video ? h : ch, hw ? 1 : 0, pcm}; for (long l : v) o.putLong(l); dec = Media.kite("km_open", Media.at(Media.text(mime)), Media.at(o)); if (dec == 0) throw wrong("KiteOS has no decoder for " + mime); }
    void attach(android.view.Surface to) { try { long n = (Long) App.get(to, "mNativeObject"); if (n == 0) throw new IllegalArgumentException("The surface has been released"); if (n == surface) return; if (surface != 0) Gl.join(surface, false); int r = Gl.join(n, true); if (r != 0 && Media.TELL) System.out.println("surface joined: " + r); surface = n; held = to; } catch (NoSuchFieldException e) { throw wrong("" + e); } catch (RuntimeException e) { throw e; } catch (Exception e) { throw wrong("" + e); } }
    static void native_setSurface(Object s, android.view.Surface to) { Codec c = of(s); synchronized (c.pen) { c.attach(to); } }
    static void native_detachOutputSurface(Object s) { Codec c = of(s); synchronized (c.pen) { if (c.surface != 0) Gl.join(c.surface, false); c.surface = 0; c.held = null; } }
    static void native_setCallback(Object s, Object cb) { of(s).async = cb != null; }
    static void native_enableOnFrameRenderedListener(Object s, boolean on) { of(s).tellRendered = on; }
    static Object getOwnCodecInfo(Object s) { return Codecs.infos.get(of(s).name); }
    static String getCanonicalName(Object s) { return of(s).name; }
    static Object native_getMetrics(Object s) { return new android.os.PersistableBundle(); }
    static Object native_getSupportedVendorParameters(Object s) { return new ArrayList<String>(); }
    static Object native_getRequiredResources(Object s) { return new ArrayList<Object>(); }
    static Object native_getGloballyAvailableResources(Object s) { return new ArrayList<Object>(); }
    /* ---- start, stop ---- */
    void post(int arg1, int arg2, Object o) { post(EVENT, arg1, arg2, o); }
    void post(int what, int arg1, int arg2, Object o) { Object s = self.get(); if (s != null) try { App.call(s, "postEventFromNative", what, arg1, arg2, o); } catch (Throwable t) { System.out.println("decoder event: " + t); } }
    static void native_start(Object s) {
        Codec c = of(s); synchronized (c) { if (c.dead) throw new IllegalStateException(); c.running = true; if (c.worker == null) { for (int i = 0; i < c.in.length; i++) { c.in[i] = new Slot(); c.freeIn.add(i); } for (int i = 0; i < c.out.length; i++) c.out[i] = new Slot(); c.worker = new Thread(c::loop, "decoder-" + ++count); c.worker.setDaemon(true); c.worker.start(); }
            if (c.async) while (!c.freeIn.isEmpty()) c.post(IN, c.freeIn.poll(), null); c.notifyAll(); }
    }
    void empty() { gen++; freeIn.clear(); work.clear(); ready.clear(); for (int i = 0; i < in.length; i++) if (in[i] != null) freeIn.add(i); for (Slot o : out) if (o != null) { if (o.frame != 0) Media.kite("km_free", o.frame); o.frame = 0; o.out = false; } waitingOut = 0; ended = more = false; Media.kite("km_flush", dec); }
    static void native_flush(Object s) { Codec c = of(s); synchronized (c.pen) { synchronized (c.busy) { synchronized (c) { if (c.async) c.running = false; c.empty(); if (!c.async) c.notifyAll(); } } } }
    static void native_stop(Object s) { Codec c = of(s); c.close(false); }
    static void native_reset(Object s) { Codec c = of(s); c.close(false); c.async = false; }
    static void native_release(Object s) { Codec c = (Codec) Media.drop(s); if (c != null) c.close(true); }
    static void native_finalize(Object s) { native_release(s); }
    void close(boolean forever) {
        Thread t; synchronized (this) { dead = true; running = false; notifyAll(); t = worker; worker = null; } if (t != null && t != Thread.currentThread()) try { t.join(2000); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        synchronized (pen) { synchronized (this) { if (dec != 0) { if (video && frames > 0 && Media.TELL || System.getenv("RATE") != null) System.out.println("decoder " + name + " closed: " + frames + " decoded, " + shown + " shown (" + Media.kite("km_shown", dec, 1) + " by the graphics chip), " + dropped + " skipped by the app, " + late + " more than 20 ms late, worst " + worst / 1000000 + " ms"); empty(); Media.kite("km_close", dec); dec = 0; } if (surface != 0) { Gl.join(surface, false); surface = 0; held = null; } for (int i = 0; i < in.length; i++) in[i] = null; freeIn.clear(); told = shownFormat = null; dead = false; frames = shown = dropped = late = worst = 0; } }
    }
    /* ---- the decoder's own thread ---- */
    final Object busy = new Object(), pen = new Object();
    void loop() {
        ByteBuffer info = Media.room(80); long at = Media.at(info);
        while (true) {
            int i = -1, g; boolean canOut; synchronized (this) { while (!dead && !(running && (!work.isEmpty() || more) && waitingOut < (video ? 5 : 12))) try { wait(); } catch (InterruptedException e) { return; } if (dead) return; i = work.isEmpty() ? -1 : work.peek(); g = gen; more = false; }
            synchronized (busy) {
                synchronized (this) { if (dead) return; if (g != gen) continue; } Slot s = i < 0 ? null : in[i]; boolean end = s != null && (s.flags & EOS) != 0; if (end) lastEnd = s.pts; long r = 0;
                if (s == null) r = -11; else if ((s.flags & CONFIG) != 0 && s.n > 0 && !end) { byte[] b = new byte[s.n]; ByteBuffer m = s.mem.duplicate(); m.position(0); m.get(b); synchronized (this) { csd.add(b); Media.kite("km_close", dec); dec = 0; try { open(); } catch (RuntimeException e) { fail(e); return; } } }
                else { if (s.n > 0) r = (int) Media.kite("km_send", dec, Media.at(s.mem), s.n, s.pts, 0); if (r == 0 && end) r = (int) Media.kite("km_send", dec, 0, 0, 0, 1); if (r == -5 && Media.TELL) System.out.println("decoder: damaged data at " + s.pts); }
                if (r != -11) synchronized (this) { work.poll(); s.n = 0; if (async) { if (running) post(IN, i, null); } else { freeIn.add(i); notifyAll(); } }
                while (true) { if (!room()) { synchronized (this) { more = true; } break; } long f = Media.kite("km_get", dec, at); long k = info.getLong(0); if (k == 0) { take(f, info); continue; } if (k == 2 && !ended) { ended = true; Slot o = slot(); o.n = 0; o.flags = EOS; o.pts = lastEnd; give(o); } else if (k == 3) { fail(wrong("the decoder stopped")); return; } break; }
            }
        }
    }
    void fail(RuntimeException e) { System.out.println("decoder " + name + ": " + e); broken = true; if (async) post(ERROR, 0, e); synchronized (this) { notifyAll(); } }
    /** Waits until the app has taken enough of what is ready. */
    boolean room() { synchronized (this) { int g = gen; while (!dead && g == gen && waitingOut >= (video ? 6 : 16)) try { wait(20); if (waitingOut >= (video ? 6 : 16)) return false; } catch (InterruptedException e) { return false; } return !dead; } }
    Slot slot() { synchronized (this) { for (Slot o : out) if (!o.out) { o.out = true; return o; } throw new IllegalStateException("no place left"); } }
    void give(Slot o) { synchronized (this) { int i = 0; while (out[i] != o) i++; waitingOut++; if (async) { if (o.format != null) { shownFormat = o.format; post(FORMAT, 0, o.format); o.format = null; } MediaCodec.BufferInfo b = new MediaCodec.BufferInfo(); b.set(0, o.n, o.pts, o.flags); post(OUT, i, b); } else { ready.add(i); notifyAll(); } } }
    void take(long f, ByteBuffer v) {
        Slot o = slot(); o.pts = v.getLong(8); o.flags = 0; o.format = null; int a = (int) v.getLong(16), b = (int) v.getLong(24), n = (int) v.getLong(32); frames++; Map<String, Object> m = told;
        if (video ? m == null || num(m, "width", 0) != a || num(m, "height", 0) != b : m == null || num(m, "sample-rate", 0) != a || num(m, "channel-count", 0) != b) {
            m = new HashMap<>(); m.put("mime", video ? "video/raw" : "audio/raw"); if (video) { w = a; h = b; m.put("width", a); m.put("height", b); m.put("stride", a); m.put("slice-height", b); m.put("color-format", surface != 0 ? 0x7F000789 : 21); m.put("crop-left", 0); m.put("crop-top", 0); m.put("crop-right", a - 1); m.put("crop-bottom", b - 1); m.put("color-range", v.getLong(40) == 1 ? 1 : 2); m.put("color-standard", v.getLong(48) == 9 ? 6 : v.getLong(48) == 1 || h >= 720 ? 1 : 4); m.put("color-transfer", v.getLong(56) == 16 ? 6 : v.getLong(56) == 18 ? 7 : 3); if (turn != 0) m.put("rotation-degrees", turn); } else { m.put("sample-rate", a); m.put("channel-count", b); m.put("pcm-encoding", pcm); } told = m; o.format = m;
        }
        if (video) { o.frame = f; o.n = surface != 0 ? 8 : a * b * 3 / 2; } else { int size = n * b * (pcm == 4 ? 4 : 2); if (o.mem == null || o.mem.capacity() < size) o.mem = Media.room(Math.max(size, 8192)); o.n = (int) Media.kite("km_sound", dec, f, Media.at(o.mem)); Media.kite("km_free", f); } give(o);
    }
    /* ---- what the app calls while playing ---- */
    static int native_dequeueInputBuffer(Object s, long us) { Codec c = of(s); synchronized (c) { if (c.broken) throw wrong("the decoder stopped"); c.pause(us, false); return c.freeIn.isEmpty() ? TRY : c.freeIn.poll(); } }
    void pause(long us, boolean forOut) { long end = us < 0 ? Long.MAX_VALUE : System.nanoTime() + us * 1000; while (!dead && running && (forOut ? ready : freeIn).isEmpty()) { long left = (end - System.nanoTime()) / 1000000; if (us == 0 || us > 0 && left <= 0) return; try { wait(us < 0 ? 200 : Math.max(1, left)); } catch (InterruptedException e) { Thread.currentThread().interrupt(); return; } } }
    static int native_dequeueOutputBuffer(Object s, MediaCodec.BufferInfo b, long us) { Codec c = of(s); synchronized (c) { if (c.broken) throw wrong("the decoder stopped"); c.pause(us, true); Integer i = c.ready.peek(); if (i == null) return TRY; Slot o = c.out[i]; if (o.format != null) { c.shownFormat = o.format; o.format = null; return CHANGED; } c.ready.poll(); b.set(0, o.n, o.pts, o.flags); return i; } }
    static ByteBuffer getBuffer(Object s, boolean input, int i) {
        Codec c = of(s); synchronized (c) { if (input) { Slot x = c.in[i]; if (x.mem == null) x.mem = Media.room(c.inSize + 64); return Gl.buffer(Media.at(x.mem), c.inSize).order(ByteOrder.nativeOrder()); } Slot o = c.out[i]; if (!o.out || c.video && c.surface != 0) return null; c.plain(o); if (o.mem == null) o.mem = Media.room(16); ByteBuffer r = Gl.buffer(Media.at(o.mem), Math.max(1, o.n)).order(ByteOrder.nativeOrder()); r.limit(o.n); return r; }
    }
    void plain(Slot o) { if (o.frame == 0) return; int n = w * h * 3 / 2; if (o.mem == null || o.mem.capacity() < n) o.mem = Media.room(n); Media.kite("km_copy", dec, o.frame, Media.at(o.mem), w, h, 0); Media.kite("km_free", o.frame); o.frame = 0; o.n = n; }
    static ByteBuffer[] getBuffers(Object s, boolean input) { Codec c = of(s); ByteBuffer[] r = new ByteBuffer[input ? c.in.length : c.out.length]; for (int i = 0; i < r.length; i++) if (input) r[i] = getBuffer(s, true, i); else r[i] = Media.room(0); return r; }
    static Object getImage(Object s, boolean input, int i) throws Exception {
        if (input) return null; Codec c = of(s); synchronized (c) { Slot o = c.out[i]; if (!o.out || !c.video || c.surface != 0) return null; c.plain(o); int n = c.w * c.h; long at = Media.at(o.mem); ByteBuffer[] p = {Gl.buffer(at, n), Gl.buffer(at + n, n / 2 - 1), Gl.buffer(at + n + 1, n / 2 - 1)};
            for (Constructor<?> k : Class.forName("android.media.MediaCodec$MediaImage").getDeclaredConstructors()) if (k.getParameterTypes().length > 8) { k.setAccessible(true); return k.newInstance(p, new int[] {c.w, c.w, c.w}, new int[] {1, 2, 2}, c.w, c.h, 35, true, o.pts, 0, 0, new android.graphics.Rect(0, 0, c.w, c.h), 0L); } } return null;
    }
    static void native_queueInputBuffer(Object s, int i, int off, int n, long pts, int flags) { Codec c = of(s); synchronized (c) { Slot x = c.in[i]; if (off > 0 && n > 0) { ByteBuffer a = x.mem.duplicate(), b = x.mem.duplicate(); a.position(off).limit(off + n); b.position(0); b.put(a.slice()); } x.n = n; x.pts = pts; x.flags = flags; c.work.add(i); c.notifyAll(); } }
    static void native_queueInputBuffers(Object s, int i, Object[] infos) { int from = Integer.MAX_VALUE, to = 0, f = 0; long t = 0; for (Object o : infos) { MediaCodec.BufferInfo b = (MediaCodec.BufferInfo) o; if (b.offset < from) { from = b.offset; t = b.presentationTimeUs; } to = Math.max(to, b.offset + b.size); f |= b.flags; } native_queueInputBuffer(s, i, from, to - from, t, f); }
    static void native_queueSecureInputBuffer(Object s, int i, int off, Object info, long pts, int flags) { throw wrong("protected films are not possible"); }
    static Map<String, Object> getOutputFormatNative(Object s, int i) { return getFormatNative(s, false); }
    static Map<String, Object> getFormatNative(Object s, boolean input) { Codec c = of(s); synchronized (c) { return input ? new HashMap<>(c.asked) : c.shownFormat != null ? new HashMap<>(c.shownFormat) : new HashMap<>(c.asked); } }
    static void setParameters(Object s, String[] k, Object[] v) { }
    static void releaseOutputBuffer(Object s, int i, boolean render, boolean timed, long ns) {
        Codec c = of(s); long f; long pts; int g; synchronized (c) { Slot o = c.out[i]; if (!o.out) return; f = o.frame; pts = o.pts; o.frame = 0; g = c.gen; if (!render || c.surface == 0 || f == 0) { if (f != 0) { Media.kite("km_free", f); c.dropped++; } o.out = false; c.waitingOut--; c.notifyAll(); return; } o.out = false; c.waitingOut--; c.notifyAll(); }
        long wait = timed ? ns - System.nanoTime() : 0; if (wait > 3000000 && wait < 1000000000L) Screen.at(ns, () -> c.show(f, pts, ns, g)); else c.show(f, pts, timed ? ns : 0, g);
    }
    void show(long f, long pts, long ns, int g) { synchronized (pen) { long now = System.nanoTime(); if (dec != 0 && surface != 0 && g == gen) { int r = Gl.show(surface, dec, f, w, h, ns != 0 ? ns : now, turn); if (r == 0) { shown++; if (ns != 0) { long l = now - ns; if (l > 20000000) late++; if (l > worst) worst = l; } } else if (Media.TELL) System.out.println("picture not shown: " + r); if (tellRendered && r == 0) post(RENDERED, 0, 0, rendered(pts, System.nanoTime())); } Media.kite("km_free", f); } }
    static Object rendered(long pts, long ns) { android.os.Bundle b = new android.os.Bundle(); try { App.call(b, "putLong", "0-media-time-us", pts); App.call(b, "putLong", "0-system-nano", ns); } catch (Throwable t) { } return b; }
    /** One quiet thread that shows pictures at their moment. */
    static class Screen { static final PriorityQueue<Object[]> q = new PriorityQueue<>((a, b) -> Long.compare((Long) a[0], (Long) b[0])); static Thread t;
        static void at(long ns, Runnable r) { synchronized (q) { q.add(new Object[] {ns, r}); if (t == null) { t = new Thread(Screen::run, "pictures"); t.setDaemon(true); t.setPriority(8); t.start(); } q.notify(); } }
        static void run() { try { while (true) { Runnable r; synchronized (q) { while (q.isEmpty()) q.wait(); long w = (Long) q.peek()[0] - System.nanoTime() - 1500000; if (w > 0) { q.wait(w / 1000000, (int) (w % 1000000)); continue; } r = (Runnable) q.poll()[1]; } try { r.run(); } catch (Throwable e) { System.out.println("picture: " + e); } } } catch (InterruptedException e) { } }
    }
}
