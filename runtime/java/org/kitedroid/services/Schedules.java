package org.kitedroid.services;

import android.util.AtomicFile;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/**
 * What the alarms and jobs of the app mean, kept in its own data folder, as the process may end before they
 * are due; and the link on which the desktop's side hears when that is.
 */
public final class Schedules {
    private static final String TAG = "kite-droid";
    private static final String NAME = "kitedroid-scheduled";
    static final String ALARMS = "alarms";
    static final String JOBS = "jobs";

    private final AppHolder app;
    private final Alarms alarms;
    private final Jobs jobs;
    private Link desktop;
    /** What was asked for before the desktop's side had answered. */
    private final List<Message> waiting = new ArrayList<>();
    /** The tokens that an earlier process of the app's left. */
    private final Set<String> earlier = new HashSet<>();
    private JSONObject kept;

    Schedules(AppHolder app, PendingIntents pending, ServiceRunner services) {
        this.app = app;
        this.alarms = new Alarms(this, pending);
        this.jobs = new Jobs(this, app, services);
    }

    Alarms alarms() {
        return alarms;
    }

    Jobs jobs() {
        return jobs;
    }

    public synchronized void join(Link link) {
        desktop = link;
        link.on("alarm", about -> alarms.ring(about.optString("token")));
        link.on("job", about -> jobs.start(about.optString("token")));
        link.on("job_stop", about -> jobs.stop(about.optString("token")));
    }

    /**
     * The desktop's side has answered. {@code exact}: the app may have alarms at their very time.
     * {@code fresh}: the person had stopped it, so what it had planned before is gone, as on Android.
     */
    public synchronized void welcomed(boolean exact, boolean fresh) {
        alarms.exact(exact);
        if (fresh) {
            for (String kind : new String[] {ALARMS, JOBS}) {
                earlier.forEach(entries(kind)::remove);
            }
            write();
        }
        waiting.forEach(desktop::send);
        waiting.clear();
        ready = true;
    }

    private boolean ready;

    synchronized void send(Message message) {
        if (ready) {
            desktop.send(message);
        } else if (waiting.size() < 500) {
            waiting.add(message);
        }
    }

    /** One kind's entries by token. Change them, then {@link #write}. */
    synchronized JSONObject entries(String kind) {
        if (kept == null) {
            read();
        }
        return kept.optJSONObject(kind);
    }

    private void read() {
        File file = file();
        kept = new JSONObject();
        try {
            if (file != null && file.exists()) {
                kept = new JSONObject(new String(new AtomicFile(file).readFully(), StandardCharsets.UTF_8));
            }
            // Jobs that were not to outlast a restart of the computer end with it.
            boolean restarted = !boot().equals(kept.optString("boot", boot()));
            for (String kind : new String[] {ALARMS, JOBS}) {
                if (kept.optJSONObject(kind) == null) {
                    kept.put(kind, new JSONObject());
                }
                JSONObject entries = kept.getJSONObject(kind);
                List<String> gone = new ArrayList<>();
                entries.keys().forEachRemaining(token -> {
                    earlier.add(token);
                    JSONObject one = entries.optJSONObject(token);
                    if (restarted && kind.equals(JOBS) && one != null && !one.optBoolean("persisted")) {
                        gone.add(token);
                    }
                });
                gone.forEach(entries::remove);
            }
        } catch (IOException | JSONException error) {
            Log.w(TAG, "what was planned cannot be read: " + error.getMessage());
            kept = new JSONObject();
            try {
                kept.put(ALARMS, new JSONObject()).put(JOBS, new JSONObject());
            } catch (JSONException impossible) {
                throw new IllegalStateException(impossible);
            }
        }
    }

    synchronized void write() {
        File file = file();
        if (file == null || kept == null) {
            return;
        }
        AtomicFile atomic = new AtomicFile(file);
        FileOutputStream out = null;
        try {
            kept.put("boot", boot());
            out = atomic.startWrite();
            out.write(kept.toString().getBytes(StandardCharsets.UTF_8));
            atomic.finishWrite(out);
        } catch (IOException | JSONException error) {
            Log.w(TAG, "what is planned cannot be written: " + error.getMessage());
            if (out != null) {
                atomic.failWrite(out);
            }
        }
    }

    private File file() {
        InstalledApp held = app.get();
        return held == null ? null : new File(held.application().dataDir, NAME);
    }

    /** Which run of the computer this is; "" where the box does not say. */
    private static String boot() {
        try {
            return Files.readString(Path.of("/proc/sys/kernel/random/boot_id")).strip();
        } catch (IOException error) {
            return "";
        }
    }

    /** A token for the desktop's side that is the same for the same thing in every process of the app. */
    static String token(char kind, String of) {
        try {
            byte[] hash = java.security.MessageDigest.getInstance("SHA-256")
                    .digest(of.getBytes(StandardCharsets.UTF_8));
            StringBuilder token = new StringBuilder().append(kind);
            for (int i = 0; i < 16; i++) {
                token.append(String.format("%02x", hash[i]));
            }
            return token.toString();
        } catch (java.security.NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }
}
