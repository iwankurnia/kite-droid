import android.app.Activity; import android.content.Context; import android.graphics.*; import android.os.*; import android.view.*; import java.io.*; import java.lang.reflect.*; import java.nio.*; import java.nio.channels.FileChannel; import java.util.*;
/** Android's windows in one KiteOS window. Android's own ViewRootImpl lays out every screen, dialog and menu; this puts them on top of each other with the graphics chip, and hands touches, keys and text to the right one. */
public class Win {
    static final String id = System.getenv("WIN") == null || System.getenv("WIN").isEmpty() ? null : System.getenv("WIN"); static int env(String n, int d) { String v = System.getenv(n); return v == null || v.isEmpty() ? d : Integer.parseInt(v); }
    static int W = env("W", 480), H = env("HH", 800); static final int DPI = env("DPI", 160); static final boolean GPU = id != null; static Win last; static Activity app; int w = W, h = H;
    static final Handler hd = new Handler(Looper.getMainLooper()); static Object wmg; static boolean on; static long at; static int frames; static long spent; static boolean due; static MappedByteBuffer m; static final List<Object> held = new ArrayList<>();
    static Object get(Object o, String f) { try { return App.get(o, f); } catch (Exception e) { throw new RuntimeException(e); } }
    static void oops(Throwable t) { while (t instanceof InvocationTargetException) t = t.getCause(); t.printStackTrace(System.out); }
    Win(Activity act) throws Throwable {
        if (!on) renderer(act); last = this; app = act; View d = act.getWindow().getDecorView(); App.put(act, "mDecor", d); act.getWindow().addFlags(0x01000000); App.call(act, "makeVisible");
    }
    static void renderer(Context c) throws Throwable {
        Class<?> k = Class.forName("android.graphics.HardwareRenderer"); App.call(k, "setIsolatedProcess", true); App.call(k, "nInitDisplayInfo", W, H, 60f, 142671872, 0L, 5000000L, false, false, false); App.call(k, "nSetDisplayDensityDpi", DPI); wmg = App.call(Class.forName("android.view.WindowManagerGlobal"), "getInstance"); App.call(Class.forName("android.view.Choreographer"), "setFrameDelay", 16L);
        m = new RandomAccessFile("/out/win-" + id, "rw").getChannel().map(FileChannel.MapMode.READ_WRITE, 0, 4096 + (long) Gl.SLOTS * Gl.SIZE); m.order(ByteOrder.LITTLE_ENDIAN); at = Gl.address(m); Gl.board(at); on = true; new Thread(Win::input, "window input").start();
    }
    /* ---- the window manager's side: what Android asks when a window opens, changes size or closes ---- */
    static Object rootOf(Object w) { return ((java.lang.ref.WeakReference<?>) get(w, "mViewAncestor")).get(); }
    static WindowManager.LayoutParams attrs(Object root) { return (WindowManager.LayoutParams) get(root, "mWindowAttributes"); }
    static Rect frame(Object root) { return (Rect) get(root, "mWinFrame"); }
    static List<?> roots() { synchronized (get(wmg, "mLock")) { return new ArrayList<>((List<?>) get(wmg, "mRoots")); } }
    static int session(String n, Object[] a) throws Exception {
        if ("1".equals(System.getenv("KEYS"))) System.out.println("window: " + n);
        if (!on) return 0; try {
            if (n.startsWith("addToDisplay")) {
                Object root = rootOf(a[0]), info = get(root, "mAttachInfo");
                for (Object x : a) if (x != null && x.getClass().getName().endsWith("InputChannel")) { Object[] p = (Object[]) App.call(x.getClass(), "openInputChannelPair", "kite"); held.add(p[0]); App.call(p[1], "copyTo", x); }
                place(root, (WindowManager.LayoutParams) a[1], -1, -1, a); App.call(get(info, "mTreeObserver"), "addOnPreDrawListener", (ViewTreeObserver.OnPreDrawListener) () -> { changed(); return true; }); hd.post(Win::focus); return 3;
            }
            if (n.startsWith("relayoutAsync")) { changed(); hd.post(Win::focus); return 0; }
            if (n.startsWith("relayout")) { Object root = rootOf(a[0]); place(root, a[1] == null ? attrs(root) : (WindowManager.LayoutParams) a[1], (Integer) a[2], (Integer) a[3], a); changed(); hd.post(Win::focus); }
            if (n.equals("remove")) { changed(); hd.post(Win::focus); }
        } catch (Throwable t) { oops(t); } return 0;
    }
    static void place(Object root, WindowManager.LayoutParams p, int rw, int rh, Object[] a) throws Throwable {
        Rect all = new Rect(0, 0, W, H), f = new Rect(), parent = new Rect(all); if (p.type >= 1000 && p.type < 2000) for (Object r : roots()) { Object w = get(r, "mWindow"); if (r != root && App.call(w, "asBinder") == p.token) parent = new Rect(frame(r)); }
        int fw = p.width == -1 ? parent.width() : p.width >= 0 ? p.width : rw >= 0 ? rw : W, fh = p.height == -1 ? parent.height() : p.height >= 0 ? p.height : rh >= 0 ? rh : H; if ((p.flags & 512) == 0) { fw = Math.min(fw, W); fh = Math.min(fh, H); }
        Gravity.apply(p.gravity, fw, fh, parent, (int) (p.x + p.horizontalMargin * W), (int) (p.y + p.verticalMargin * H), f); if ((p.flags & 512) == 0) Gravity.applyDisplay(p.gravity, all, f);
        for (Object x : a) if (x != null && x.getClass().getName().endsWith("WindowRelayoutResult")) { Object fr = get(x, "frames"); ((Rect) get(fr, "frame")).set(f); ((Rect) get(fr, "displayFrame")).set(all); ((Rect) get(fr, "parentFrame")).set(all); App.call(get(x, "insetsState"), "setDisplayFrame", all); android.content.res.Configuration cf = config(((View) get(root, "mView")).getResources().getConfiguration()); App.call(get(x, "mergedConfiguration"), "setConfiguration", cf, new android.content.res.Configuration()); }
    }
    /** What the app is told about its screen: size, density, and that its window fills it. */
    static android.content.res.Configuration config(android.content.res.Configuration old) throws Throwable {
        android.content.res.Configuration c = new android.content.res.Configuration(old); Object wc = get(c, "windowConfiguration"); Rect all = new Rect(0, 0, W, H); for (String x : new String[] {"setBounds", "setMaxBounds", "setAppBounds"}) App.call(wc, x, all);
        c.densityDpi = DPI; c.screenWidthDp = W * 160 / DPI; c.screenHeightDp = H * 160 / DPI; c.smallestScreenWidthDp = Math.min(c.screenWidthDp, c.screenHeightDp); c.orientation = W > H ? 2 : 1; return c;
    }
    static void configure(Context c) throws Throwable { Object rm = App.call(Class.forName("android.app.ResourcesManager"), "getInstance"); App.call(rm, "applyConfigurationToResources", config(c.getResources().getConfiguration()), null); }
    static Object focused;
    static void focus() {
        try {
            Object top = null; for (Object r : roots()) if (get(r, "mView") != null && (Boolean) get(r, "mAdded") && (attrs(r).flags & 8) == 0 && ((View) get(r, "mView")).getVisibility() == 0) top = r;
            if (top != focused) { if (focused != null) App.call(focused, "windowFocusChanged", false); focused = top; typing = null; if (top != null) App.call(top, "windowFocusChanged", true); } changed();
        } catch (Throwable t) { oops(t); }
    }
    /* ---- drawing: only after something changed ---- */
    static void trace(String s) { if ("1".equals(System.getenv("KEYS"))) System.out.println(s); }
    static void changed() { if (!due) { due = true; Message x = Message.obtain(hd, Win::compose); hd.sendMessageAtFrontOfQueue(x); } }
    /** Tells KiteOS which windows there are, bottom to top: slot, place, size, how dark it is behind each. */
    static void compose() {
        due = false; try {
            if (Gl.homeless) { Gl.homeless = false; for (Object r : roots()) if (get(r, "mView") != null) Gl.house((View) get(r, "mView")); }
            int n = 0; for (Object r : roots()) {
                View v = (View) get(r, "mView"); Object b = get(r, "mBlastBufferQueue"); if (v == null || b == null || v.getVisibility() != 0 || !(Boolean) get(r, "mAdded")) continue; int s = Gl.slot((Long) get(b, "mNativeObject")); if (s < 0) continue;
                WindowManager.LayoutParams p = attrs(r); Rect f = frame(r), in = p.type == 1 ? new Rect() : (Rect) get(p, "surfaceInsets"); int k = 32 + n++ * 24; m.putInt(k, s); m.putInt(k + 4, f.left - in.left); m.putInt(k + 8, f.top - in.top); m.putInt(k + 12, f.width() + in.left + in.right); m.putInt(k + 16, f.height() + in.top + in.bottom); m.putInt(k + 20, (p.flags & 2) != 0 ? (int) (p.dimAmount * 255) : 0);
            }
            m.putInt(16, n); m.putInt(8, W); m.putInt(12, H); m.putInt(4, m.getInt(4) + 1);
        } catch (Throwable e) { oops(e); } frames++;
    }
    /* ---- input ---- */
    static void input() {
        try (BufferedReader r = new BufferedReader(new InputStreamReader(new FileInputStream("/out/in-" + id), "UTF-8"))) { for (String l; (l = r.readLine()) != null; ) { final String x = l; hd.post(() -> { try { if (x.startsWith("text ")) text(x.substring(5)); else if (x.startsWith("key ")) key(x.split(" ")); else event(x.split(" ")); } catch (Throwable t) { oops(t); } }); } } catch (IOException e) { oops(e); }
    }
    static View typing; static Object line;
    /** Typed text goes to the focused field the way an Android keyboard sends it, so any language works. */
    static void text(String t) throws Throwable {
        View top = focused == null ? null : (View) get(focused, "mView"), f = top == null ? null : top.findFocus(); if (f == null) return;
        if (f != typing) { typing = f; line = f.onCreateInputConnection(new android.view.inputmethod.EditorInfo()); } if (line != null) App.call(line, "commitText", t, 1);
    }
    /** Keys that are not text: key CODE META. */
    static void key(String[] p) throws Throwable { if (focused == null) return; long now = SystemClock.uptimeMillis(); for (int a = 0; a < 2; a++) App.call(focused, "dispatchInputEvent", new KeyEvent(now, now, a, Integer.parseInt(p[1]), 0, Integer.parseInt(p[2]), -1, 0, 0, 0x101)); }
    static Object touched; static long down;
    /** size W H | scroll X Y AMOUNT | touch ACTION FINGER ID X Y [ID X Y ...], where FINGER is the one that went down or up. */
    static void event(String[] p) throws Throwable {
        if (p[0].equals("size")) { W = Math.max(200, Math.min(Integer.parseInt(p[1]), 1600)); H = Math.max(200, Math.min(Integer.parseInt(p[2]), 1200)); last.w = W; last.h = H; configure(app); app.onConfigurationChanged(app.getResources().getConfiguration()); for (Object r : roots()) { App.put(r, "mForceNextWindowRelayout", true); ((View) get(r, "mView")).requestLayout(); } return; }
        if (p[0].equals("down") || p[0].equals("up") || p[0].equals("move")) p = new String[] {"touch", p[0].equals("down") ? "0" : p[0].equals("up") ? "1" : "2", "0", "0", p[1], p[2]};
        long now = SystemClock.uptimeMillis(); boolean wheel = p[0].equals("scroll"); int n = wheel ? 1 : (p.length - 3) / 3, act = wheel ? 8 : Integer.parseInt(p[1]), at = 0; MotionEvent.PointerProperties[] pp = new MotionEvent.PointerProperties[n]; MotionEvent.PointerCoords[] pc = new MotionEvent.PointerCoords[n];
        for (int i = 0; i < n; i++) { pp[i] = new MotionEvent.PointerProperties(); pc[i] = new MotionEvent.PointerCoords(); pp[i].toolType = wheel ? 3 : 1; if (wheel) { pc[i].x = Float.parseFloat(p[1]); pc[i].y = Float.parseFloat(p[2]); pc[i].setAxisValue(9, Float.parseFloat(p[3])); } else { pp[i].id = Integer.parseInt(p[3 + 3 * i]); pc[i].x = Float.parseFloat(p[4 + 3 * i]); pc[i].y = Float.parseFloat(p[5 + 3 * i]); pc[i].pressure = 1; pc[i].size = 1; if (p[2].equals(p[3 + 3 * i])) at = i; } }
        if (act == 0 || wheel) { if (act == 0) down = now; touched = null; List<?> all = roots(); for (int i = all.size() - 1; i >= 0 && touched == null; i--) { Object r = all.get(i); int fl = attrs(r).flags; if ((fl & 16) != 0 || ((View) get(r, "mView")).getVisibility() != 0) continue; if (frame(r).contains((int) pc[0].x, (int) pc[0].y) || (fl & (8 | 32)) == 0) touched = r; else if ((fl & 0x40000) != 0 && !wheel) send(r, now, 4, n, pp, pc, 0x1002); } }
        if (touched != null) send(touched, now, act == 5 || act == 6 ? act | at << 8 : act, n, pp, pc, wheel ? 0x2002 : 0x1002);
    }
    static void send(Object r, long now, int act, int n, MotionEvent.PointerProperties[] pp, MotionEvent.PointerCoords[] pc, int source) throws Throwable { MotionEvent e = MotionEvent.obtain(down, now, act, n, pp, pc, 0, 0, 1, 1, -1, 0, source, 0); Rect f = frame(r); e.offsetLocation(-f.left, -f.top); App.call(r, "dispatchInputEvent", e); }
}
