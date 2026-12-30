import android.app.Activity; import android.content.Intent; import android.os.*; import android.view.Surface; import java.io.FileDescriptor; import java.lang.reflect.*; import java.util.*; import org.json.*;
/** Screen sharing: KiteOS asks which screen, and the app gets pictures of that one until the person or the app ends it. Android's own classes see an ordinary "media projection" and a virtual display behind it. */
public class Screens implements Runnable {
    static final Map<Object, Screens> by = Collections.synchronizedMap(new IdentityHashMap<>()); static final Map<Integer, Screens> shown = new java.util.concurrent.ConcurrentHashMap<>(); static int ids = 100;
    final String key; final int fd, node, w, h; final List<Object> told = new ArrayList<>(); Object display; int id, vw, vh, dpi; String name; Surface to; long tied; boolean over, change; int pictures, repeats, worst; Thread t;
    Screens(JSONObject a, int fd) { key = a.optString("key"); this.fd = fd; node = a.optInt("node"); w = a.optInt("w"); h = a.optInt("h"); }
    static void ask(Outside.Back b) throws Throwable {
        Door.ask(Door.q("do", "screen"), (a, f) -> {
            if (!a.optBoolean("ok") || f.length == 0) { App.step("screen: " + a.optString("why")); b.run(Activity.RESULT_CANCELED, null); return; }
            Screens s = new Screens(a, (Integer) App.call(f[0], "getInt$")); App.step("screen: shared, " + s.w + "x" + s.h); Door.ended.put(s.key, () -> s.end(false, "KiteOS")); Intent d = new Intent(); Intent.class.getMethod("putExtra", String.class, IBinder.class).invoke(d, "android.media.projection.extra.EXTRA_MEDIA_PROJECTION", s.token()); b.run(Activity.RESULT_OK, d); });
    }
    IBinder token() throws Exception {
        final Object[] face = new Object[1]; final IBinder b = new Binder() { @Override public IInterface queryLocalInterface(String n) { return (IInterface) face[0]; } };
        face[0] = Proxy.newProxyInstance(Screens.class.getClassLoader(), new Class<?>[] {Class.forName("android.media.projection.IMediaProjection")}, (p, m, a) -> { switch (m.getName()) {
            case "asBinder": return b; case "equals": return p == a[0]; case "hashCode": return System.identityHashCode(p); case "toString": return "screen " + key; case "applyVirtualDisplayFlags": return a[0];
            case "start": if (over) throw new IllegalStateException("The person ended this share"); if (a[0] != null) add(a[0]); return null; case "registerCallback": add(a[0]); return null; case "unregisterCallback": synchronized (told) { told.remove(a[0]); } return null; case "stop": end(true, "the app"); return null;
        } return Answers.empty(m.getReturnType()); }); by.put(face[0], this); return b;
    }
    void add(Object c) { synchronized (told) { for (Object x : told) if (x == c) return; told.add(c); } }
    static void tell(Object c, String what, Object... a) { if (c != null) try { for (Method m : c.getClass().getMethods()) if (m.getName().equals(what) && m.getParameterTypes().length == a.length) { m.setAccessible(true); m.invoke(c, a); return; } } catch (Exception e) { System.out.println("screen: " + what + ": " + e.getCause()); } }
    void end(boolean app, String who) {
        synchronized (this) { if (over) return; over = true; notifyAll(); } Door.ended.remove(key); if (app) Door.tell(Door.q("do", "end", "key", key)); App.step("screen: sharing ended by " + who); List<Object> l; synchronized (told) { l = new ArrayList<>(told); } for (Object c : l) tell(c, "onStop"); if (display != null) tell(display, "onStopped");
    }
    /* ---- the display the app gets ---- */
    static Object answer(Method m, Object[] a) throws Exception {
        switch (m.getName()) {
            case "createVirtualDisplay": { Object c = a[0], p = null; for (int i = 1; i < a.length; i++) if (a[i] != null && by.containsKey(a[i])) p = a[i]; if (p == null) return -1; Screens s = by.get(p); if (s.over) throw new SecurityException("This share has ended"); s.display = a[1]; s.vw = (Integer) App.get(c, "mWidth"); s.vh = (Integer) App.get(c, "mHeight"); s.dpi = (Integer) App.get(c, "mDensityDpi"); s.name = (String) App.get(c, "mName"); s.to = (Surface) App.get(c, "mSurface"); synchronized (Screens.class) { s.id = ids++; } shown.put(s.id, s); App.step("screen: display " + s.id + ", " + s.vw + "x" + s.vh); s.t = new Thread(s, "kite screen"); s.t.setDaemon(true); s.t.start(); for (Object x : new ArrayList<>(s.told)) { tell(x, "onCapturedContentResize", s.w, s.h); tell(x, "onCapturedContentVisibilityChanged", true); } return s.id; }
            case "setVirtualDisplaySurface": { Screens s = of(a[0]); if (s != null) synchronized (s) { s.to = (Surface) a[1]; s.change = true; s.notifyAll(); } return null; }
            case "resizeVirtualDisplay": { Screens s = of(a[0]); if (s != null) synchronized (s) { s.vw = (Integer) a[1]; s.vh = (Integer) a[2]; s.dpi = (Integer) a[3]; s.change = true; s.notifyAll(); } return null; }
            case "releaseVirtualDisplay": { Screens s = of(a[0]); if (s != null) { shown.remove(s.id); synchronized (s) { s.to = null; s.display = null; s.change = true; s.notifyAll(); } } return null; }
        } return Manager.NO;
    }
    static Screens of(Object callback) { for (Screens s : shown.values()) if (s.display == callback) return s; return null; }
    @Override public void run() {
        long v = Media.kite("kv_open", fd, node, w, h, 30); if (v == 0) { end(true, "a fault"); return; } int seen = 0; long last = 0; android.os.Process.setThreadPriority(-4);
        for (;;) {
            long rest = last + 31 - SystemClock.uptimeMillis(); if (rest > 0) SystemClock.sleep(rest); int n = (int) Media.kite("kv_next", v, seen, 200);     // at most 30 a second, always the newest
            Surface s; int vw, vh; boolean again; synchronized (this) { if (over) break; s = to; vw = this.vw & ~1; vh = this.vh & ~1; again = change; change = false; if (s == null && display == null) break; } if (n < 0) { end(true, "KiteOS"); break; } if (n == 0 && !(again && seen > 0)) continue; if (n > 0) seen = n;
            long at = s == null ? 0 : Cam.Device.at(s); if (at != tied) { if (tied != 0) Gl.tie(tied, false, 0); tied = 0; if (at != 0) { int r = Gl.tie(at, true, 1); if (r == 0) tied = at; else System.out.println("screen: surface not joined: " + r); } } if (tied == 0) continue;
            int r = Gl.paint(tied, v, vw, vh, System.nanoTime(), 0, 1); last = SystemClock.uptimeMillis(); if (r == 0) { pictures++; if (n == 0) repeats++; } else if (Media.TELL) System.out.println("screen: picture not taken: " + r);
        }
        if (tied != 0) Gl.tie(tied, false, 0); tied = 0; System.out.println("screen: " + pictures + " pictures, " + repeats + " of them again for a new size, " + Media.kite("kv_about", v, 5) + " us to write one"); Media.kite("kv_close", v); if (!over) end(true, "the app");
    }
}
