import android.app.*; import android.content.*; import android.os.*; import android.view.View; import java.lang.reflect.*; import java.util.*;
/** The part of Android's activity service one app needs: screens open, finish and hand back results; services, broadcasts, alarms and pending intents work inside the app's own process. */
public class Manager {
    static final Object NO = new Object(); static final Handler hd = new Handler(Looper.getMainLooper());
    static class Screen { Object r; Activity act; IBinder token, to; String who; int code; boolean stopped; }
    static class Svc { Service s; ComponentName cn; IBinder token = new Binder(); boolean started; final Map<Object, Object> binds = new HashMap<>(); IBinder answer; boolean asked; int starts; }
    static final List<Screen> stack = new ArrayList<>(); static final Map<String, Svc> services = new HashMap<>(); static final List<Object[]> receivers = new ArrayList<>(); static final Map<Object, Object[]> pending = new WeakHashMap<>();
    static <T> T arg(Method m, Object[] a, Class<T> t, int n) { Class<?>[] p = m.getParameterTypes(); for (int i = 0; i < p.length; i++) if (p[i] == t && n-- == 0) { @SuppressWarnings("unchecked") T v = (T) a[i]; return v; } return null; }
    static int at(Method m, Class<?> t, int from) { Class<?>[] p = m.getParameterTypes(); for (int i = from; i < p.length; i++) if (p[i] == t) return i; return -1; }
    interface Act { void run() throws Throwable; }
    static void post(Act x) { hd.post(() -> run(x)); } static void run(Act x) { try { x.run(); } catch (Throwable t) { while (t instanceof InvocationTargetException) t = t.getCause(); System.out.println("!! " + t); t.printStackTrace(System.out); } }
    /** Calls a method by name, filling each parameter with the next given value that fits, or an empty one. */
    static Object loose(Object o, String name, Object... v) throws Throwable {
        for (Class<?> c = o.getClass(); c != null; c = c.getSuperclass()) for (Method m : c.getDeclaredMethods()) if (m.getName().equals(name)) { Class<?>[] p = m.getParameterTypes(); Object[] a = new Object[p.length]; int k = 0;
            for (int i = 0; i < p.length; i++) { Class<?> b = p[i] == int.class ? Integer.class : p[i] == boolean.class ? Boolean.class : p[i]; if (k < v.length && (v[k] == null ? !p[i].isPrimitive() : b.isInstance(v[k]))) a[i] = v[k++]; else a[i] = p[i].isPrimitive() ? Answers.empty(p[i]) : null; }
            m.setAccessible(true); try { return m.invoke(o, a); } catch (InvocationTargetException e) { throw e.getCause(); } } throw new NoSuchMethodException(name);
    }
    static Screen screen(IBinder t) { for (Screen s : stack) if (s.token == t) return s; return null; }
    static Screen top() { return stack.isEmpty() ? null : stack.get(stack.size() - 1); }
    static Object answer(String k, Method m, Object[] a) throws Exception {
        String n = m.getName();
        if (n.startsWith("startActivity")) { int i = at(m, Intent.class, 0), t = at(m, IBinder.class, i < 0 ? 0 : i); if (i < 0) return NO; final Intent in = new Intent((Intent) a[i]); final IBinder to = t < 0 ? null : (IBinder) a[t]; final String who = t < 0 ? null : (String) a[t + 1]; final int code = t < 0 ? -1 : (Integer) a[t + 2]; if (Outside.ours(in)) { post(() -> Outside.open(in, to, who, code)); return 0; } if (find("activities", in) == null) { App.step("asked to open something outside the app: " + in); return in.getComponent() != null ? -92 : -91; } post(() -> App.launch(in, to, who, code)); return 0; }
        if (n.equals("finishActivity")) { final IBinder t = (IBinder) a[0]; final int code = (Integer) a[1]; final Intent d = (Intent) a[2]; post(() -> finish(t, code, d)); return true; }
        if (n.equals("finishActivityAffinity")) { Screen me = screen((IBinder) a[0]); List<Screen> below = new ArrayList<>(me == null ? stack : stack.subList(0, stack.indexOf(me) + 1)); post(() -> { for (Screen s : below) finish(s.token, 0, null); }); return true; }
        if (n.equals("moveActivityTaskToBack")) { App.step("goes to the background"); return true; }
        if (n.equals("getTasks") || n.equals("getAppTasks")) return NO;
        if (n.equals("isTopOfTask")) return top() != null && top().token == a[0]; if (n.equals("getTaskForActivity")) return 1; if (n.equals("getCallingPackage")) return App.name;
        if (n.equals("startService")) { Intent in = arg(m, a, Intent.class, 0); Object si = find("services", in); if (si == null) return null; post(() -> { Svc s = service(si); s.started = true; s.s.onStartCommand(in, 0, ++s.starts); }); return new ComponentName(App.name, (String) App.get(si, "name")); }
        if (n.startsWith("bindService") || n.equals("bindIsolatedService")) { Intent in = arg(m, a, Intent.class, 0); Object c = null; for (Object x : a) if (x != null && x instanceof IInterface && at(m, Class.forName("android.app.IServiceConnection"), 0) >= 0 && Class.forName("android.app.IServiceConnection").isInstance(x)) c = x; final Object conn = c, si = find("services", in); if (si == null) return 0;
            post(() -> { Svc s = service(si); s.binds.put(((IInterface) conn).asBinder(), conn); if (!s.asked) { s.asked = true; s.answer = s.s.onBind(in); } if (s.answer != null) loose(conn, "connected", s.cn, s.answer, null, false); }); return 1; }
        if (n.equals("unbindService")) { IBinder c = ((IInterface) a[0]).asBinder(); post(() -> { for (Svc s : new ArrayList<>(services.values())) if (s.binds.remove(c) != null && !s.started && s.binds.isEmpty()) stop(s); }); return true; }
        if (n.equals("stopService")) { Object si = find("services", arg(m, a, Intent.class, 0)); Svc s = si == null ? null : services.get(App.get(si, "name")); if (s == null) return 0; post(() -> { s.started = false; if (s.binds.isEmpty()) stop(s); }); return 1; }
        if (n.equals("stopServiceToken")) { for (Svc s : services.values()) if (s.token == a[1]) { int id = (Integer) a[2]; if (id >= 0 && id != s.starts) return false; post(() -> { s.started = false; if (s.binds.isEmpty()) stop(s); }); return true; } return false; }
        if (n.equals("getForegroundServiceType")) return front.getOrDefault(((ComponentName) a[0]).getClassName(), 0);
        if (n.equals("setServiceForeground")) { Notification x = arg(m, a, Notification.class, 0); String c = ((ComponentName) a[0]).getClassName(); int type = (Integer) a[a.length - 1]; Object[] all = (Object[]) App.get(App.pkg, "services"); if (type == -1 && all != null) for (Object o : all) if (c.equals(App.get(o, "name"))) type = (Integer) App.get(o, "mForegroundServiceType"); if (x == null) front.remove(c); else front.put(c, type); if (x != null) App.step("keeps running in the background, notification: " + x.extras.getCharSequence("android.title")); return null; }
        if (n.startsWith("registerReceiver")) { IntentFilter f = arg(m, a, IntentFilter.class, 0); Object r = null; for (Object x : a) if (x != null && x.getClass().getName().contains("ReceiverDispatcher")) r = x; if (r != null) synchronized (receivers) { receivers.add(new Object[] {r, f}); }
            if (f != null && f.hasAction(Intent.ACTION_BATTERY_CHANGED)) return new Intent(Intent.ACTION_BATTERY_CHANGED).putExtra("level", 80).putExtra("scale", 100).putExtra("status", 2).putExtra("plugged", 1).putExtra("present", true).putExtra("health", 2).putExtra("temperature", 300).putExtra("voltage", 4000); return null; }
        if (n.equals("unregisterReceiver")) { synchronized (receivers) { receivers.removeIf(x -> ((IInterface) x[0]).asBinder() == ((IInterface) a[0]).asBinder()); } return null; }
        if (n.startsWith("broadcastIntent")) { broadcast(arg(m, a, Intent.class, 0)); return 0; }
        if (n.startsWith("getIntentSender")) { Object s = Services.fake(m.getReturnType(), new Services.Local()); Intent[] in = arg(m, a, Intent[].class, 0); int type = (Integer) a[0]; Object key = null; if (in != null) for (Object o : pending.keySet().toArray()) { Object[] v = pending.get(o); if (v != null && (Integer) v[0] == type && ((Intent) v[1]).filterEquals(in[in.length - 1])) key = o; } if (key != null) { pending.get(key)[1] = in[in.length - 1]; return ((java.lang.ref.WeakReference<?>) pending.get(key)[2]).get() == null ? s : key; }
            if (in != null) pending.put(s, new Object[] {type, in[in.length - 1], new java.lang.ref.WeakReference<>(s)}); return s; }
        if (n.equals("sendIntentSender")) { for (Object x : a) if (x != null && pending.containsKey(x)) { send(x, arg(m, a, Intent.class, 0)); return 0; } return 0; }
        if (n.equals("getPackageForIntentSender")) return App.name; if (n.equals("getInfoForIntentSender")) { Constructor<?> i = m.getReturnType().getDeclaredConstructor(String.class, int.class, boolean.class, int.class); i.setAccessible(true); Object[] v0 = pending.get(a[0]); Integer kind = v0 == null ? null : (Integer) v0[0]; return i.newInstance(App.name, android.os.Process.myUid(), true, kind == null ? 1 : kind); }
        if (n.equals("getRunningAppProcesses")) { List<Object> l = new ArrayList<>(); ActivityManager.RunningAppProcessInfo i = new ActivityManager.RunningAppProcessInfo(App.name, android.os.Process.myPid(), new String[] {App.name}); i.importance = 100; i.uid = 10100; l.add(i); return l; }
        if (n.equals("getMemoryInfo")) { ActivityManager.MemoryInfo i = arg(m, a, ActivityManager.MemoryInfo.class, 0); if (i != null) { i.totalMem = 8L << 30; i.availMem = 4L << 30; i.threshold = 200L << 20; } return null; }
        if (n.equals("checkPermission") || n.equals("checkUriPermission")) return 0;
        return NO;
    }
    /** Alarms, for as long as the app runs. */
    static Object alarm(Method m, Object[] a) throws Exception {
        if (!m.getName().equals("set")) return NO; PendingIntent p = arg(m, a, PendingIntent.class, 0); Object l = null; for (Object x : a) if (x != null && x.getClass().getName().contains("ListenerWrapper")) l = x; int type = arg(m, a, int.class, 0); long when = arg(m, a, long.class, 0), wait = Math.max(0, when - (type < 2 ? System.currentTimeMillis() : SystemClock.elapsedRealtime())); final Object ls = l;
        hd.postDelayed(() -> run(() -> { if (p != null) p.send(); else if (ls != null) loose(ls, "doAlarm", (Object) null); }), wait); return null;
    }
    static final Map<String, Integer> front = new java.util.concurrent.ConcurrentHashMap<>();
    static void send(Object sender, Intent extra) throws Exception { Object[] v = pending.get(sender); Intent in = new Intent((Intent) v[1]); if (extra != null) in.fillIn(extra, 0); int t = (Integer) v[0]; if (t == 2) post(() -> App.launch(in, null, null, -1)); else if (t == 4 || t == 5) App.app.startService(in); else if (t == 1) broadcast(in); }
    /** The app's own part an intent names, or the one whose filter fits. */
    static Object find(String list, Intent in) throws Exception {
        if (in == null) return null; Object[] l = (Object[]) App.get(App.pkg, list); if (l == null) return null; ComponentName c = in.getComponent(); if (c != null && !c.getPackageName().equals(App.name)) return null;
        if (c != null) for (Object x : l) if (App.get(x, "name").equals(c.getClassName())) return x; if (c != null) return null; List<android.content.pm.ResolveInfo> q = Packages.query(list, in); if (q.isEmpty()) return null; android.content.pm.ResolveInfo i = q.get(0); Object x = i.activityInfo != null ? i.activityInfo : i.serviceInfo; in.setComponent(new ComponentName(App.name, (String) App.get(x, "name"))); return x;
    }
    static Svc service(Object si) throws Throwable {
        String n = (String) App.get(si, "name"); Svc s = services.get(n); if (s != null) return s; s = new Svc(); s.cn = new ComponentName(App.name, n); Context c = (Context) App.call(Class.forName("android.app.ContextImpl"), "createAppContext", App.thread, App.la);
        s.s = (Service) ((ClassLoader) App.call(App.la, "getClassLoader")).loadClass(n).getDeclaredConstructor().newInstance(); App.call(c, "setOuterContext", s.s); App.call(s.s, "attach", c, App.thread, n, s.token, App.app, App.call(Class.forName("android.app.ActivityManager"), "getService")); services.put(n, s); s.s.onCreate(); App.step("service " + n); return s;
    }
    static void stop(Svc s) { services.values().remove(s); s.s.onDestroy(); }
    static void broadcast(Intent in) throws Exception {
        List<Object[]> l; synchronized (receivers) { l = new ArrayList<>(receivers); } for (Object[] x : l) if (x[1] != null && ((IntentFilter) x[1]).hasAction(in.getAction())) post(() -> loose(x[0], "performReceive", new Intent(in), 0, null, null, false, false, 0));
        Object ri = find("receivers", in); if (ri != null) post(() -> { BroadcastReceiver b = (BroadcastReceiver) ((ClassLoader) App.call(App.la, "getClassLoader")).loadClass((String) App.get(ri, "name")).getDeclaredConstructor().newInstance();
            Constructor<?> k = null; for (Constructor<?> q : Class.forName("android.content.BroadcastReceiver$PendingResult").getDeclaredConstructors()) k = q; k.setAccessible(true); Class<?>[] p = k.getParameterTypes(); Object[] v = new Object[p.length]; for (int i = 0; i < v.length; i++) v[i] = p[i] == IBinder.class ? new Binder() : p[i].isPrimitive() ? Answers.empty(p[i]) : null; App.put(b, "mPendingResult", k.newInstance(v)); Context rc = (Context) App.call(App.call(App.app, "getBaseContext"), "getReceiverRestrictedContext"); b.onReceive(rc, in); });
    }
    /** A new screen is on top: the one below pauses and stops. */
    static void opened(Object r, Activity act, IBinder token, IBinder to, String who, int code) throws Throwable {
        Screen old = top(), s = new Screen(); s.r = r; s.act = act; s.token = token; s.to = to; s.who = who; s.code = code; if (old != null) pause(old); stack.add(s);
        android.content.res.TypedArray t = act.obtainStyledAttributes(new int[] {android.R.attr.windowIsTranslucent, android.R.attr.windowIsFloating}); boolean through = t.getBoolean(0, false) || t.getBoolean(1, false); t.recycle();
        if (old != null && !through) hd.postDelayed(() -> run(() -> { if (top() != old && stack.contains(old) && !old.stopped) { old.stopped = true; App.call(old.act, "performStop", true, "covered"); show(old, 4); } }), 300);
    }
    static void show(Screen s, int v) throws Throwable { Object d = App.get(s.act, "mDecor"); if (d != null) ((View) d).setVisibility(v); }
    static void pause(Screen s) throws Throwable { if ((Boolean) App.get(s.act, "mResumed")) { if ((Boolean) App.get(s.act, "mFinished")) App.put(s.act, "mFinished", true); App.call(s.act, "performPause"); } }
    static void finish(IBinder token, int code, Intent data) throws Throwable {
        Screen s = screen(token); if (s == null) return; boolean was = top() == s; stack.remove(s); if (was) pause(s); Screen to = s.to == null ? null : screen(s.to), now = top();
        if (was && now != null && now.stopped) { now.stopped = false; show(now, 0); loose(now.act, "performRestart", true, "back"); }
        if (to != null && s.code >= 0) loose(to.act, "dispatchActivityResult", s.who, s.code, code, data, null, "result");
        if (was && now != null) loose(now.act, "performResume", false, "back");
        if (!s.stopped) App.call(s.act, "performStop", false, "finish"); View d = (View) App.get(s.act, "mDecor"); if (d != null && d.getParent() != null) s.act.getWindowManager().removeViewImmediate(d); App.call(s.act, "performDestroy"); App.call(Win.wmg, "closeAll", token, s.act.getClass().getName(), "Activity");
        App.step("closed " + s.act.getClass().getSimpleName() + (now == null ? ", no screen left" : ", back to " + now.act.getClass().getSimpleName()));
    }
}
