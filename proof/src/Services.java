import android.os.*; import java.lang.reflect.*; import java.util.*;
/** Stand-ins for Android's system services, inside the app's own process: every interface answers with an empty result. */
public class Services {
    static final TreeMap<String, Integer> calls = new TreeMap<>();
    static class Local extends Binder {
        final Map<String, IInterface> made = new HashMap<>();
        @Override public IInterface queryLocalInterface(String d) {
            IInterface i = made.get(d);
            if (i == null) try { made.put(d, i = (IInterface) fake(Class.forName(d), this)); } catch (ClassNotFoundException e) { return null; }
            return i;
        }
    }
    static Object fake(final Class<?> c, final IBinder b) {
        return Proxy.newProxyInstance(Services.class.getClassLoader(), new Class<?>[] {c}, (p, m, a) -> {
            if (m.getName().equals("asBinder")) return b;
            if (m.getDeclaringClass() == Object.class) return m.getName().equals("equals") ? (Object) (p == a[0]) : m.getName().equals("hashCode") ? (Object) System.identityHashCode(p) : c.getSimpleName();
            String k = c.getSimpleName() + "." + m.getName(); synchronized (calls) { calls.merge(k, 1, Integer::sum); }
            return Answers.of(k, m, a);
        });
    }
    static void install() throws Exception {
        final Class<?> sm = Class.forName("android.os.ServiceManager"), ism = Class.forName("android.os.IServiceManager"); final Map<String, IBinder> all = new HashMap<>();
        Object f = Proxy.newProxyInstance(Services.class.getClassLoader(), new Class<?>[] {ism}, (p, m, a) -> {
            if (m.getName().equals("asBinder")) return new Binder();
            if (m.getReturnType() == boolean.class) return true;
            if (a == null || a.length == 0 || !(a[0] instanceof String) || !m.getName().matches("(get|check)Service.*")) return Answers.empty(m.getReturnType());
            IBinder b; synchronized (all) { b = all.computeIfAbsent((String) a[0], k -> new Local()); }
            if (m.getReturnType() == IBinder.class) return b;
            Class<?> s = m.getReturnType(); Object o = b;                                      // android.os.Service, a union around ServiceWithMetadata
            for (Method x : s.getMethods()) if (x.getName().equals("serviceWithMetadata")) { Class<?> w = x.getParameterTypes()[0]; o = w.getConstructor().newInstance(); w.getField("service").set(o, b); return x.invoke(null, o); }
            return s.getMethod("binder", IBinder.class).invoke(null, b);
        });
        Field x = sm.getDeclaredField("sServiceManager"); x.setAccessible(true); x.set(null, f);
    }
}
