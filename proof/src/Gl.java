import java.lang.reflect.*;
/** The native side of a KiteOS window. */
public class Gl {
    static { System.load("/data/libkite_gl.so"); }
    static native long window(int w, int h, long out); static native void size(long k, int w, int h); static native long address(java.nio.Buffer b); static native int quiet(Class<?> c, String name, String sig, int kind); static native void empty(Object s); static native int sound(Class<?> c, String name, String sig, String key); static native void close(long k); static native void board(long at); static native int route(Class<?> home, Class<?> c, String name, String sig, int idx); static native long find(String name); static native int doors(Class<?> home); static native long near(String lib, String name); static native android.view.Surface fromWindow(long window); static native long go(long fn, long a, long b, long c, long d, long e, long f); static native java.nio.ByteBuffer buffer(long at, long n); static native int join(long surface, boolean on); static native int tie(long surface, boolean on, int format); static native int paint(long surface, long view, int w, int h, long ns, int turn, int fit); static native int blob(long surface, byte[] b, int n, int room, long ns); static native int show(long surface, long dec, long frame, int w, int h, long ns, int turn);
    static String sig(Class<?> c) { return c == void.class ? "V" : c == int.class ? "I" : c == long.class ? "J" : c == boolean.class ? "Z" : c == float.class ? "F" : c == double.class ? "D" : c == byte.class ? "B" : c == char.class ? "C" : c == short.class ? "S" : c.isArray() ? "[" + sig(c.getComponentType()) : "L" + c.getName().replace('.', '/') + ";"; }
    /** Android's screen layers do nothing here: Win puts windows on top of each other itself. */
    static void layers() throws Throwable {
        for (Method m : Class.forName("android.graphics.HardwareRenderer").getDeclaredMethods()) if (m.getName().equals("nSetSurfaceControl")) quiet(m.getDeclaringClass(), m.getName(), "(JJ)V", 0);
        for (Method m : Class.forName("android.view.Surface").getDeclaredMethods()) if (Modifier.isNative(m.getModifiers()) && m.getName().matches("native.*From(SurfaceControl|Blast).*")) quiet(m.getDeclaringClass(), m.getName(), "(" + (m.getParameterTypes().length == 2 ? "JJ" : "J") + ")J", m.getName().contains("Blast") ? 5 : 0);
        for (String c : new String[] {"android.graphics.BaseRecordingCanvas", "android.graphics.BaseCanvas"}) for (Method m : Class.forName(c).getDeclaredMethods()) if (m.getName().equals("nPunchHole")) quiet(m.getDeclaringClass(), "nPunchHole", "(JFFFFFFF)V", 0);
        Constructor<?> n = Class.forName("android.view.Surface").getDeclaredConstructor(); n.setAccessible(true); empty(n.newInstance());
        sounds(); blank("android.media.MediaCodecList", "android.media.audiopolicy.AudioProductStrategy", "android.media.audiopolicy.AudioVolumeGroup", "android.media.audiopolicy.AudioVolumeGroups", "android.media.audiopolicy.AudioVolumeGroupChangeHandler", "android.media.AudioPortEventHandler", "android.view.SurfaceControl", "android.view.SurfaceControl$Transaction", "android.graphics.BLASTBufferQueue");
    }
    static void sounds() throws Throwable { try { Media.start(); } catch (Throwable t) { System.out.println("media: " + t); t.printStackTrace(System.out); }
        for (String c : new String[] {"T android.media.AudioTrack", "R android.media.AudioRecord", "S android.media.AudioSystem"}) { Class<?> k = Class.forName(c.substring(2));
            for (Method m : k.getDeclaredMethods()) if (Modifier.isNative(m.getModifiers())) { StringBuilder s = new StringBuilder("("); for (Class<?> p : m.getParameterTypes()) s.append(sig(p)); s.append(")").append(sig(m.getReturnType())); String x = m.getName(); if (c.charAt(0) == 'R' && x.equals("native_setup")) x += m.getParameterTypes()[3] == int.class ? "1" : "2"; if (sound(k, m.getName(), s.toString(), c.charAt(0) + "." + x) != 0) System.out.println("not replaced: " + c + "." + x + s); } }
    }
    /** Every native call of these classes does nothing; handles look valid. */
    static void blank(String... names) throws Throwable {
        for (String c : names) { Class<?> k; try { k = Class.forName(c); } catch (ClassNotFoundException e) { continue; }
            for (Method m : k.getDeclaredMethods()) if (Modifier.isNative(m.getModifiers())) { StringBuilder s = new StringBuilder("("); for (Class<?> p : m.getParameterTypes()) s.append(sig(p)); s.append(")").append(sig(m.getReturnType())); String x = m.getName(); if (quiet(k, x, s.toString(), c.contains("BLAST") && x.equals("nativeCreate") ? 4 : c.contains("BLAST") && x.equals("nativeUpdate") ? 6 : x.equals("nativeGetSurface") ? 7 : c.contains("BLAST") && x.equals("nativeDestroy") ? 8 : x.contains("Finalizer") ? 2 : m.getReturnType() == long.class ? 1 : 0) != 0) System.out.println("not replaced: " + c + "." + x + s); } }
    }
    /* ---- pictures inside a window (video, maps, games) ---- */
    static class Inner extends android.graphics.drawable.Drawable {
        android.graphics.SurfaceTexture st; android.view.Surface s; Object layer; volatile boolean fresh; android.view.View v; int n;
        @Override public void draw(android.graphics.Canvas c) { try {
            if (layer == null) { layer = App.call(App.get(App.call(v, "getViewRootImpl"), "mAttachInfo") == null ? null : App.get(App.get(App.call(v, "getViewRootImpl"), "mAttachInfo"), "mThreadedRenderer"), "createTextureLayer"); App.call(layer, "setSurfaceTexture", st); } int f = (Integer) App.get(v, "mRequestedFormat"); boolean clear = f == -3 || f == -2 || f == 1; if (n == 0) { if (!clear) c.drawColor(0xff000000); return; }
            android.graphics.Rect b = getBounds(); App.call(layer, "prepare", b.width(), b.height(), !clear); if (fresh) { fresh = false; App.call(layer, "updateSurfaceTexture"); } App.call(c, "drawTextureLayer", layer); if (!clear) c.drawColor(0xff000000, android.graphics.PorterDuff.Mode.DST_OVER);
        } catch (Throwable t) { Win.oops(t); } }
        @Override public void setAlpha(int a) { } @Override public void setColorFilter(android.graphics.ColorFilter f) { } @Override public int getOpacity() { return -1; }
    }
    static final java.util.Map<Long, Inner> inner = new java.util.concurrent.ConcurrentHashMap<>(); static volatile boolean homeless = "1".equals(System.getenv("KEYS"));
    static long queue(long q) { if ("1".equals(System.getenv("KEYS"))) System.out.println("inner queue " + Long.toHexString(q)); final Inner i = new Inner(); try { i.st = android.graphics.SurfaceTexture.class.getConstructor(boolean.class).newInstance(false); } catch (Exception e) { return q; } i.s = new android.view.Surface(i.st); inner.put(q, i); homeless = true; i.st.setOnFrameAvailableListener(x -> { i.fresh = true; i.n++; if (i.v != null) i.v.invalidate(); else Win.changed(); }, Win.hd); return q; }
    /* ---- one picture per Android window: KiteOS puts them on top of each other ---- */
    static final int SLOTS = 12, SIZE = 32 + 1600 * 1200 * 4; static final long[] slotOf = new long[SLOTS], window = new long[SLOTS];
    static int slot(long q) { for (int i = 0; i < SLOTS; i++) if (slotOf[i] == q) return i; return -1; }
    static synchronized long root(long q) { int i = slot(0); if (i < 0) { System.out.println("too many windows"); return 0; } slotOf[i] = q; window[i] = window(Win.W, Win.H, Win.at + 4096 + (long) i * SIZE); return q; }
    static android.view.Surface rootSurface(long q) throws Exception { int i = slot(q); if (i < 0) return null; Constructor<?> n = Class.forName("android.view.Surface").getDeclaredConstructor(long.class); n.setAccessible(true); return (android.view.Surface) n.newInstance(window[i]); }
    static synchronized long gone(long q) { inner.remove(q); int i = slot(q); if (q != 0 && i >= 0) { close(window[i]); slotOf[i] = window[i] = 0; Win.changed(); } return 0; }
    static long surface(long q) { Inner i = inner.get(q); try { return i == null ? 0 : (Long) App.get(i.s, "mNativeObject"); } catch (Exception e) { return 0; } }
    static long sized(long q, long w, long h) { int k = slot(q); if (k >= 0 && w > 0 && h > 0) { size(window[k], (int) Math.min(w, 1600), (int) Math.min(h, 1200)); return 0; } Inner i = inner.get(q); if (i != null && w > 0 && h > 0) i.st.setDefaultBufferSize((int) w, (int) h); return 0; }
    /** Gives each queue to the view it belongs to. */
    static void house(android.view.View v) throws Exception {
        if (v instanceof android.view.SurfaceView) { if ("1".equals(System.getenv("KEYS"))) { StringBuilder b = new StringBuilder("inner view " + v); for (String f : new String[] {"mBlastBufferQueue", "mHaveFrame", "mRequestedVisible", "mVisible", "mViewVisibility", "mWindowVisibility", "mSurfaceWidth", "mSurfaceHeight", "mDrawFinished", "mSurface", "mSurfaceCreated"}) try { b.append(" ").append(f).append("=").append(App.get(v, f)); } catch (NoSuchFieldException e) { } System.out.println(b); } Object b = App.get(v, "mBlastBufferQueue"); Inner i = b == null ? null : inner.get((Long) App.get(b, "mNativeObject")); if (i != null && i.v != v) { i.v = v; v.setBackground(i); } }
        if (v instanceof android.view.ViewGroup) for (int k = 0; k < ((android.view.ViewGroup) v).getChildCount(); k++) house(((android.view.ViewGroup) v).getChildAt(k));
    }
}
