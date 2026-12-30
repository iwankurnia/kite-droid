import android.os.*; import java.lang.reflect.*; import java.util.*;
/** Tells apps about KiteOS's network connection. */
public class Net {
    static final boolean ON = "1".equals(System.getenv("NET"));
    static Object net() throws Throwable { Constructor<?> c = Class.forName("android.net.Network").getDeclaredConstructor(int.class); c.setAccessible(true); return c.newInstance(100); }
    static Object caps() throws Throwable { Class<?> k = Class.forName("android.net.NetworkCapabilities"); Object c = k.getConstructor().newInstance(); App.call(c, "addTransportType", 1); for (int i : new int[] {11, 12, 13, 14, 15, 16, 18, 19, 20, 21}) App.call(c, "addCapability", i); return c; }
    static Object link() throws Throwable { Object l = Class.forName("android.net.LinkProperties").getConstructor().newInstance(); App.call(l, "setInterfaceName", "wlan0"); return l; }
    static Object info() throws Throwable { Object i = Class.forName("android.net.NetworkInfo").getConstructor(int.class, int.class, String.class, String.class).newInstance(1, 0, "WIFI", ""); Class<?> d = Class.forName("android.net.NetworkInfo$DetailedState"); i.getClass().getMethod("setDetailedState", d, String.class, String.class).invoke(i, d.getField("CONNECTED").get(null), null, null); App.call(i, "setIsAvailable", true); return i; }
    static int callback(String n) throws Exception { Field f = Class.forName("android.net.ConnectivityManager").getDeclaredField(n); f.setAccessible(true); return f.getInt(null); }
    static int next = 1;
    static Object answer(Method m, Object[] a) throws Throwable {
        String n = m.getName(); Class<?> r = m.getReturnType();
        if (n.equals("requestNetwork") || n.equals("listenForNetwork")) {
            Object nc = null; Messenger to = null; for (Object x : a) { if (x != null && x.getClass().getName().endsWith("NetworkCapabilities")) nc = x; if (x instanceof Messenger) to = (Messenger) x; } if (nc == null) nc = Class.forName("android.net.NetworkCapabilities").getConstructor().newInstance();
            Class<?> t = Class.forName("android.net.NetworkRequest$Type"); Object type = n.startsWith("listen") ? t.getField("LISTEN").get(null) : t.getEnumConstants()[a[2] instanceof Integer && (Integer) a[2] < t.getEnumConstants().length ? (Integer) a[2] : 0];
            Object q = null; for (Constructor<?> c : r.getDeclaredConstructors()) if (c.getParameterTypes().length == 4) { c.setAccessible(true); q = c.newInstance(nc, -1, next++, type); }
            if (ON && to != null) { Message msg = Message.obtain(); msg.what = callback("CALLBACK_AVAILABLE"); Bundle b = new Bundle(); for (Object x : new Object[] {q, net(), caps(), link()}) b.putParcelable(x.getClass().getSimpleName(), (Parcelable) x); msg.setData(b); final Messenger d = to; new Thread(() -> { try { Thread.sleep(20); d.send(msg); } catch (Exception e) { System.out.println("network news: " + e); } }).start(); }
            return q;
        }
        if (!ON) return null;
        switch (r.getSimpleName()) { case "Network": return net(); case "NetworkInfo": return info(); case "NetworkCapabilities": return caps(); case "LinkProperties": return link(); }
        if (n.equals("getAllNetworks")) { Object l = Array.newInstance(r.getComponentType(), 1); Array.set(l, 0, net()); return l; } if (n.equals("getAllNetworkInfo")) { Object l = Array.newInstance(r.getComponentType(), 1); Array.set(l, 0, info()); return l; }
        return null;
    }
}
