import java.lang.reflect.*; import java.nio.*; import java.util.*;
/** Android's media classes keep their Java half; what used to be their native half is answered here and handed to KiteOS. */
public class Media {
    static final List<Method> to = new ArrayList<>(); static final List<String> names = new ArrayList<>(); static final boolean TELL = "1".equals(System.getenv("KEYS"));
    /** Every native call of an Android class goes to the method of the same name in ours; what we do not have answers 0 or nothing. */
    static void replace(String android, Class<?> ours) throws Exception {
        Class<?> k = Class.forName(android);
        for (Method m : k.getDeclaredMethods()) if (Modifier.isNative(m.getModifiers())) {
            StringBuilder s = new StringBuilder("("); for (Class<?> p : m.getParameterTypes()) s.append(Gl.sig(p)); s.append(")").append(Gl.sig(m.getReturnType())); Method best = null;
            for (Method x : ours.getDeclaredMethods()) if (x.getName().equals(m.getName()) && x.getParameterTypes().length == m.getParameterTypes().length + 1) { boolean fits = true; for (int i = 0; i < m.getParameterTypes().length; i++) { Class<?> a = x.getParameterTypes()[i + 1], b = m.getParameterTypes()[i]; if (a != b && !(a.isAssignableFrom(b) && !b.isPrimitive())) fits = false; } if (fits) best = x; }
            if (best != null) best.setAccessible(true); int i = to.size(); to.add(best); names.add(k.getSimpleName() + "." + m.getName()); if (Gl.route(Media.class, k, m.getName(), s.toString(), i) != 0) System.out.println("not replaced: " + android + "." + m.getName() + s);
        }
    }
    static final Set<String> missing = Collections.synchronizedSet(new TreeSet<>());
    static Object route(int i, Object self, Object[] o, long[] p) throws Throwable {
        Method m = to.get(i); if (m == null) { if (missing.add(names.get(i)) && TELL) System.out.println("media: nothing for " + names.get(i)); return null; }
        Class<?>[] t = m.getParameterTypes(); Object[] a = new Object[t.length]; a[0] = self; int x = 0, y = 0;
        for (int k = 1; k < t.length; k++) if (!t[k].isPrimitive()) a[k] = o[x++]; else { long v = p[y++]; a[k] = t[k] == int.class ? (Object) (int) v : t[k] == long.class ? (Object) v : t[k] == boolean.class ? (Object) (v != 0) : t[k] == float.class ? (Object) Float.intBitsToFloat((int) v) : t[k] == double.class ? (Object) Double.longBitsToDouble(v) : (Object) (byte) v; }
        try { return m.invoke(null, a); } catch (InvocationTargetException e) { if (TELL) System.out.println("media: " + names.get(i) + " says " + e.getCause()); throw e.getCause(); }
    }
    static long routeP(int i, Object self, Object[] o, long[] p) throws Throwable { Object r = route(i, self, o, p); return r == null ? 0 : r instanceof Boolean ? ((Boolean) r ? 1 : 0) : r instanceof Float ? Float.floatToRawIntBits((Float) r) : r instanceof Double ? Double.doubleToRawLongBits((Double) r) : ((Number) r).longValue(); }
    /* ---- KiteOS's own functions ---- */
    static final Map<String, Long> fns = new java.util.concurrent.ConcurrentHashMap<>();
    static long kite(String fn, long... a) { Long f = fns.get(fn); if (f == null) fns.put(fn, f = Gl.find(fn)); return f == 0 ? 0 : Gl.go(f, a.length > 0 ? a[0] : 0, a.length > 1 ? a[1] : 0, a.length > 2 ? a[2] : 0, a.length > 3 ? a[3] : 0, a.length > 4 ? a[4] : 0, a.length > 5 ? a[5] : 0); }
    static ByteBuffer room(int n) { return ByteBuffer.allocateDirect(n).order(ByteOrder.nativeOrder()); }
    static long at(ByteBuffer b) { return Gl.address(b); }
    static ByteBuffer text(String s) { byte[] b = s.getBytes(); ByteBuffer r = room(b.length + 1); r.put(b).put((byte) 0).position(0); return r; }
    static String text(ByteBuffer b) { byte[] a = new byte[b.capacity()]; b.position(0); b.get(a); b.position(0); int n = 0; while (n < a.length && a[n] != 0) n++; return new String(a, 0, n); }
    /* Which of our objects stands behind an Android one: its own field for that keeps the number. */
    static final Map<Long, Object> all = new java.util.concurrent.ConcurrentHashMap<>(); static final Map<Class<?>, Field> place = new java.util.concurrent.ConcurrentHashMap<>(); static long last = 0x1000;
    static Field place(Object s) { Field f = place.get(s.getClass()); for (Class<?> c = s.getClass(); f == null && c != null; c = c.getSuperclass()) for (String n : new String[] {"mNativeContext", "mNativeAudioEffect"}) try { if (f != null) break; f = c.getDeclaredField(n); f.setAccessible(true); place.put(s.getClass(), f); } catch (NoSuchFieldException e) { } return f; }
    static Object mine(Object s) { try { return all.get(place(s).getLong(s)); } catch (Exception e) { throw new IllegalStateException(e); } }
    static synchronized void mine(Object s, Object o) { try { place(s).setLong(s, ++last); all.put(last, o); } catch (Exception e) { throw new IllegalStateException(e); } }
    static Object drop(Object s) { try { Field f = place(s); long n = f.getLong(s); f.setLong(s, 0); return n == 0 ? null : all.remove(n); } catch (Exception e) { return null; } }
    static void start() throws Throwable {
        Cam.start(); replace("android.media.MediaCodecList", Codecs.class); Codecs.list(); replace("android.media.audiofx.AudioEffect", Effects.class); replace("android.media.SoundPool", Pool.class); int n = Gl.doors(Ndk.class); if (TELL) System.out.println("native doors: " + n); replace("android.media.MediaCodec", Codec.class); replace("android.media.MediaExtractor", Reader.class); replace("android.media.MediaPlayer", Player.class); replace("android.media.MediaMetadataRetriever", Facts.class);
    }
}
