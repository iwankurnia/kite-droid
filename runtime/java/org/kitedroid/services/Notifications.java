package org.kitedroid.services;

import android.app.ActivityThread;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.RemoteInput;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ParceledListSlice;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.drawable.BitmapDrawable;
import android.graphics.drawable.Drawable;
import android.os.Build;
import android.os.Bundle;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Log;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/**
 * The app's notifications, told to the desktop's side (docs/PROTOCOL.md). Whether they are shown, how many
 * and how often is decided there; what is cut here only keeps a line short enough to be sent.
 */
public final class Notifications {
    private static final String TAG = "kite-droid";
    private static final int TITLE = 1024;
    private static final int TEXT = 4000;
    private static final int LABEL = 128;
    private static final int PICTURE_SIDE = 256;
    /** How many of one app's are remembered: Android's own limit is higher than the desktop's side's. */
    private static final int KEPT = 50;

    /**
     * Public both, but javac cannot read an annotation of {@code Icon}'s, and warnings stop the build: the
     * class is not named here.
     */
    private static final Hidden.Method<Notification, Object> LARGE_ICON =
            Hidden.method(Notification.class, "getLargeIcon");
    private static final Hidden.Method<Object, Drawable> LOAD =
            Hidden.method(Hidden.type("android.graphics.drawable.Icon"), "loadDrawable", Context.class);

    private final AppHolder app;
    private final PendingIntents pending;
    private final Map<String, NotificationChannel> channels = new LinkedHashMap<>();
    /** By key, for what a press is to send. */
    private final Map<String, Notification> shown = new LinkedHashMap<>();
    /** The keys that are foreground services' own, by the service's class. */
    private final Map<String, String> services = new LinkedHashMap<>();
    /** Withdrawn by this process: a press that was already on its way does nothing. */
    private final Set<String> withdrawn = new HashSet<>();
    private Link desktop;

    Notifications(AppHolder app, PendingIntents pending) {
        this.app = app;
        this.pending = pending;
    }

    public synchronized void join(Link link) {
        desktop = link;
        link.on("clicked", this::pressed);
    }

    void notify(String tag, int id, Notification notification) {
        String key = key(tag, id);
        post(key, notification, synchronizedContains(key));
    }

    void cancel(String tag, int id) {
        String key = key(tag, id);
        // A running service keeps its notification.
        if (!synchronizedContains(key)) {
            cancel(key);
        }
    }

    synchronized void cancelAll() {
        for (String key : List.copyOf(shown.keySet())) {
            if (!services.containsValue(key)) {
                cancel(key);
            }
        }
    }

    /** {@code startForeground}: Android's activity manager posts it, and so do we. */
    synchronized void foreground(String service, int id, Notification notification) {
        String key = key(null, id);
        services.put(service, key);
        post(key, notification, true);
    }

    /** The service is not in front any more; its notification goes, unless the app asked for it to stay. */
    synchronized void background(String service, boolean keep) {
        String key = services.remove(service);
        if (key != null && !keep && !services.containsValue(key)) {
            cancel(key);
        }
    }

    void create(ParceledListSlice<?> list) {
        synchronized (this) {
            for (Object one : list.getList()) {
                if (one instanceof NotificationChannel channel) {
                    // One that is there keeps what it has, as on a phone.
                    channels.putIfAbsent(channel.getId(), channel);
                }
            }
        }
    }

    synchronized NotificationChannel channel(String id) {
        return channels.get(id);
    }

    synchronized ParceledListSlice<?> channels() {
        return new ParceledListSlice<>(new ArrayList<>(channels.values()));
    }

    synchronized void delete(String id) {
        channels.remove(id);
    }

    boolean enabled() {
        InstalledApp held = app.get();
        // One made for before Android 13 does not ask; the desktop's side does, at its first notification.
        return held != null && (held.holds(android.Manifest.permission.POST_NOTIFICATIONS)
                || held.application().targetSdkVersion < Build.VERSION_CODES.TIRAMISU);
    }

    private synchronized boolean synchronizedContains(String key) {
        return services.containsValue(key);
    }

    private static String key(String tag, int id) {
        String key = id + ":" + (tag == null ? "" : tag);
        // A longer tag than this names the same one: such tags do not occur.
        return cut(key, 280);
    }

    private synchronized void cancel(String key) {
        shown.remove(key);
        withdrawn.add(key);
        send(Message.event("unnotify").with("key", key));
    }

    private void send(Message message) {
        if (desktop != null) {
            desktop.send(message);
        }
    }

    private synchronized void post(String key, Notification notification, boolean service) {
        NotificationChannel channel = channels.get(notification.getChannelId());
        int importance = channel == null ? NotificationManager.IMPORTANCE_DEFAULT : channel.getImportance();
        if (importance == NotificationManager.IMPORTANCE_NONE) {
            cancel(key);
            return;
        }
        withdrawn.remove(key);
        shown.remove(key);
        shown.put(key, notification);
        if (shown.size() > KEPT) {
            shown.remove(shown.keySet().iterator().next());
        }
        Bundle extras = notification.extras;
        CharSequence big = extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
        CharSequence text = big != null ? big : extras.getCharSequence(Notification.EXTRA_TEXT);
        Message message = Message.event("notify")
                .with("key", key)
                .with("title", cut(extras.getCharSequence(Notification.EXTRA_TITLE), TITLE))
                .with("text", cut(text, TEXT))
                .with("channel", cut(notification.getChannelId(), 256))
                .with("channel_name", cut(channel == null ? null : channel.getName(), LABEL))
                .with("quiet", importance <= NotificationManager.IMPORTANCE_LOW)
                .with("service", service)
                .with("group", cut(notification.getGroup(), 256))
                .with("summary", notification.getGroup() != null
                        && (notification.flags & Notification.FLAG_GROUP_SUMMARY) != 0)
                .with("screen", opens(notification.contentIntent))
                .with("blob", blob(notification.contentIntent, null))
                .with("buttons", buttons(notification));
        int most = extras.getInt(Notification.EXTRA_PROGRESS_MAX);
        if (most > 0 && !extras.getBoolean(Notification.EXTRA_PROGRESS_INDETERMINATE)) {
            long part = 100L * extras.getInt(Notification.EXTRA_PROGRESS) / most;
            message.with("progress", (int) Math.max(0, Math.min(100, part)));
        }
        send(withPicture(message, notification));
    }

    private JSONArray buttons(Notification notification) {
        JSONArray found = new JSONArray();
        Notification.Action[] actions = notification.actions;
        for (int i = 0; actions != null && i < actions.length && i < 3; i++) {
            Notification.Action action = actions[i];
            RemoteInput[] inputs = action.getRemoteInputs();
            found.put(new JSONObject(Map.of(
                    "label", cut(action.title, LABEL),
                    "screen", opens(action.actionIntent),
                    "reply", inputs != null && inputs.length > 0,
                    "blob", blob(action.actionIntent, inputs))));
        }
        return found;
    }

    private boolean opens(PendingIntent intent) {
        return intent != null && pending.isActivity(intent.getTarget());
    }

    private String blob(PendingIntent intent, RemoteInput[] inputs) {
        return intent == null ? "" : pending.kept(intent.getTarget(), inputs);
    }

    /** The big picture, or else the large icon, as plain pixels: nothing on the desktop's side decodes. */
    private Message withPicture(Message message, Notification notification) {
        try {
            Context context = ActivityThread.currentApplication();
            Bitmap large = notification.extras.getParcelable(Notification.EXTRA_PICTURE, Bitmap.class);
            Object icon = LARGE_ICON.call(notification);
            Drawable drawn = null;
            if (large == null && icon != null && context != null) {
                drawn = LOAD.call(icon, context);
            }
            int width = large != null ? large.getWidth() : drawn != null ? drawn.getIntrinsicWidth() : 0;
            int height = large != null ? large.getHeight() : drawn != null ? drawn.getIntrinsicHeight() : 0;
            if (width <= 0 || height <= 0) {
                return message;
            }
            return large != null ? withPixels(message, large) : drawnInto(message, drawn, width, height);
        } catch (RuntimeException error) {
            // The words are shown without it.
            Log.w(TAG, "a notification's picture cannot be drawn", error);
            return message;
        }
    }

    /** {@code message} with the picture made small enough, or as it was where that cannot be done. */
    static Message withPixels(Message message, Bitmap picture) {
        try {
            Bitmap soft = picture.copy(Bitmap.Config.ARGB_8888, false);
            BitmapDrawable drawn = new BitmapDrawable((android.content.res.Resources) null, soft);
            return drawnInto(message, drawn, picture.getWidth(), picture.getHeight());
        } catch (RuntimeException error) {
            Log.w(TAG, "a picture cannot be drawn", error);
            return message;
        }
    }

    private static Message drawnInto(Message message, Drawable drawn, int width, int height) {
        float small = Math.min(1f, (float) PICTURE_SIDE / Math.max(width, height));
        int w = Math.max(1, (int) (width * small));
        int h = Math.max(1, (int) (height * small));
        Bitmap into = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
        drawn.setBounds(0, 0, w, h);
        drawn.draw(new Canvas(into));
        try {
            return message.with("width", w).with("height", h).carrying(pixels(into));
        } catch (ErrnoException | IOException error) {
            Log.w(TAG, "a picture cannot be sent", error);
            return message;
        }
    }

    /** Red, green, blue and alpha, in a file of memory alone. */
    private static FileDescriptor pixels(Bitmap drawn) throws ErrnoException, IOException {
        int[] colours = new int[drawn.getWidth() * drawn.getHeight()];
        drawn.getPixels(colours, 0, drawn.getWidth(), 0, 0, drawn.getWidth(), drawn.getHeight());
        ByteBuffer bytes = ByteBuffer.allocate(4 * colours.length);
        for (int one : colours) {
            bytes.putInt(one << 8 | one >>> 24);
        }
        FileDescriptor file = Os.memfd_create("kite-droid-picture", 0);
        try (FileOutputStream out = new FileOutputStream(file)) {
            // Closes the stream, not the descriptor, which the stream does not own.
            out.write(bytes.array());
        }
        return file;
    }

    private void pressed(JSONObject about) {
        String which = about.optString("which");
        Notification found;
        synchronized (this) {
            if (withdrawn.contains(about.optString("key"))) {
                return;
            }
            found = shown.get(about.optString("key"));
        }
        Intent fill = null;
        PendingIntent live = null;
        RemoteInput[] inputs = null;
        if (found != null && which.equals("default")) {
            live = found.contentIntent;
        } else if (found != null) {
            int number = Integer.parseInt(which);
            if (found.actions == null || number >= found.actions.length) {
                return;
            }
            live = found.actions[number].actionIntent;
            inputs = found.actions[number].getRemoteInputs();
        }
        PendingIntents.Kept kept = null;
        if (found == null) {
            // Posted by an earlier process of the app's: what it meant was kept by the desktop's side.
            kept = pending.restored(about.optString("blob"));
            if (kept == null) {
                return;
            }
            inputs = kept.inputs();
        } else if (live == null) {
            return;
        }
        String reply = about.optString("reply");
        if (!reply.isEmpty() && inputs != null) {
            Bundle words = new Bundle();
            for (RemoteInput input : inputs) {
                words.putCharSequence(input.getResultKey(), reply);
            }
            fill = new Intent();
            RemoteInput.addResultsToIntent(inputs, fill, words);
        }
        pending.send(kept != null ? kept.sender() : live.getTarget(), 0, fill, null);
    }

    static String cut(CharSequence words, int most) {
        if (words == null) {
            return "";
        }
        if (words.length() <= most) {
            return words.toString();
        }
        // Not between the two halves of one character.
        int end = Character.isHighSurrogate(words.charAt(most - 1)) ? most - 1 : most;
        return words.subSequence(0, end).toString();
    }
}
