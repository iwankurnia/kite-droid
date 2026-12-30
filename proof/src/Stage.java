import android.content.Context; import android.graphics.*; import android.os.*; import android.view.View; import java.io.*; import java.lang.reflect.*;
/** Starts DemoActivity on Android's own framework, in one process, and draws its window into a picture. */
public class Stage {
    static long t0 = System.nanoTime();
    static void step(String s) { System.out.println((System.nanoTime() - t0) / 1000000 + " ms  " + s); System.out.flush(); }
    public static void main(String[] a) throws Throwable {
        try { run(a); } catch (Throwable t) { while (t instanceof InvocationTargetException) t = t.getCause(); t.printStackTrace(System.out); System.out.println("asked: " + Services.calls); System.out.flush(); Runtime.getRuntime().halt(1); }
    }
    static Context context; static Object keep; static Object[] keep() { return (Object[]) keep; }
    static native long trim();
    static void set(Object o, String f, Object v) throws Exception { o.getClass().getField(f).set(o, v); }
    static void run(String[] a) throws Throwable {
        App.quiet(); Services.install(); step("services");
        Class<?> sh = Class.forName("com.android.internal.os.ApplicationSharedMemory"); sh.getMethod("setInstance", sh).invoke(null, sh.getMethod("create").invoke(null)); Looper.prepareMainLooper(); if (System.getenv("BENCH") != null) { String d = System.getenv("BENCH"); Class.forName("Bench", true, new dalvik.system.PathClassLoader("/hello.zip", d, Context.class.getClassLoader())).getMethod("go", String.class).invoke(null, d); Runtime.getRuntime().halt(0); } if (Win.GPU) Gl.layers();
        Class<?> at = Class.forName("android.app.ActivityThread"); Object th = at.getMethod("systemMain").invoke(null); step("ActivityThread");
        Context c = (Context) at.getMethod("getSystemContext").invoke(th); step("context of " + c.getPackageName());
        context = c; Win.configure(c);
        if (a.length > 0 && a[0].equals("context")) { step("READY"); Looper.loop(); }
        try { Class.forName("android.graphics.Typeface").getMethod("loadPreinstalledSystemFontMap").invoke(null); step("fonts"); } catch (NoSuchMethodException e) { step("fonts load by themselves"); }
        Class<?> in = Class.forName("android.app.Instrumentation"), it = Class.forName("android.content.Intent"), ai = Class.forName("android.content.pm.ActivityInfo"), app = Class.forName("android.app.Application");
        Object info = ai.getConstructor().newInstance(), ap = Class.forName("android.content.pm.ApplicationInfo").getConstructor().newInstance(); set(ap, "sourceDir", "/hello.zip"); set(ap, "publicSourceDir", "/hello.zip"); ((android.content.pm.ApplicationInfo) c.getApplicationInfo()).sourceDir = "/hello.zip"; if (System.getenv("WEB") != null) { File d = new File("/data/user/0/demo"); d.mkdirs(); Object la = App.get(c, "mPackageInfo"); for (String f : new String[] {"mDataDirFile", "mCredentialProtectedDataDirFile", "mDeviceProtectedDataDirFile"}) App.put(la, f, d); App.put(la, "mDataDir", d.getPath()); } 
        set(info, "packageName", "org.kiteos.demo"); set(info, "name", "DemoActivity"); set(info, "applicationInfo", ap); set(ap, "packageName", "org.kiteos.demo"); set(ap, "targetSdkVersion", 37);
        Object ins = in.getConstructor().newInstance(), intent = it.getConstructor().newInstance(), application = in.getMethod("newApplication", Class.class, Context.class).invoke(null, app, c);
        Class<?> cn = Class.forName("android.content.ComponentName"); it.getMethod("setComponent", cn).invoke(intent, cn.getConstructor(String.class, String.class).newInstance("org.kiteos.demo", "DemoActivity"));
        Object act = null;
        for (Method m : in.getMethods()) if (m.getName().equals("newActivity") && m.getParameterTypes()[0] == Class.class)
            act = m.invoke(ins, Class.forName(System.getenv("SCREEN") == null || System.getenv("SCREEN").isEmpty() ? "DemoActivity" : System.getenv("SCREEN")), c, new Binder(), application, intent, info, "Demo", null, null, null);
        step("activity made"); ((Context) act).setTheme(0x01030237);                              // Theme.Material.Light
        in.getMethod("callActivityOnCreate", Class.forName("android.app.Activity"), Bundle.class).invoke(ins, act, (Object) null); step("onCreate done");
        if (Win.id != null) { App.call(act, "onPostCreate", (Object) null); new Win((android.app.Activity) act); step("READY"); keep = act; Looper.loop(); }
        View d = ((android.app.Activity) act).getWindow().getDecorView(); int w = 480, h = 800;
        d.measure(1 << 30 | w, 1 << 30 | h); d.layout(0, 0, w, h); step("laid out");
        Bitmap b = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888); d.draw(new Canvas(b)); step("drawn");
        try (OutputStream o = new FileOutputStream("/out/demo.png")) { b.compress(Bitmap.CompressFormat.PNG, 90, o); }
        System.out.println("asked: " + Services.calls); keep = new Object[] {act, b}; System.gc();
        final View dv = d; final Bitmap bm = b; final Handler hd = new Handler(Looper.getMainLooper());
        hd.postDelayed(() -> { try {
            if (Boolean.getBoolean("trim") || System.getenv("TRIM") != null) { System.load("/data/libbinder_shim.so"); System.gc(); System.runFinalization(); Object vm = Class.forName("dalvik.system.VMRuntime").getMethod("getRuntime").invoke(null); vm.getClass().getMethod("trimHeap").invoke(vm); step("let go of " + trim() / 1024 + " MB"); }
            for (int i = 0; i < 3; i++) { ((DemoActivity) keep()[0]).button.performClick(); dv.measure(1 << 30 | 480, 1 << 30 | 800); dv.layout(0, 0, 480, 800); dv.draw(new Canvas(bm)); }
            try (OutputStream o = new FileOutputStream("/out/demo2" + (System.getenv("TAG") == null ? "" : System.getenv("TAG")) + ".png")) { bm.compress(Bitmap.CompressFormat.PNG, 90, o); }
            step("used again");
            if (System.getenv("NOTE") != null) { hd.postDelayed(() -> { try { Notes.post((Context) keep()[0], 1, "Android 17 test app", "Sent from the background, 10 seconds after the window was last used"); } catch (Throwable t) { while (t.getCause() != null) t = t.getCause(); t.printStackTrace(System.out); } step("READY"); }, 10000); System.gc(); trim(); step("in the background"); } else step("READY");
        } catch (Throwable t) { t.printStackTrace(System.out); } }, 1200);
        Looper.loop();
    }
}
