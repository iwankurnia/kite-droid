package org.kitedroid;

import android.app.ActivityThread;
import android.os.Build;
import android.os.Looper;
import android.os.ServiceManager;
import android.util.Log;
import org.kitedroid.services.Registry;

/** The first class of ours that runs inside Android's runtime. */
public final class Main {
    /** The runtime started without its boot image. */
    private static final int NO_BOOT_IMAGE = 3;

    private static final String TAG = "kite-droid";

    private Main() {}

    /**
     * Puts the stand-in services in place and says that Android's hidden classes are there.
     *
     * <p>With {@code --stay} it then waits as an app's main thread does, so that the idle process can be
     * measured.
     */
    public static void main(String[] args) {
        String problem = BootImage.problem(System.getProperty(BootImage.PROPERTY));
        if (problem != null) {
            System.err.println("kite-droid: " + problem);
            System.exit(NO_BOOT_IMAGE);
        }
        Log.i(TAG, "boot image in use: " + System.getProperty(BootImage.PROPERTY));
        // Before anything of Android's asks for a service: some classes keep the first answer.
        Registry.install();
        System.out.println("kite-droid on Android " + Build.VERSION.RELEASE + " as " + Build.MODEL + ": "
                + ActivityThread.class.getSimpleName() + " and " + ServiceManager.class.getSimpleName()
                + (ActivityThread.currentActivityThread() == null ? " are there" : ", an app is bound"));
        if (args.length > 0 && args[0].equals("--stay")) {
            Looper.prepare();
            Looper.loop();
        }
        // Returning would not end the process: Android's binder threads wait for work for ever, and the
        // runtime waits for them.
        System.exit(0);
    }
}
