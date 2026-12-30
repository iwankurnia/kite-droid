import android.content.Context; import android.content.pm.*; import java.lang.reflect.*;
/** Android's web component, offered to apps. In this proof pages are drawn in the app's own process. */
public class Web {
    static final String APK = "/system/product/app/webview/webview.apk"; static PackageInfo info;
    static class Alone { public boolean isMultiProcessEnabled() { return false; } }
    static PackageInfo info(Context c) throws Throwable {
        if (info != null) return info; info = (PackageInfo) App.call(c.getPackageManager(), "getPackageArchiveInfo", APK, 0x80 | 0x40 | 0x8000000 | 0x400 | 0x4 | 0x2000); ApplicationInfo a = info.applicationInfo; a.sourceDir = a.publicSourceDir = APK; a.nativeLibraryDir = APK + "!/lib/x86_64"; App.put(a, "primaryCpuAbi", "x86_64"); App.put(a, "nativeLibraryRootDir", a.nativeLibraryDir); a.dataDir = "/data/user/0/" + info.packageName; a.uid = 10101; a.enabled = true; a.flags |= 1 | 1 << 23; info.lastUpdateTime = info.firstInstallTime = 1;
        Class<?> u = Class.forName("sun.misc.Unsafe"); Field t = u.getDeclaredField("theUnsafe"); t.setAccessible(true); Object un = t.get(null); Method get = u.getMethod("getLong", long.class), set = u.getMethod("putLong", long.class, long.class); Field at = Class.forName("java.lang.reflect.Executable").getDeclaredField("artMethod"); at.setAccessible(true);
        long from = at.getLong(Alone.class.getMethod("isMultiProcessEnabled")), to = at.getLong(Class.forName("android.webkit.WebViewDelegate").getMethod("isMultiProcessEnabled")); new Alone().isMultiProcessEnabled();
        for (int i = 16; i < 32; i += 8) set.invoke(un, to + i, (long) (Long) get.invoke(un, from + i));   // code only: the name stays its own
        return info;
    }
    static Object answer(Method m, Object[] a, Context c) throws Exception { try {
        if (m.getName().equals("getCurrentWebViewPackage")) return info(c); if (m.getName().equals("getCurrentWebViewPackageName")) return info(c).packageName;
        if (m.getName().equals("waitForAndGetProvider")) return m.getReturnType().getConstructor(PackageInfo.class, int.class).newInstance(info(c), 0);
        return null; } catch (Throwable t) { while (t instanceof InvocationTargetException) t = t.getCause(); throw new Exception(t); } }
}
