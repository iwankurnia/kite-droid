import android.net.*; import android.os.*; import java.io.*; import java.util.*; import java.util.concurrent.*; import org.json.*;
/** The app's only way to KiteOS: a line of JSON each way on /door, open files beside it. KiteOS asks the person, not the app. */
public class Door {
    static final String AT = "/door"; static LocalSocket s; static int last; static final Map<Integer, Object[]> waiting = new HashMap<>(); static final Map<String, Runnable> ended = new ConcurrentHashMap<>();
    interface Then { void run(JSONObject a, FileDescriptor[] f) throws Throwable; }
    static boolean there() { return new File(AT).exists(); }
    static JSONObject q(Object... kv) { JSONObject o = new JSONObject(); try { for (int i = 0; i < kv.length; i += 2) o.put((String) kv[i], kv[i + 1]); } catch (JSONException e) { throw new IllegalArgumentException(e); } return o; }
    /** Asks, and goes on with THEN on the main thread when the person has answered. */
    static void ask(JSONObject q, Then then) { ask(q, then, true); }
    private static synchronized void ask(JSONObject q, Then then, boolean main) {
        try { if (s == null) { s = new LocalSocket(); s.connect(new LocalSocketAddress(AT, LocalSocketAddress.Namespace.FILESYSTEM)); Thread t = new Thread(Door::listen, "kite door"); t.setDaemon(true); t.start(); }
            q.put("id", ++last); waiting.put(last, new Object[] {then, main}); s.getOutputStream().write((q + "\n").getBytes("UTF-8")); }
        catch (Exception e) { waiting.remove(last); final JSONObject no = q("ok", false, "why", "no door: " + e); if (main) Manager.post(() -> then.run(no, new FileDescriptor[0])); else try { then.run(no, new FileDescriptor[0]); } catch (Throwable t) { throw new IllegalStateException(t); } }
    }
    /** Asks something that needs no person: the answer comes at once. */
    static Object[] now(JSONObject q) {
        final Object[] r = new Object[2]; final CountDownLatch l = new CountDownLatch(1); ask(q, (a, f) -> { r[0] = a; r[1] = f; l.countDown(); }, false);
        try { if (!l.await(10, TimeUnit.SECONDS)) r[0] = q("ok", false, "why", "no answer"); } catch (InterruptedException e) { r[0] = q("ok", false, "why", "interrupted"); } return r;
    }
    static JSONObject tell(JSONObject q) { return (JSONObject) now(q)[0]; }
    private static void listen() {
        ByteArrayOutputStream line = new ByteArrayOutputStream(); byte[] b = new byte[65536]; List<FileDescriptor> files = new ArrayList<>();
        try { InputStream in = s.getInputStream(); for (int n; (n = in.read(b)) > 0; ) { FileDescriptor[] f = s.getAncillaryFileDescriptors(); if (f != null) files.addAll(Arrays.asList(f)); for (int i = 0; i < n; i++) if (b[i] != '\n') line.write(b[i]); else { JSONObject a = new JSONObject(line.toString("UTF-8")); line.reset(); FileDescriptor[] g = files.toArray(new FileDescriptor[0]); files.clear(); got(a, g); } } }
        catch (Exception e) { System.out.println("door: " + e); }
        List<Object[]> l; synchronized (Door.class) { s = null; l = new ArrayList<>(waiting.values()); waiting.clear(); } for (Object[] w : l) deliver(w, q("ok", false, "why", "the door closed"), new FileDescriptor[0]);
    }
    private static void got(JSONObject a, FileDescriptor[] f) { if (a.has("withdrawn")) { App.step("permission " + a.optString("withdrawn") + " taken back: the app ends, as on Android"); System.out.flush(); android.os.Process.killProcess(android.os.Process.myPid()); return; } if (a.has("ended")) { Runnable r = ended.remove(a.optString("ended")); if (r != null) r.run(); return; } Object[] w; synchronized (Door.class) { w = waiting.remove(a.optInt("id")); } if (w != null) deliver(w, a, f); }
    private static void deliver(Object[] w, JSONObject a, FileDescriptor[] f) { Then t = (Then) w[0]; if ((Boolean) w[1]) Manager.post(() -> t.run(a, f)); else try { t.run(a, f); } catch (Throwable e) { e.printStackTrace(System.out); } }
    /* What the person allowed so far; asked once, then kept up to date by the answers. */
    static final Map<String, Boolean> allowed = new ConcurrentHashMap<>();
    static boolean may(String what) { if (!there()) return true; if (allowed.isEmpty()) { JSONObject a = tell(q("do", "state")); allowed.put("camera", a.optBoolean("camera")); allowed.put("microphone", a.optBoolean("microphone")); } return allowed.get(what); }
    /** Android's permission names that KiteOS asks the person about; null for the others. */
    static String asks(String p) { return "android.permission.CAMERA".equals(p) ? "camera" : "android.permission.RECORD_AUDIO".equals(p) ? "microphone" : null; }
}
