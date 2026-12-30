import android.content.*; import android.content.pm.ProviderInfo; import android.database.*; import android.net.Uri; import android.os.*; import android.provider.DocumentsContract; import android.provider.DocumentsProvider; import java.io.*; import java.util.*; import org.json.*;
/** The files and folders the person picked, the way Android's own Files app offers them. An address is a random key, never a path; everything below it is done by the door. */
public class Docs extends DocumentsProvider {
    static final String AUTHORITY = "org.kiteos.files"; static Docs self; static final String[] COLUMNS = {"document_id", "_display_name", "mime_type", "_size", "last_modified", "flags"};
    static ProviderInfo info() { ProviderInfo i = new ProviderInfo(); i.authority = AUTHORITY; i.name = "Docs"; i.packageName = "org.kiteos"; i.exported = true; i.enabled = true; i.grantUriPermissions = true; i.readPermission = i.writePermission = "android.permission.MANAGE_DOCUMENTS"; i.applicationInfo = (android.content.pm.ApplicationInfo) App.ai; return i; }
    static synchronized Object holder(Context c) throws Throwable {
        ProviderInfo i = info(); if (self == null) { Docs d = new Docs(); d.attachInfo(c, i); self = d; }
        Object h = Class.forName("android.app.ContentProviderHolder").getConstructor(ProviderInfo.class).newInstance(i); App.put(h, "provider", App.call(self, "getIContentProvider")); App.put(h, "noReleaseNeeded", true); return h;
    }
    static Uri uri(JSONObject f, boolean folder) { String id = id(f); return folder ? DocumentsContract.buildTreeDocumentUri(AUTHORITY, id) : DocumentsContract.buildDocumentUri(AUTHORITY, id); }
    static String id(JSONObject f) { String r = f.optString("rel"); return f.optString("key") + (r.isEmpty() ? "" : "/" + r); }
    static JSONObject ask(String what, String id, Object... more) throws FileNotFoundException { int i = id.indexOf('/'); JSONObject q = Door.q(more); try { q.put("do", what).put("key", i < 0 ? id : id.substring(0, i)).put("rel", i < 0 ? "" : id.substring(i + 1)); } catch (JSONException e) { throw new IllegalArgumentException(e); } return q; }
    static JSONObject told(JSONObject q) throws FileNotFoundException { JSONObject a = Door.tell(q); if (!a.optBoolean("ok")) throw new FileNotFoundException(a.optString("why")); return a; }
    static void row(MatrixCursor c, JSONObject f) {
        boolean d = f.optBoolean("dir"); String rel = f.optString("rel"), m = d ? "vnd.android.document/directory" : f.optString("mime"); int fl = d ? 0x8 : 0x2; if (!rel.isEmpty()) fl |= 0x4 | 0x40;       // folders: new files; files: writing; below a folder also delete and rename
        MatrixCursor.RowBuilder r = c.newRow(); for (String n : c.getColumnNames()) r.add(n.equals("document_id") ? id(f) : n.equals("_display_name") ? f.optString("name") : n.equals("mime_type") ? m : n.equals("_size") ? (Object) f.optLong("size") : n.equals("last_modified") ? (Object) f.optLong("time") : n.equals("flags") ? (Object) fl : null);
    }
    public boolean onCreate() { return true; }
    public Cursor queryRoots(String[] p) { return new MatrixCursor(p == null ? new String[] {"root_id"} : p); }
    public Cursor queryDocument(String id, String[] p) throws FileNotFoundException { MatrixCursor c = new MatrixCursor(p == null ? COLUMNS : p); row(c, told(ask("about", id)).optJSONObject("file")); return c; }
    public Cursor queryChildDocuments(String id, String[] p, String sort) throws FileNotFoundException { MatrixCursor c = new MatrixCursor(p == null ? COLUMNS : p); JSONArray l = told(ask("list", id)).optJSONArray("files"); for (int i = 0; l != null && i < l.length(); i++) row(c, l.optJSONObject(i)); return c; }
    public ParcelFileDescriptor openDocument(String id, String mode, CancellationSignal s) throws FileNotFoundException {
        Object[] r = Door.now(ask("open", id, "mode", mode)); JSONObject a = (JSONObject) r[0]; if (!a.optBoolean("ok")) throw new FileNotFoundException(a.optString("why")); FileDescriptor f = ((FileDescriptor[]) r[1])[0];
        try { ParcelFileDescriptor p = ParcelFileDescriptor.dup(f); android.system.Os.close(f); return p; } catch (Exception e) { throw new FileNotFoundException(e.toString()); }
    }
    @Override public boolean isChildDocument(String up, String id) { return id.equals(up) || id.startsWith(up + "/"); }
    @Override public String createDocument(String up, String mime, String name) throws FileNotFoundException { boolean d = "vnd.android.document/directory".equals(mime); String x = d || mime == null || name.lastIndexOf('.') > 0 ? null : android.webkit.MimeTypeMap.getSingleton().getExtensionFromMimeType(mime); return id(told(ask("make", up, "name", x == null ? name : name + "." + x, "dir", d)).optJSONObject("file")); }
    @Override public String renameDocument(String id, String name) throws FileNotFoundException { return id(told(ask("rename", id, "name", name)).optJSONObject("file")); }
    @Override public void deleteDocument(String id) throws FileNotFoundException { told(ask("delete", id)); }
    public void removeDocument(String id, String up) throws FileNotFoundException { deleteDocument(id); }
    /* An address the app may keep after a restart: the door remembers it. */
    static final Map<Uri, Integer> kept = new LinkedHashMap<>(); static boolean read;
    static String key(Uri u) { String id = "tree".equals(u.getPathSegments().get(0)) ? DocumentsContract.getTreeDocumentId(u) : DocumentsContract.getDocumentId(u); int i = id.indexOf('/'); return i < 0 ? id : id.substring(0, i); }
    static SharedPreferences notes() { return App.app.getSharedPreferences("kite-picked", 0); }
    static synchronized Object grants(java.lang.reflect.Method m, Object[] a) throws Exception {
        String n = m.getName(); if (!read) { read = true; Set<String> there = new HashSet<>(); JSONArray l = Door.tell(Door.q("do", "kept")).optJSONArray("keys"); for (int i = 0; l != null && i < l.length(); i++) there.add(l.optString(i)); for (Map.Entry<String, ?> e : notes().getAll().entrySet()) { Uri u = Uri.parse(e.getKey()); if (there.contains(key(u))) kept.put(u, (Integer) e.getValue()); } }
        if (n.equals("takePersistableUriPermission")) { Uri u = (Uri) a[0]; if (!AUTHORITY.equals(u.getAuthority())) return Manager.NO; if (!Door.tell(Door.q("do", "keep", "key", key(u))).optBoolean("ok")) throw new SecurityException("not picked: " + u); int f = kept.getOrDefault(u, 0) | (Integer) a[1] & 3; kept.put(u, f); notes().edit().putInt(u.toString(), f).commit(); return null; }
        if (n.equals("releasePersistableUriPermission")) { Uri u = (Uri) a[0]; Integer f = kept.get(u); if (f == null) return null; int left = f & ~(Integer) a[1]; if (left == 0) { kept.remove(u); notes().edit().remove(u.toString()).commit(); boolean other = false; for (Uri x : kept.keySet()) other |= key(x).equals(key(u)); if (!other) Door.tell(Door.q("do", "keep", "key", key(u), "off", true)); } else { kept.put(u, left); notes().edit().putInt(u.toString(), left).commit(); } return null; }
        if (n.equals("getUriPermissions")) { List<Object> l = new ArrayList<>(); java.lang.reflect.Constructor<?> k = Class.forName("android.content.UriPermission").getDeclaredConstructors()[0]; k.setAccessible(true); for (Map.Entry<Uri, Integer> e : kept.entrySet()) l.add(k.newInstance(e.getKey(), e.getValue(), System.currentTimeMillis())); return Packages.slice(m.getReturnType(), l); }
        return Manager.NO;
    }
}
