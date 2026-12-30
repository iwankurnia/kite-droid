import android.content.*; import android.content.pm.*; import android.content.res.*; import java.lang.reflect.*; import java.util.*;
/** What Android's package service knows about the one installed app, read from the app's own manifest: which screen, service, receiver or provider answers which request. */
public class Packages {
    static final Map<String, List<Object[]>> filters = new HashMap<>(); static final String NS = "http://schemas.android.com/apk/res/android";
    static void read(String apk) throws Throwable {
        AssetManager am = (AssetManager) AssetManager.class.getConstructor().newInstance(); int cookie = (Integer) App.call(am, "addAssetPath", apk); XmlResourceParser x = am.openXmlResourceParser(cookie, "AndroidManifest.xml"); Resources res = new Resources(am, new android.util.DisplayMetrics(), new Configuration());
        String part = null, name = null; IntentFilter f = null; int t; while ((t = x.next()) != 1) {
            String g = x.getName(); if (t == 2) {
                if (g.matches("activity|activity-alias|service|receiver|provider")) { part = g.startsWith("activity") ? "activities" : g.equals("service") ? "services" : g + "s"; name = at(x, "name", res); if (name.startsWith(".")) name = App.name + name; else if (name.indexOf('.') < 0) name = App.name + "." + name; }
                else if (g.equals("intent-filter") && part != null) f = new IntentFilter(); else if (f != null && g.equals("action")) f.addAction(at(x, "name", res)); else if (f != null && g.equals("category")) f.addCategory(at(x, "name", res));
                else if (f != null && g.equals("data")) { String s = at(x, "scheme", res), h = at(x, "host", res), m = at(x, "mimeType", res), p = at(x, "port", res); if (s != null) f.addDataScheme(s); if (h != null) f.addDataAuthority(h, p); if (m != null) try { f.addDataType(m); } catch (Exception e) { }
                    for (String[] q : new String[][] {{"path", "0"}, {"pathPrefix", "1"}, {"pathPattern", "2"}}) { String v = at(x, q[0], res); if (v != null) f.addDataPath(v, Integer.parseInt(q[1])); } }
            } else if (t == 3) { if (g.equals("intent-filter") && f != null) { filters.computeIfAbsent(part, k -> new ArrayList<>()).add(new Object[] {name, f}); f = null; } else if (g.matches("activity|activity-alias|service|receiver|provider")) part = null; }
        }
    }
    static String at(XmlResourceParser x, String n, Resources r) { int id = x.getAttributeResourceValue(NS, n, 0); if (id != 0) try { return r.getString(id); } catch (Exception e) { return null; } return x.getAttributeValue(NS, n); }
    static Object part(String list, String name) throws Exception { Object[] l = (Object[]) App.get(App.pkg, list); if (l != null) for (Object x : l) if (App.get(x, "name").equals(name)) return x; return null; }
    /** Every part of the app that fits an intent. */
    static List<ResolveInfo> query(String list, Intent in) throws Exception {
        List<ResolveInfo> r = new ArrayList<>(); ComponentName c = in.getComponent(); if (c == null && in.getSelector() != null) in = in.getSelector(); if (c == null && in.getPackage() != null && !in.getPackage().equals(App.name) || c != null && !c.getPackageName().equals(App.name)) return r;
        if (c != null) { Object p = part(list, c.getClassName()); if (p != null) r.add(info(list, p, null)); return r; }
        List<Object[]> fs = filters.get(list); if (fs != null) for (Object[] x : fs) if (((IntentFilter) x[1]).match(in.getAction(), in.getType(), in.getScheme(), in.getData(), in.getCategories(), "kite") >= 0) { Object p = part(list, (String) x[0]); if (p != null && (Boolean) App.get(p, "enabled")) r.add(info(list, p, (IntentFilter) x[1])); } return r;
    }
    static ResolveInfo info(String list, Object p, IntentFilter f) { ResolveInfo i = new ResolveInfo(); if (list.equals("services")) i.serviceInfo = (ServiceInfo) p; else if (list.equals("providers")) i.providerInfo = (ProviderInfo) p; else i.activityInfo = (ActivityInfo) p; i.filter = f == null ? new IntentFilter() : f; i.match = 0x100000; i.isDefault = true; i.resolvePackageName = App.name; return i; }
    static Object slice(Class<?> t, List<?> l) throws Exception { return t == List.class ? l : t.getConstructor(List.class).newInstance(l); }
    static Object answer(Method m, Object[] a) throws Exception {
        String n = m.getName(); Class<?> t = m.getReturnType(); Intent in = null; if (a != null) for (Object x : a) if (x instanceof Intent) in = (Intent) x;
        if (in != null) {
            String list = n.contains("Service") ? "services" : n.contains("Receiver") ? "receivers" : n.contains("Provider") ? "providers" : "activities"; List<ResolveInfo> l = query(list, in); if (list.equals("activities") && Outside.ours(in)) l.add(0, Outside.info()); if (list.equals("providers") && "android.content.action.DOCUMENTS_PROVIDER".equals(in.getAction())) { ResolveInfo d = new ResolveInfo(); d.providerInfo = Docs.info(); l.add(d); }
            if (t == ResolveInfo.class) return l.isEmpty() ? null : l.get(0); if (n.startsWith("queryIntent")) return slice(t, l);
        }
        if (n.equals("resolveContentProvider")) { if (Docs.AUTHORITY.equals(a[0])) return Docs.info(); if ("media".equals(a[0]) && Door.there()) return Shelf.info(); Object[] l = (Object[]) App.get(App.pkg, "providers"); if (l != null) for (Object p : l) if (Arrays.asList(((ProviderInfo) p).authority.split(";")).contains(a[0])) return p; return null; }
        if (n.equals("getInstalledPackages")) return slice(t, Collections.singletonList(App.pkg)); if (n.equals("getInstalledApplications")) return slice(t, Collections.singletonList(App.ai));
        if (n.equals("getNameForUid")) return App.name; if (n.equals("getInstallSourceInfo")) return null; if (n.equals("getTargetSdkVersion")) return ((ApplicationInfo) App.ai).targetSdkVersion;
        return null;
    }
}
