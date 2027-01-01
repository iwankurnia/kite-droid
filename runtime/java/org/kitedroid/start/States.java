package org.kitedroid.start;

import android.app.ActivityThread;
import android.content.ComponentCallbacks2;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;
import org.kitedroid.screens.ScreenStack;
import org.kitedroid.services.InstalledApp;
import org.kitedroid.services.ServiceRunner;

/**
 * Saving before the desktop's side freezes or ends the app, and coming back as it was. The file lies in the
 * app's own data, so it goes when that is cleared; nothing outside the app reads it.
 */
public final class States {
    private static final String TAG = "kite-droid";
    private static final String NAME = ".kite-droid-state";
    /** Android's own version and the app's: a parcel of one is not read by another. */
    private static final int HEADER = 2 * Long.BYTES;

    private static final Hidden.Method<ActivityThread, Void> TRIM =
            Hidden.method(ActivityThread.class, "handleTrimMemory", int.class);

    private States() {}

    public static void join(Link link, InstalledApp app, ScreenStack screens, ServiceRunner services) {
        System.load(System.getenv("KD_NATIVE") + "/libkd_trim.so");
        link.on("save", event -> screens.save(() -> {
            if (!write(app, services.sticky(), screens.state())) {
                // Not said to be saved: the desktop's side waits its time and asks again before the end.
                return;
            }
            trim();
            // After what the trimming posted.
            new Handler(Looper.getMainLooper()).post(() -> {
                Runtime.getRuntime().gc();
                release();
                link.send(Message.event("saved").with("n", event.optLong("n")));
            });
        }));
        link.on("show", event -> {
            screens.show();
            // Where the app had closed its last screen and stayed for a service.
            if (screens.none()) {
                screens.open();
            }
        });
    }

    /**
     * Gives the screens what was saved. It is taken away first: where restoring ends the app, the next start
     * is a plain one.
     */
    public static void restore(InstalledApp app, ScreenStack screens, ServiceRunner services) {
        File file = file(app);
        if (!file.isFile()) {
            return;
        }
        try {
            byte[] all = Files.readAllBytes(file.toPath());
            Files.delete(file.toPath());
            if (all.length > HEADER && Arrays.equals(all, 0, HEADER, header(app), 0, HEADER)) {
                DataInputStream kept = new DataInputStream(
                        new ByteArrayInputStream(all, HEADER, all.length - HEADER));
                List<String> sticky = new ArrayList<>();
                for (int count = kept.readInt(); count > 0; count--) {
                    sticky.add(kept.readUTF());
                }
                screens.restore(kept.readAllBytes());
                sticky.forEach(services::restart);
            }
        } catch (IOException | RuntimeException error) {
            Log.w(TAG, "what was saved cannot be restored", error);
        }
    }

    /** The app closed its last screen itself. */
    public static void forget(InstalledApp app) {
        file(app).delete();
    }

    private static File file(InstalledApp app) {
        return new File(app.application().dataDir, NAME);
    }

    private static byte[] header(InstalledApp app) {
        return ByteBuffer.allocate(HEADER).putLong(Build.VERSION.SDK_INT_FULL).putLong(app.version()).array();
    }

    private static boolean write(InstalledApp app, List<String> sticky, byte[] state) {
        File file = file(app);
        File half = new File(file.getPath() + ".new");
        try {
            try (FileOutputStream out = new FileOutputStream(half)) {
                out.write(header(app));
                DataOutputStream kept = new DataOutputStream(out);
                kept.writeInt(sticky.size());
                for (String service : sticky) {
                    kept.writeUTF(service);
                }
                kept.write(state);
                kept.flush();
                out.getFD().sync();
            }
            Files.move(half.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE);
            return true;
        } catch (IOException error) {
            Log.w(TAG, "the state cannot be saved", error);
            return false;
        }
    }

    /** What a phone tells an app that goes out of sight, and then into the background. */
    private static void trim() {
        ActivityThread thread = ActivityThread.currentActivityThread();
        TRIM.call(thread, ComponentCallbacks2.TRIM_MEMORY_UI_HIDDEN);
        TRIM.call(thread, ComponentCallbacks2.TRIM_MEMORY_BACKGROUND);
    }

    /** Gives the C library's free memory back to the system. */
    private static native void release();
}
