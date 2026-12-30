import android.content.Context; import android.os.*; import java.io.*; import java.lang.reflect.*;
/** Sends a notification as any Android app does, and receives it as Android's notification service does. */
public class Notes {
    static void post(Context c, int id, String title, String text) throws Exception {
        Class<?> nc = Class.forName("android.app.NotificationChannel"), nm = Class.forName("android.app.NotificationManager"), bd = Class.forName("android.app.Notification$Builder"), n = Class.forName("android.app.Notification");
        Object m = c.getSystemService("notification"); nm.getMethod("createNotificationChannel", nc).invoke(m, nc.getConstructor(String.class, CharSequence.class, int.class).newInstance("messages", "Messages", 4));
        Object b = bd.getConstructor(Context.class, String.class).newInstance(c, "messages");
        bd.getMethod("setSmallIcon", int.class).invoke(b, 0x01080077); bd.getMethod("setContentTitle", CharSequence.class).invoke(b, title); bd.getMethod("setContentText", CharSequence.class).invoke(b, text);
        nm.getMethod("notify", int.class, n).invoke(m, id, bd.getMethod("build").invoke(b));
    }
    /** The service's side: writes title, text and channel for the desktop. */
    static void received(Object[] a) throws Exception {
        for (Object x : a) if (x != null && x.getClass().getName().equals("android.app.Notification")) {
            Object e = x.getClass().getField("extras").get(x); Method g = e.getClass().getMethod("getCharSequence", String.class);
            try (Writer w = new OutputStreamWriter(new FileOutputStream("/out/notifications.txt", true), "UTF-8")) { w.write(a[0] + "\t" + x.getClass().getMethod("getChannelId").invoke(x) + "\t" + g.invoke(e, "android.title") + "\t" + g.invoke(e, "android.text") + "\n"); }
            Stage.step("the service received a notification");
        }
    }
}
