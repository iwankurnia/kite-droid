import java.lang.reflect.*; import java.util.*;
/** What a stand-in service answers. */
public class Answers {
    static int sessions;
    static Object of(String k, Method m, Object[] a) throws Exception {
        if (k.equals("IDisplayManager.getDisplayInfo")) {
            Screens sc = a != null && a.length > 0 ? Screens.shown.get(a[0]) : null; Object i = m.getReturnType().getConstructor().newInstance(); String[] n = {"logicalWidth", "appWidth", "smallestNominalAppWidth", "logicalHeight", "appHeight", "largestNominalAppHeight", "logicalDensityDpi", "smallestNominalAppHeight", "largestNominalAppWidth"}; int DW = sc == null ? Win.W : sc.vw, DH = sc == null ? Win.H : sc.vh; int[] v = {DW, DW, DW, DH, DH, DH, sc == null ? Win.DPI : sc.dpi, DH, DW};
            for (int x = 0; x < n.length; x++) i.getClass().getField(n[x]).setInt(i, v[x]);
            Object mode = null; for (Constructor<?> q : Class.forName("android.view.Display$Mode").getDeclaredConstructors()) if (Arrays.equals(q.getParameterTypes(), new Class<?>[] {int.class, int.class, int.class, float.class})) { q.setAccessible(true); mode = q.newInstance(1, DW, DH, 60f); }
            Object list = Array.newInstance(mode.getClass(), 1); Array.set(list, 0, mode); i.getClass().getField("supportedModes").set(i, list); i.getClass().getField("modeId").setInt(i, 1); i.getClass().getField("defaultModeId").setInt(i, 1); i.getClass().getField("renderFrameRate").setFloat(i, 60f); i.getClass().getField("presentationDeadlineNanos").setLong(i, 5000000);
            i.getClass().getField("uniqueId").set(i, "proof"); i.getClass().getField("name").set(i, "proof"); if (sc != null) { i.getClass().getField("displayId").setInt(i, sc.id); i.getClass().getField("type").setInt(i, 5); i.getClass().getField("uniqueId").set(i, "share:" + sc.id); i.getClass().getField("name").set(i, sc.name); } return i;
        }
        if (k.matches("IMediaMetricsManager.get\\w+SessionId")) return "kite" + (++sessions);
        if (k.startsWith("IDisplayManager.") && m.getName().contains("irtualDisplay")) { Object r = Screens.answer(m, a); if (r != Manager.NO) return r; }
        if (k.equals("IDisplayManager.getDisplayIds")) return new int[] {0};
        if (k.startsWith("INotificationManager.enqueueNotification")) Notes.received(a);
        if (k.equals("INotificationManager.areNotificationsEnabled")) return true;
        if (k.equals("IPermissionManager.getPermissionRequestState") && Door.there()) { Integer y = Outside.check(a); return y == null || y == 0 ? 0 : 1; }
        if (m.getName().matches("check(Uid)?Permission.*")) { Integer y = Outside.check(a); if (y != null) return y; }
        if (App.pkg != null && k.startsWith("IUriGrantsManager.") && Door.there()) { Object r = Docs.grants(m, a); if (r != Manager.NO) return r; }
        if (App.pkg != null && k.matches("IActivity(Task)?(Manager|ClientController)\\..*")) { Object r = Manager.answer(k, m, a); if (r != Manager.NO) return r; }
        if (App.pkg != null && k.startsWith("IAlarmManager.")) { Object r = Manager.alarm(m, a); if (r != Manager.NO) return r; }
        if (k.equals("IActivityManager.getContentProvider") && Door.there() && Arrays.asList(a).contains("media")) try { return Shelf.holder(App.app); } catch (Throwable t) { throw new Exception(t); }
        if (k.equals("IActivityManager.getContentProvider") && Arrays.asList(a).contains(Docs.AUTHORITY)) try { return Docs.holder(App.app); } catch (Throwable t) { throw new Exception(t); }
        if (k.startsWith("IWindowSession.") && m.getName().matches("addToDisplay.*|relayout.*|remove")) { int r = Win.session(m.getName(), a); return m.getReturnType() == int.class ? (Object) r : null; }
        if (k.equals("INotificationManager.enqueueTextToast")) { for (Object x : a) if (x instanceof CharSequence) System.out.println("toast: " + x); return m.getReturnType() == boolean.class ? (Object) true : null; }
        if (k.startsWith("IClipboard.")) {
            if (k.endsWith(".setPrimaryClip")) clip = a[0]; if (k.endsWith(".clearPrimaryClip")) clip = null; if (k.endsWith(".getPrimaryClip")) return clip; if (k.endsWith(".hasPrimaryClip") || k.endsWith(".hasClipboardText")) return clip != null;
            if (k.endsWith(".getPrimaryClipDescription")) return clip == null ? null : App.get(clip, "mClipDescription");
        }
        if (k.matches("ILocaleManager.get.*Locales")) return Class.forName("android.os.LocaleList").getMethod(k.contains("System") ? "getDefault" : "getEmptyLocaleList").invoke(null);
        if (k.matches("IUserManager.isUser(Unlocked|UnlockingOrUnlocked|Running|Foreground|Visible)")) return true;
        if (k.equals("IInputManager.getInputDeviceIds")) return new int[] {-1};
        if (k.equals("IInputManager.getInputDevice")) {
            Class<?> b = Class.forName("android.view.InputDevice$Builder"), kc = Class.forName("android.view.KeyCharacterMap"); Object o = b.getConstructor().newInstance();
            b.getMethod("setId", int.class).invoke(o, -1); b.getMethod("setName", String.class).invoke(o, "KiteOS keyboard"); b.getMethod("setDescriptor", String.class).invoke(o, "kiteos"); b.getMethod("setKeyCharacterMap", kc).invoke(o, fullKeyboard(kc)); return b.getMethod("build").invoke(o);
        }
        if (k.equals("IStorageManager.getVolumeList")) {
            Class<?> v = Class.forName("android.os.storage.StorageVolume"); Constructor<?> c = null; for (Constructor<?> x : v.getDeclaredConstructors()) if (c == null || x.getParameterTypes().length > c.getParameterTypes().length) c = x;
            c.setAccessible(true); Class<?>[] t = c.getParameterTypes(); Object[] p = new Object[t.length]; int str = 0, bool = 0; java.io.File f = new java.io.File("/data/media/0"); f.mkdirs();
            for (int i = 0; i < t.length; i++) p[i] = t[i] == String.class ? new String[] {"emulated;0", "Internal storage", null, "mounted"}[str++] : t[i] == java.io.File.class ? f : t[i] == boolean.class ? (Object) (bool == 0 | bool++ == 2) : t[i] == long.class ? 0L : t[i] == int.class ? 0 : t[i].getName().endsWith("UserHandle") ? t[i].getMethod("of", int.class).invoke(null, 0) : null;
            Object r = Array.newInstance(v, 1); Array.set(r, 0, c.newInstance(p)); return r;
        }
        if (k.startsWith("IAutoFillManager.") && a != null) for (Object x : a) if (x != null && x.getClass().getName().contains("ResultReceiver")) try { Class.forName("com.android.internal.os.IResultReceiver").getMethod("send", int.class, android.os.Bundle.class).invoke(x, 0, null); } catch (Exception e) { System.out.println("autofill: " + e); }
        if (k.matches("IAudioService.(request|abandon)AudioFocus.*")) return m.getReturnType() == int.class ? (Object) 1 : empty(m.getReturnType()); if (k.matches("IAudioService.get(Last|Device)?.*MaxVolume.*")) return m.getReturnType() == int.class ? (Object) 15 : empty(m.getReturnType()); if (k.matches("IAudioService.get.*StreamVolume")) return 10; if (k.equals("IAudioService.getRingerModeExternal") || k.equals("IAudioService.getRingerModeInternal")) return 2;
        if (k.equals("IPackageManager.hasSystemFeature") && "android.software.webview".equals(a[0])) return true;
        if (k.startsWith("ICameraService.")) { Object r = Cam.service(m, a); if (r != Manager.NO) return r; }
        if (k.equals("IPackageManager.hasSystemFeature") && String.valueOf(a[0]).matches("android\\.hardware\\.camera(\\.any|\\.front)?")) return Door.there();
        if (k.startsWith("IThermalService.") && m.getReturnType() == boolean.class) return true;
        if (k.startsWith("IWebViewUpdateService.")) { Object o = Web.answer(m, a, App.app != null ? App.app : Stage.context); if (o != null) return o; }
        if (k.startsWith("IPackageManager.") && Web.info != null && a != null && a.length > 0 && Web.info.packageName.equals(a[0])) { if (m.getName().equals("getPackageInfo")) return Web.info; if (m.getName().equals("getApplicationInfo")) return Web.info.applicationInfo; }
        if (k.startsWith("IConnectivityManager.")) try { Object o = Net.answer(m, a); if (o != null) return o; } catch (Throwable t) { throw new Exception(t); }
        if (k.startsWith("IPackageManager.")) { Object o = packages(m, a); if (o != null) return o; }
        return empty(m.getReturnType());
    }
    static Object clip;
    /** A map without letters (KiteOS sends text itself) that says it is a full keyboard, so Backspace, Delete and arrows work. */
    static Object fullKeyboard(Class<?> kc) throws Exception {
        Class<?> pc = Class.forName("android.os.Parcel"); Object make = kc.getField("CREATOR").get(null); Method read = make.getClass().getMethod("createFromParcel", pc); read.setAccessible(true);
        for (int gap = 1; gap < 4; gap++) {                                                       // device, present, an empty name, full keyboard, then no keys
            java.nio.ByteBuffer b = java.nio.ByteBuffer.allocate(80).order(java.nio.ByteOrder.LITTLE_ENDIAN).putInt(-1).putInt(1); b.putInt(8 + gap * 4, 4); Object q = pc.getMethod("obtain").invoke(null);
            pc.getMethod("unmarshall", byte[].class, int.class, int.class).invoke(q, b.array(), 0, 80); pc.getMethod("setDataPosition", int.class).invoke(q, 0);
            try { Object m = read.invoke(make, q); if ((Integer) kc.getMethod("getKeyboardType").invoke(m) == 4) return m; } catch (InvocationTargetException e) { }
        }
        System.out.println("keyboard type not set"); return kc.getMethod("obtainEmptyMap", int.class).invoke(null, -1);
    }
    /** What Android's package service knows about the one installed app. */
    static Object packages(Method m, Object[] a) throws Exception {
        if (App.pkg == null || a == null || a.length == 0) return null; String n = m.getName(), first = a[0] instanceof String ? (String) a[0] : a[0] == null ? "" : a[0].toString(); boolean own = App.name.equals(first);
        if (n.equals("getInstallSourceInfo") && own) { Constructor<?> c = m.getReturnType().getDeclaredConstructors()[0]; for (Constructor<?> x : m.getReturnType().getDeclaredConstructors()) if (x.getParameterTypes().length > c.getParameterTypes().length) c = x; c.setAccessible(true); Class<?>[] t = c.getParameterTypes(); Object[] v = new Object[t.length]; for (int i = 0; i < t.length; i++) if (t[i] == int.class) v[i] = 0; return c.newInstance(v); }
        if (n.equals("getPackageInfo") && own) return App.pkg; if (n.equals("getApplicationInfo") && own) return App.ai; if (n.equals("getPackageUid") && own) return 10100; if (n.equals("isPackageAvailable")) return own;
        if (n.equals("getPackagesForUid")) return new String[] {App.name}; if (n.equals("getApplicationEnabledSetting") || n.equals("getComponentEnabledSetting")) return 0;
        String list = n.equals("getActivityInfo") ? "activities" : n.equals("getServiceInfo") ? "services" : n.equals("getReceiverInfo") ? "receivers" : n.equals("getProviderInfo") ? "providers" : null;
        Object q = Packages.answer(m, a); if (q != null) return q;
        if (list != null) { Object[] l = (Object[]) App.get(App.pkg, list); if (l != null) for (Object x : l) if (((android.content.ComponentName) a[0]).getClassName().equals(App.get(x, "name"))) return x; }
        return null;
    }
    static Object empty(Class<?> r) {
        if (r == boolean.class) return false; if (r == int.class) return 0; if (r == long.class) return 0L; if (r == float.class) return 1f; if (r == double.class) return 0d;
        if (r == byte.class) return (byte) 0; if (r == char.class) return (char) 0; if (r == short.class) return (short) 0;
        if (r == List.class) return new ArrayList<>(); if (r == Map.class) return new HashMap<>(); if (r.isArray()) return Array.newInstance(r.getComponentType(), 0);
        if (r.getSimpleName().matches("AudioRoutesInfo|WifiDisplayStatus")) try { return r.getConstructor().newInstance(); } catch (Exception e) { return null; }
        if (r.getName().endsWith("ParceledListSlice")) try { return r.getMethod("emptyList").invoke(null); } catch (Exception e) { return null; }
        if (r.isInterface() && android.os.IInterface.class.isAssignableFrom(r)) return Services.fake(r, new Services.Local()); return null;
    }
}
