import java.nio.*; import java.util.*;
/** Android's sound effects: they accept and remember every setting, so that players work; they don't change the sound yet. */
public class Effects {
    static int count = 100; String type = ""; boolean on; final Map<String, byte[]> set = new HashMap<>();
    static Effects of(Object s) { Effects e = (Effects) Media.mine(s); if (e == null) throw new IllegalStateException("effect is released"); return e; }
    static int native_setup(Object s, Object weak, String type, String uuid, int priority, int session, int device, String address, int[] id, Object[] desc, Object parcel, boolean probe) {
        Effects e = new Effects(); e.type = "" + type; if (!e.type.startsWith("7261676f") && !e.type.startsWith("0bed4300") && !e.type.startsWith("0634f220") && !e.type.startsWith("37cc2c00") && !e.type.startsWith("fe3199be") && !e.type.startsWith("47382d60") && !e.type.startsWith("c2e5d5f0")) return -3; Media.mine(s, e); id[0] = ++count;
        try { java.lang.reflect.Constructor<?> k = Class.forName("android.media.audiofx.AudioEffect$Descriptor").getDeclaredConstructor(String.class, String.class, String.class, String.class, String.class); k.setAccessible(true); desc[0] = k.newInstance(type, type, "Insert", "effect", "KiteOS"); } catch (ReflectiveOperationException x) { } return 0;
    }
    static int native_setEnabled(Object s, boolean on) { of(s).on = on; return 0; } static boolean native_getEnabled(Object s) { return of(s).on; } static boolean native_hasControl(Object s) { return true; }
    static int native_setParameter(Object s, int n, byte[] p, int m, byte[] v) { of(s).set.put(Arrays.toString(Arrays.copyOf(p, n)), Arrays.copyOf(v, m)); return 0; }
    static void put(byte[] v, int size, int... x) { ByteBuffer b = ByteBuffer.wrap(v).order(ByteOrder.nativeOrder()); for (int i : x) if (b.remaining() >= size) { if (size == 2) b.putShort((short) i); else b.putInt(i); } }
    static int native_getParameter(Object s, int n, byte[] p, int m, byte[] v) {
        Effects e = of(s); byte[] old = e.set.get(Arrays.toString(Arrays.copyOf(p, n))); if (old != null) { System.arraycopy(old, 0, v, 0, Math.min(v.length, old.length)); return Math.min(v.length, old.length); } int k = n >= 4 ? ByteBuffer.wrap(p).order(ByteOrder.nativeOrder()).getInt() : 0, band = n >= 8 ? ByteBuffer.wrap(p).order(ByteOrder.nativeOrder()).getInt(4) : 0; int[] hz = {60000, 230000, 910000, 3600000, 14000000};
        if (e.type.startsWith("7261676f")) { if (k == 16) put(v, 4, 2); } else if (e.type.startsWith("0bed4300")) { if (k == 0) put(v, 2, 5); else if (k == 1) put(v, 2, -1500, 1500); else if (k == 3) put(v, 4, hz[Math.max(0, Math.min(4, band))]); else if (k == 4) put(v, 4, hz[Math.max(0, Math.min(4, band))] / 2, hz[Math.max(0, Math.min(4, band))] * 2); else if (k == 6) put(v, 2, -1); } else if (k == 0) put(v, 4, 1); return v.length;
    }
    static int native_command(Object s, int c, int n, byte[] a, int m, byte[] r) { return 0; } static void native_release(Object s) { Media.drop(s); } static void native_finalize(Object s) { Media.drop(s); }
    static Object[] native_query_effects(Object s) { return new Object[0]; } static Object[] native_query_pre_processing(Object s, int session) { return new Object[0]; }
}
