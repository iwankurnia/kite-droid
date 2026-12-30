package org.kitedroid;

import android.app.ActivityThread;
import android.app.Application;
import android.content.pm.FeatureInfo;
import android.os.Build;
import android.os.Looper;
import android.os.ServiceManager;
import android.util.ArrayMap;
import android.util.Log;
import java.io.File;
import java.util.Locale;
import org.kitedroid.screens.ScreenStack;
import org.kitedroid.services.Registry;
import org.kitedroid.start.AppStart;
import org.kitedroid.start.BadPackage;
import org.kitedroid.start.Features;
import org.kitedroid.start.StartFailed;

/**
 * The first class of ours that runs inside Android's runtime.
 *
 * <pre>
 * Main [--stay]                               no app: say that Android is there
 * Main --app PACKAGE.apk [--until POINT]      start that app and open its first screen
 * </pre>
 *
 * <pre>
 * --until application   end after the application's onCreate, with no screen opened
 * --until screen        end once the first screen is resumed
 * </pre>
 */
public final class Main {
    /** The runtime started without its boot image. */
    private static final int NO_BOOT_IMAGE = 3;
    /** The file is not a package that can be started. */
    private static final int BAD_PACKAGE = 4;
    /** The app did not get through its start. */
    private static final int START_FAILED = 5;

    private static final String TAG = "kite-droid";

    private Main() {}

    public static void main(String[] args) {
        String problem = BootImage.problem(System.getProperty(BootImage.PROPERTY));
        if (problem != null) {
            System.err.println("kite-droid: " + problem);
            System.exit(NO_BOOT_IMAGE);
        }
        Log.i(TAG, "boot image in use: " + System.getProperty(BootImage.PROPERTY));
        if (args.length > 1 && args[0].equals("--app")) {
            start(new File(args[1]), args.length > 3 && args[2].equals("--until") ? args[3] : "");
        } else {
            sayHello(args.length > 0 && args[0].equals("--stay"));
        }
        // Returning would not end the process: Android's binder threads wait for work for ever, and the
        // runtime waits for them.
        System.exit(0);
    }

    /**
     * Puts the stand-in services in place and says that Android's hidden classes are there. With
     * {@code --stay} it then waits as an app's main thread does, so that the idle process can be measured.
     */
    private static void sayHello(boolean stay) {
        // Before anything of Android's asks for a service: some classes keep the first answer.
        Registry.install(features());
        System.out.println("kite-droid on Android " + Build.VERSION.RELEASE + " as " + Build.MODEL + ": "
                + ActivityThread.class.getSimpleName() + " and " + ServiceManager.class.getSimpleName()
                + (ActivityThread.currentActivityThread() == null ? " are there" : ", an app is bound"));
        if (stay) {
            Looper.prepare();
            Looper.loop();
        }
    }

    /**
     * Starts the app, opens its first screen and runs its main thread until the last screen closes.
     *
     * @param until {@code application} or {@code screen} to end there, once what led to it is done
     */
    private static void start(File apk, String until) {
        long begun = System.nanoTime();
        try {
            AppStart start = AppStart.prepare(features());
            Application application = start.bind(apk);
            said("started " + application.getPackageName(), begun);
            if (until.equals("application")) {
                endWhenIdle();
            } else {
                open(start.screens(), until.equals("screen"), begun);
            }
        } catch (BadPackage bad) {
            give(BAD_PACKAGE, "cannot start this file: " + bad.getMessage(), bad);
        } catch (StartFailed failed) {
            give(START_FAILED, failed.getMessage(), failed);
        }
        Looper.loop();
    }

    private static void open(ScreenStack screens, boolean untilShown, long begun) {
        screens.whenFirstShown(() -> {
            said("first screen resumed", begun);
            if (untilShown) {
                endWhenIdle();
            }
        });
        screens.whenLastClosed(Main::endWhenIdle);
        if (!screens.open()) {
            System.out.println("kite-droid: the app has no screen to open");
            endWhenIdle();
        }
    }

    /** Says it, with the time since the process began to start the app. */
    private static void said(String what, long begun) {
        Log.i(TAG, what);
        double took = (System.nanoTime() - begun) / 1e6;
        System.out.printf(Locale.ROOT, "kite-droid: %s in %.0f ms%n", what, took);
    }

    /** Once what has been left to the main thread is done. */
    private static void endWhenIdle() {
        Looper.myQueue().addIdleHandler(() -> {
            System.exit(0);
            return false;
        });
    }

    /** One line that says what went wrong; where it went wrong is in the log, for who asks for it. */
    private static void give(int status, String line, Exception error) {
        Log.d(TAG, line, error);
        System.err.println("kite-droid: " + line);
        System.exit(status);
    }

    private static ArrayMap<String, FeatureInfo> features() {
        // `tools/kd run` says so: the box has no network of its own to look at.
        return Features.here("1".equals(System.getenv("KD_WIFI")));
    }
}
