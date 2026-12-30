import android.app.*; import android.content.*; import android.content.pm.*; import android.net.Uri; import android.os.*; import java.util.*; import org.json.*;
/** Screens an app opens that are not its own: choosing files, asking for a permission, sharing the screen. KiteOS shows its own windows and the answer comes back as Android gives it. */
public class Outside {
    static final Set<String> PICK = new HashSet<>(Arrays.asList(Intent.ACTION_OPEN_DOCUMENT, Intent.ACTION_GET_CONTENT, Intent.ACTION_CREATE_DOCUMENT, Intent.ACTION_OPEN_DOCUMENT_TREE, Intent.ACTION_PICK, "android.provider.action.PICK_IMAGES", "android.provider.action.PICK_IMAGES_DEVICE"));
    static final String ASK = "android.content.pm.action.REQUEST_PERMISSIONS";
    static Intent inner(Intent in) { while (in != null && Intent.ACTION_CHOOSER.equals(in.getAction())) in = in.getParcelableExtra(Intent.EXTRA_INTENT); return in; }
    static boolean ours(Intent in) {
        if (!Door.there() || (in = inner(in)) == null) return false; ComponentName c = in.getComponent(); if (c != null) return c.getPackageName().equals("org.kiteos") || c.getClassName().contains("MediaProjectionPermission"); if (App.name.equals(in.getPackage())) return false; String a = in.getAction(); if (a == null) return false;
        if (a.equals(Intent.ACTION_PICK)) { String t = in.getType(); Uri d = in.getData(); return t != null && t.matches("(image|video|audio)/.*") || t != null && t.startsWith("vnd.android.cursor.dir/") && t.matches(".*(image|video|audio)") || d != null && "media".equals(d.getAuthority()); } return PICK.contains(a) || a.equals(ASK);
    }
    /** What "which app can do this?" gets as an answer. */
    static ResolveInfo info() { ActivityInfo a = new ActivityInfo(); a.packageName = "org.kiteos"; a.name = "org.kiteos.Picker"; a.exported = a.enabled = true; a.applicationInfo = new ApplicationInfo((ApplicationInfo) App.ai); a.applicationInfo.packageName = "org.kiteos"; a.nonLocalizedLabel = "Files"; ResolveInfo r = new ResolveInfo(); r.activityInfo = a; r.filter = new IntentFilter(); r.match = 0x100000; r.isDefault = true; r.nonLocalizedLabel = "Files"; return r; }
    static void open(Intent asked, IBinder to, String who, int code) throws Throwable {
        final Intent in = inner(asked); String a = in.getAction(); Manager.Screen s = to == null ? null : Manager.screen(to); if (s != null) Manager.pause(s);
        if (ASK.equals(a)) { permissions(in, (r, d) -> back(to, who, code, r, d)); return; }
        if (in.getComponent() != null && in.getComponent().getClassName().contains("MediaProjection")) { Screens.ask((r, d) -> back(to, who, code, r, d)); return; }
        boolean folder = Intent.ACTION_OPEN_DOCUMENT_TREE.equals(a), save = Intent.ACTION_CREATE_DOCUMENT.equals(a); int max = in.getIntExtra("android.provider.extra.PICK_IMAGES_MAX", 0); boolean many = in.getBooleanExtra(Intent.EXTRA_ALLOW_MULTIPLE, false) || max > 1; JSONArray t = new JSONArray(); String[] m = in.getStringArrayExtra(Intent.EXTRA_MIME_TYPES);
        String type = in.getType(); if (type == null && in.getData() != null && in.getData().toString().contains("video")) type = "video/*"; if (type != null && type.startsWith("vnd.android.cursor.dir/")) type = type.substring(23) + "/*"; if (type == null && (a.startsWith("android.provider") || a.equals(Intent.ACTION_PICK))) { t.put("image/*"); if (a.startsWith("android.provider")) t.put("video/*"); } if (m != null) for (String x : m) t.put(x); else if (type != null) t.put(type);
        Door.ask(Door.q("do", "pick", "kind", folder ? "folder" : save ? "save" : "open", "many", many, "mimes", t, "name", String.valueOf(in.getStringExtra(Intent.EXTRA_TITLE) == null ? "" : in.getStringExtra(Intent.EXTRA_TITLE))), (r, f) -> {
            JSONArray l = r.optJSONArray("files"); if (!r.optBoolean("ok") || l == null || l.length() == 0) { App.step("picker: " + r.optString("why")); back(to, who, code, Activity.RESULT_CANCELED, null); return; }
            Intent d = new Intent(); d.addFlags(3 | 64 | (folder ? 128 : 0)); ClipData c = null; int n = max > 0 ? Math.min(max, l.length()) : l.length(); for (int i = 0; i < n; i++) { Uri u = Docs.uri(l.optJSONObject(i), folder); if (c == null) c = ClipData.newRawUri(null, u); else c.addItem(new ClipData.Item(u)); } if (n == 1 || !many) d.setData(c.getItemAt(0).getUri()); if (many) d.setClipData(c);
            App.step("picker: " + n + (folder ? " folder" : " file" + (n > 1 ? "s" : ""))); back(to, who, code, Activity.RESULT_OK, d); });
    }
    interface Back { void run(int result, Intent data) throws Throwable; }
    static void back(IBinder to, String who, int code, int result, Intent data) throws Throwable {
        Manager.Screen s = to == null ? null : Manager.screen(to); if (s == null) return; if (code == 77 && Probe.watch != null) { Outside.Back w = Probe.watch; Probe.watch = null; Manager.loose(s.act, "performResume", false, "back"); w.run(result, data); return; } if (code >= 0) Manager.loose(s.act, "dispatchActivityResult", who, code, result, data, null, "result"); if (Manager.top() == s && Manager.stack.contains(s)) Manager.loose(s.act, "performResume", false, "back");
    }
    static void permissions(Intent in, Back b) throws Throwable {
        String[] p = in.getStringArrayExtra("android.content.pm.extra.REQUEST_PERMISSIONS_NAMES"); int[] r = new int[p == null ? 0 : p.length]; one(p == null ? new String[0] : p, r, 0, () -> { Intent d = new Intent(ASK); d.putExtra("android.content.pm.extra.REQUEST_PERMISSIONS_NAMES", p); d.putExtra("android.content.pm.extra.REQUEST_PERMISSIONS_RESULTS", r); b.run(Activity.RESULT_OK, d); });
    }
    static void one(String[] p, int[] r, int i, Manager.Act end) throws Throwable {
        while (i < p.length && Door.asks(p[i]) == null) i++; if (i == p.length) { end.run(); return; } final int k = i; String what = Door.asks(p[k]);
        Door.ask(Door.q("do", "permission", "what", what), (a, f) -> { boolean y = a.optBoolean("allowed"); Door.may(what); Door.allowed.put(what, y); r[k] = y ? 0 : -1; App.step("permission " + what + ": " + (y ? "allowed" : "refused")); one(p, r, k + 1, end); });
    }
    /** checkPermission: 0 yes, -1 no, or null when KiteOS does not ask about this one. */
    static Integer check(Object[] a) { if (a == null || !Door.there()) return null; for (Object x : a) if (x instanceof String && Door.asks((String) x) != null) { boolean y = Door.may(Door.asks((String) x)); if (Media.TELL) System.out.println("permission " + x + " checked: " + y); return y ? 0 : -1; } return null; }
}
