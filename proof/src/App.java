import android.content.Context; import android.graphics.*; import android.os.*; import android.view.View; import java.io.*; import java.lang.reflect.*; import java.util.*;
/** Starts any Android package the way Android's ActivityThread does: App PACKAGE.apk */
public class App {
    static Object pkg, ai; static String name; static Object thread;
    static Object get(Object o, String f) throws Exception { for (Class<?> c = o.getClass(); c != null; c = c.getSuperclass()) try { Field x = c.getDeclaredField(f); x.setAccessible(true); return x.get(o); } catch (NoSuchFieldException e) { } throw new NoSuchFieldException(f); }
    static void put(Object o, String f, Object v) throws Exception { for (Class<?> c = o.getClass(); c != null; c = c.getSuperclass()) try { Field x = c.getDeclaredField(f); x.setAccessible(true); x.set(o, v); return; } catch (NoSuchFieldException e) { } System.out.println("no field " + f); }
    static Object call(Object o, String m, Object... a) throws Throwable {
        for (Class<?> c = o instanceof Class ? (Class<?>) o : o.getClass(); c != null; c = c.getSuperclass()) for (Method x : c.getDeclaredMethods()) if (x.getName().equals(m) && x.getParameterTypes().length == a.length && fits(x.getParameterTypes(), a)) { x.setAccessible(true); try { return x.invoke(o instanceof Class ? null : o, a); } catch (InvocationTargetException e) { throw e.getCause(); } }
        throw new NoSuchMethodException(m);
    }
    static boolean fits(Class<?>[] p, Object[] a) { for (int i = 0; i < p.length; i++) if (a[i] != null && !p[i].isPrimitive() && !p[i].isInstance(a[i]) || a[i] == null && p[i].isPrimitive()) return false; return true; }
    static Looper prep() { Looper.prepareMainLooper(); return Looper.getMainLooper(); }
    static void step(String s) { Stage.step(s); }
    public static void main(String[] a) throws Throwable {
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> { System.out.println("!! thread " + t.getName()); e.printStackTrace(System.out); System.out.flush(); });
        new Handler(Looper.getMainLooper() == null ? prep() : Looper.getMainLooper()); try { run(a); } catch (Throwable t) { t.printStackTrace(System.out); System.out.flush(); }
        System.out.println("asked: " + Services.calls); step("READY"); Looper.loop();
    }
    static void run(String[] a) throws Throwable {
        if (System.getenv("STACKS") != null) new Thread(() -> { try { Thread.sleep(1000 * Integer.parseInt(System.getenv("STACKS"))); for (Map.Entry<Thread, StackTraceElement[]> e : Thread.getAllStackTraces().entrySet()) { StringBuilder b = new StringBuilder("stack " + e.getKey().getName() + " " + e.getKey().getState()); for (int i = 0; i < Math.min(14, e.getValue().length); i++) b.append(" < ").append(e.getValue()[i].getClassName().replaceAll(".*\\.", "")).append(".").append(e.getValue()[i].getMethodName()).append(":").append(e.getValue()[i].getLineNumber()); System.out.println(b); } } catch (Exception x) { } }).start(); quiet(); Services.install(); Who.start(); if (Win.GPU) { Gl.layers(); Gl.blank("android.hardware.SystemSensorManager"); } Class<?> sh = Class.forName("com.android.internal.os.ApplicationSharedMemory"); sh.getMethod("setInstance", sh).invoke(null, sh.getMethod("create").invoke(null)); 
        thread = Class.forName("android.app.ActivityThread").getMethod("systemMain").invoke(null); Context sys = (Context) call(thread, "getSystemContext"); step("ActivityThread"); Win.configure(sys); call(Class.forName("android.app.ActivityThread"), "initializeMainlineModules"); call(Class.forName("android.security.keystore2.AndroidKeyStoreProvider"), "install");
        Class<?> am = Class.forName("android.util.ArrayMap"), fi = Class.forName("android.content.pm.FeatureInfo"), fc = Class.forName("android.content.pm.SystemFeaturesCache"); Object fm = am.getConstructor().newInstance();
        for (String f : new String[] {"android.hardware.touchscreen", "android.hardware.screen.portrait", "android.hardware.screen.landscape", "android.hardware.wifi", "android.hardware.ram.normal", "android.software.webview"}) { Object x = fi.getConstructor().newInstance(); put(x, "name", f); ((Map<Object, Object>) fm).put(f, x); }
        Constructor<?> fk = fc.getDeclaredConstructor(am); fk.setAccessible(true); call(fc, "setInstance", fk.newInstance(fm));
        try { Class.forName("android.graphics.Typeface").getMethod("loadPreinstalledSystemFontMap").invoke(null); } catch (NoSuchMethodException e) { }
        Object pm = call(sys, "getPackageManager"); pkg = call(pm, "getPackageArchiveInfo", a[0], 0x1 | 0x2 | 0x4 | 0x8 | 0x80 | 0x1000 | 0x40 | 0x8000000 | 0x4000 | 0x200); if (pkg == null) throw new IOException("package not readable");
        ai = get(pkg, "applicationInfo"); name = (String) get(pkg, "packageName"); Packages.read(a[0]); String d = "/data/user/0/" + name; new File(d).mkdirs();
        for (String f : new String[] {"sourceDir", "publicSourceDir"}) put(ai, f, a[0]);
        String ld = "/data/app-lib/" + (System.getenv("LIBS") == null ? name : System.getenv("LIBS")); put(ai, "nativeLibraryDir", ld); put(ai, "nativeLibraryRootDir", ld); put(ai, "primaryCpuAbi", ld.contains("arm64") ? "arm64-v8a" : "x86_64"); put(ai, "dataDir", d); put(ai, "deviceProtectedDataDir", d); put(ai, "credentialProtectedDataDir", d); put(ai, "uid", 10100); put(ai, "enabled", true); put(ai, "processName", name);
        Object[] acts = (Object[]) get(pkg, "activities"), prov = (Object[]) get(pkg, "providers"); step(name + ": " + acts.length + " activities, " + (prov == null ? 0 : prov.length) + " providers");
        for (String k : new String[] {"activities", "providers", "services", "receivers"}) { Object[] l = (Object[]) get(pkg, k); if (l != null) for (Object x : l) put(x, "applicationInfo", ai); }
        Object ci = Class.forName("android.content.res.CompatibilityInfo").getField("DEFAULT_COMPATIBILITY_INFO").get(null);
        put(thread, "mSystemThread", false); java.lang.reflect.Field mh = Class.forName("android.app.ActivityThread").getDeclaredField("sMainThreadHandler"); mh.setAccessible(true); if (mh.get(null) == null) mh.set(null, call(thread, "getHandler")); call(Class.forName("android.os.Process"), "setArgV0", name); call(Class.forName("android.ddm.DdmHandleAppName"), "setAppName", name, 0);
        Object bind = Class.forName("android.app.ActivityThread$AppBindData").getDeclaredConstructors()[0]; ((Constructor<?>) bind).setAccessible(true); bind = ((Constructor<?>) bind).newInstance(); put(bind, "processName", name); put(bind, "appInfo", ai); put(thread, "mBoundApplication", bind);
        Object la = call(thread, "getPackageInfoNoCheck", ai); put(bind, "info", la); Object ins = Class.forName("android.app.Instrumentation").getConstructor().newInstance(); put(thread, "mInstrumentation", ins);
        call(Class.forName("android.security.net.config.ApplicationConfig"), "setDefaultInstance", (Object) null); Context app = (Context) call(la, "makeApplicationInner", false, null); put(thread, "mInitialApplication", app); step("application " + app.getClass().getName());
        if (prov != null) { List<Object> here = new ArrayList<>(); for (Object p : prov) if (name.equals(get(p, "processName")) && (Boolean) get(p, "enabled")) here.add(p); call(thread, "installContentProviders", app, here); step(here.size() + " providers"); }
        if (Win.id != null) Win.renderer(app); call(ins, "callApplicationOnCreate", app); step("application started");
        Object in = call(pm, "getLaunchIntentForPackage", name); String main = System.getenv("MAIN"); if (main == null) main = in == null ? null : (String) call(call(in, "getComponent"), "getClassName"); step("first screen " + main);
        App.la = la; App.app = app; Class<?> it = Class.forName("android.content.Intent"), cn = Class.forName("android.content.ComponentName"); Object intent = it.getConstructor(String.class).newInstance("android.intent.action.MAIN");
        it.getMethod("setComponent", cn).invoke(intent, cn.getConstructor(String.class, String.class).newInstance(name, main)); if (System.getenv("OPEN") != null) { String[] o = System.getenv("OPEN").split(" "); call(intent, "setAction", "android.intent.action.VIEW"); ((android.content.Intent) intent).setDataAndType(android.net.Uri.parse(o[1]), o[0]); } launch(intent);
    }
    
    static void tree(Object v, int in) throws Throwable { if (in > 14) return; System.out.println("                ".substring(0, in) + v.getClass().getSimpleName() + " " + call(v, "getWidth") + "x" + call(v, "getHeight") + " vis " + call(v, "getVisibility") + " alpha " + call(v, "getAlpha") + (fields(v))); if (v instanceof android.view.ViewGroup) for (int i = 0, n = (Integer) call(v, "getChildCount"); i < n; i++) tree(call(v, "getChildAt", i), in + 1); }
    static String fields(Object v) { try { return v instanceof android.widget.TextView ? " \"" + call(v, "getText") + "\"" : ""; } catch (Throwable t) { return ""; } }
    /** Draws single parts of the screen by themselves, to see which part comes out empty. */
    static void parts(Object act, int n) throws Throwable {
        Object v = ((android.app.Activity) act).getWindow().getDecorView(); int k = 0;
        while (v instanceof android.view.ViewGroup && k < 9) {
            Bitmap b = Bitmap.createBitmap(480, 800, Bitmap.Config.ARGB_8888); ((View) v).draw(new Canvas(b)); int[] px = new int[480 * 800]; Object bb = b; call(bb, "getPixels", px, 0, 480, 0, 0, 480, 800); HashSet<Integer> c = new HashSet<>(); for (int x : px) c.add(x);
            System.out.println("part " + n + "." + k + " " + v.getClass().getSimpleName() + ": " + c.size() + " colours, first " + Integer.toHexString(px[0]) + ", will not draw " + call(v, "willNotDraw") + ", layer " + call(v, "getLayerType") + ", anim " + call(v, "getAnimation") + ", transition alpha " + call(v, "getTransitionAlpha")); k++;
            Object next = null; for (int i = 0, m = (Integer) call(v, "getChildCount"); i < m; i++) { Object x = call(v, "getChildAt", i); if ((Integer) call(x, "getVisibility") == 0 && (Integer) call(x, "getHeight") > 0) next = next == null || (Integer) call(x, "getHeight") > (Integer) call(next, "getHeight") ? x : next; } v = next;
        }
    }
    static long trim() { return Stage.trim(); }
    static void quiet() throws Exception { System.load("/data/libbinder_shim.so"); for (String c : new String[] {"android.graphics.HardwareRenderer", "android.view.ThreadedRenderer"}) noGraphicsWarmup(Class.forName(c)); }
    static native int noGraphicsWarmup(Class<?> c);
    static boolean probed; static Object la; static Context app; static int shown; static final List<Object> open = new ArrayList<>();
    /** Opens a screen, as Android's activity service asks an app to do. */
    static void launch(Object intent) throws Throwable { launch(intent, null, null, -1); }
    static void launch(Object intent, IBinder to, String who, int code) throws Throwable {
        Object comp = call(intent, "getComponent"); String main = comp == null ? null : (String) call(comp, "getClassName"); Object info = null; for (Object x : (Object[]) get(pkg, "activities")) if (get(x, "name").equals(main)) info = x;
        if (info == null) { step("asked to open something outside the app: " + intent); return; }
        if (get(info, "targetActivity") != null) put(info, "name", get(info, "targetActivity"));
        Constructor<?> rc = Class.forName("android.app.ActivityThread$ActivityClientRecord").getDeclaredConstructor(); rc.setAccessible(true); Object r = rc.newInstance(); int fl = ((android.content.Intent) intent).getFlags(); for (Manager.Screen x : new ArrayList<>(Manager.stack)) if (x.act.getClass().getName().equals(get(info, "name")) && ((fl & 0x24000000) != 0 || (Integer) get(info, "launchMode") > 0)) { while (Manager.top() != x) Manager.finish(Manager.top().token, 0, null); call(x.act, "performNewIntent", intent); return; }
        List<Manager.Screen> gone = (fl & 0x8000) != 0 ? new ArrayList<>(Manager.stack) : new ArrayList<>(); for (String f : new String[] {"token", "assistToken", "shareableActivityToken"}) put(r, f, new Binder()); put(r, "intent", intent); put(r, "activityInfo", info); put(r, "packageInfo", la);
        Object cf = call(call(app, "getResources"), "getConfiguration"), cc = get(thread, "mConfigurationController"); call(cc, "setConfiguration", cf); call(cc, "setCompatConfiguration", cf); put(r, "createdConfig", cf); put(r, "overrideConfig", cf);
        Object act = call(thread, "performLaunchActivity", r, null); open.add(act); int n = ++shown; step("screen " + n + ": " + act.getClass().getName()); ((Map<Object, Object>) get(thread, "mActivities")).put(get(r, "token"), r); if ((Boolean) get(act, "mFinished")) { step("closed itself at once"); return; } call(act, "performStart", "start"); call(act, "onPostCreate", (Object) null); Manager.opened(r, (android.app.Activity) act, (IBinder) get(r, "token"), to, who, code); call(act, "performResume", false, "resume");
        new Win((android.app.Activity) act); step("in a window"); if (!probed && System.getenv("PROBE") != null && (probed = true)) Manager.hd.postDelayed(() -> Manager.run(() -> Probe.go((android.app.Activity) act)), 700); for (Manager.Screen x : gone) Manager.finish(x.token, 0, null);
        new Handler(Looper.getMainLooper()).postDelayed(() -> { try { if (System.getenv("PICTURE") != null) picture((android.app.Activity) act, "/out/app" + n + ".png"); if (System.getenv("TREE") != null) { parts(act, n); tree(((android.app.Activity) act).getWindow().getDecorView(), 0); }
            if (System.getenv("TRIM") != null && n == shown) new Thread(() -> { try { Object vm = call(Class.forName("dalvik.system.VMRuntime"), "getRuntime"); call(thread, "handleTrimMemory", 80); System.gc(); System.runFinalization(); System.gc(); call(vm, "trimHeap"); step("let go of " + trim() / 1024 + " MB, Java heap " + (Runtime.getRuntime().totalMemory() - Runtime.getRuntime().freeMemory()) / 1048576 + " MB in use"); } catch (Throwable t) { t.printStackTrace(System.out); } }).start(); } catch (Throwable t) { t.printStackTrace(System.out); } }, Win.env("TRIMAT", 3000));
    }
    static void picture(android.app.Activity act, String f) throws Exception {
        View d = act.getWindow().getDecorView(); Bitmap b = Bitmap.createBitmap(Win.last.w, Win.last.h, Bitmap.Config.ARGB_8888); d.draw(new Canvas(b));
        try (OutputStream o = new FileOutputStream(f)) { b.compress(Bitmap.CompressFormat.PNG, 90, o); } step("picture written");
    }
}
