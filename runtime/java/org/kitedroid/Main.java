package org.kitedroid;

import android.content.Intent;
import android.app.ActivityThread;
import android.app.Application;
import android.content.pm.FeatureInfo;
import android.graphics.Bitmap;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.ServiceManager;
import android.util.ArrayMap;
import android.util.Log;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Locale;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.camera.Cameras;
import org.kitedroid.camera.Share;
import org.kitedroid.link.Link;
import org.kitedroid.media.Media;
import org.kitedroid.link.Message;
import org.kitedroid.screens.ScreenStack;
import org.kitedroid.services.Registry;
import org.kitedroid.start.AppStart;
import org.kitedroid.start.ChildProcess;
import org.kitedroid.start.BadPackage;
import org.kitedroid.start.Crash;
import org.kitedroid.start.Features;
import org.kitedroid.services.Broadcasts;
import org.kitedroid.services.InstalledApp;
import org.kitedroid.start.StartFailed;
import org.kitedroid.start.States;
import org.kitedroid.window.InputEvents;
import org.kitedroid.window.Life;
import org.kitedroid.window.PictureWindow;
import org.kitedroid.window.Presenter;

/**
 * The first class of ours that runs inside Android's runtime.
 *
 * <pre>
 * Main [--stay]                               no app: say that Android is there
 * Main --app PACKAGE.apk [--until POINT]      start that app and open its first screen
 * Main --app PACKAGE.apk --picture FILE.png   draw the first screen into that file, and end
 * </pre>
 *
 * <p>With {@code KD_SOCKET} set, the app's windows are shown by the desktop's side listening there.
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
    /** There is no picture: the screen could not be drawn, or the app closed before it was. */
    private static final int NO_PICTURE = 6;
    /** The desktop's side did not answer. */
    private static final int NO_DESKTOP = 7;

    private static final String TAG = "kite-droid";

    /** The link to the desktop's side; null where there is none. */
    private static Link desktop;

    private Main() {}

    public static void main(String[] args) {
        String problem = BootImage.problem(System.getProperty(BootImage.PROPERTY));
        if (problem != null) {
            System.err.println("kite-droid: " + problem);
            System.exit(NO_BOOT_IMAGE);
        }
        Log.i(TAG, "boot image in use: " + System.getProperty(BootImage.PROPERTY));
        if (args.length > 1 && args[0].equals("--child")) {
            child(Integer.parseInt(args[1]));
        } else if (args.length > 1 && args[0].equals("--app")) {
            boolean option = args.length > 3;
            File picture = option && args[2].equals("--picture") ? new File(args[3]) : null;
            start(new File(args[1]), option && args[2].equals("--until") ? args[3] : "", picture);
        } else {
            sayHello(args.length > 0 && args[0].equals("--stay"));
        }
        // Returning would not end the process: Android's binder threads wait for work for ever, and the
        // runtime waits for them.
        System.exit(0);
    }

    /** A second process of an app's, which asked the desktop's side for it. */
    private static void child(int socket) {
        Crash.install();
        try {
            ChildProcess.run(AppStart.prepare(features()), socket);
        } catch (IOException | RuntimeException error) {
            give(START_FAILED, "a second process of the app could not start: " + error, error);
        }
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
     * @param picture where to draw the first screen before ending, or null
     */
    private static void start(File apk, String until, File picture) {
        long begun = System.nanoTime();
        // Before the app's first code. An app may set a handler of its own, which calls this one.
        Crash.install();
        try {
            AppStart start = AppStart.prepare(features());
            Application application = start.bind(apk);
            said("started " + application.getPackageName(), begun);
            if (until.equals("application")) {
                endWhenIdle();
            } else {
                ScreenStack screens = start.screens();
                String socket = System.getenv("KD_SOCKET");
                JSONObject welcome = new JSONObject();
                if (socket != null) {
                    welcome = join(socket, start);
                    // Without a window no screen is to be resumed, until the desktop says "show".
                    if (welcome.optBoolean("background")) {
                        screens.leave();
                    }
                    States.restore(start.app(), screens, start.services());
                }
                boolean background = welcome.optBoolean("background");
                boolean boot = welcome.optBoolean("boot");
                // After the main thread has taken up the window's size.
                new Handler(Looper.getMainLooper()).post(
                        () -> open(start, until.equals("screen"), picture, begun, background, boot));
            }
        } catch (BadPackage bad) {
            give(BAD_PACKAGE, "cannot start this file: " + bad.getMessage(), bad);
        } catch (StartFailed failed) {
            give(START_FAILED, failed.getMessage(), failed);
        }
        Looper.loop();
    }

    /** Says hello to the desktop's side and takes the size of the window it made. */
    private static JSONObject join(String socket, AppStart start) {
        Link link = Link.to(socket, () -> System.exit(0));
        desktop = link;
        Presenter.join(link, start.windows(), start.screens());
        Life.join(link, start.screens());
        States.join(link, start.app(), start.screens(), start.services());
        start.services().whenClaims(on -> link.send(
                Message.event("service").with("on", on).with("microphone", start.services().microphone())
                        .with("screen", start.services().screen())));
        link.on("battery", about -> start.broadcasts().fromSystem(
                Broadcasts.battery(about.optInt("level", 100), about.optBoolean("charging", true)), true));
        link.on("network", about -> {
            start.connectivity().changed.accept(about);
            start.broadcasts().fromSystem(new Intent("android.net.conn.CONNECTIVITY_CHANGE"), true);
        });
        start.drawingProcesses().join(link);
        start.files().join(link);
        Media.join(link);
        Cameras.join(link);
        Share.join(link);
        link.on("open", about -> {
            Intent intent = start.files().opened(about);
            if (intent != null) {
                start.screens().received(intent);
            }
        });
        InputEvents.join(link, start.windows());
        start.notifications().join(link);
        start.media().join(link);
        start.schedules().join(link);
        start.windows().dragging().join(link, start.files().clips());
        try {
            JSONObject welcome = link.request(Message.request("hello").with("version", 1))
                    .get(10, TimeUnit.SECONDS);
            JSONArray size = welcome.getJSONArray("size");
            start.screens().resize(size.getInt(0), size.getInt(1), welcome.getInt("density"),
                    welcome.optBoolean("dark"), (float) welcome.optDouble("font", 1));
            if (welcome.optBoolean("fresh")) {
                States.forget(start.app());
            }
            start.schedules().welcomed(welcome.optBoolean("exact"), welcome.optBoolean("fresh"));
            Media.ready();
            return welcome;
        } catch (InterruptedException | ExecutionException | TimeoutException | JSONException error) {
            give(NO_DESKTOP, "the desktop's side did not answer: " + error, error);
            throw new AssertionError("give ends the process", error);
        }
    }

    /** With its last screen closed an app stays for as long as a service of its runs. */
    private static void stay(AppStart start) {
        Handler main = new Handler(Looper.getMainLooper());
        Runnable end = () -> main.post(() -> {
            if (start.screens().none() && start.services().empty()) {
                endWhenIdle();
            }
        });
        start.services().whenEmpty(end);
        end.run();
        // The window goes; the next start opens the first screen anew.
        if (desktop != null && !start.services().empty()) {
            desktop.send(Message.event("empty"));
        }
    }

    /**
     * With {@code background} no screen is opened: the app was started at login, and says when it is. With
     * {@code boot} it hears that the computer has started.
     */
    private static void open(AppStart start, boolean untilShown, File picture, long begun,
            boolean background, boolean boot) {
        ScreenStack screens = start.screens();
        InstalledApp app = start.app();
        screens.whenFirstShown(() -> {
            said("first screen resumed", begun);
            if (picture != null) {
                PictureWindow.take(screens.configuration(), drawn -> save(drawn, picture, begun));
            } else if (untilShown) {
                endWhenIdle();
            }
        });
        // With a picture asked for, ending without one is a failure.
        screens.whenLastClosed(picture == null ? () -> {
            States.forget(app);
            stay(start);
        } : () -> {
            System.err.println("kite-droid: the app closed its last screen before the picture was drawn");
            System.exit(NO_PICTURE);
        });
        if (boot) {
            start.broadcasts().bootCompleted();
        }
        if (background) {
            desktop.send(Message.event("ready"));
        } else if (!screens.open()) {
            System.out.println("kite-droid: the app has no screen to open");
            if (picture != null) {
                System.exit(NO_PICTURE);
            }
            endWhenIdle();
        }
    }

    private static void save(Bitmap drawn, File picture, long begun) {
        try (OutputStream out = new FileOutputStream(picture)) {
            drawn.compress(Bitmap.CompressFormat.PNG, 100, out);
        } catch (IOException error) {
            give(NO_PICTURE, "cannot write the picture to " + picture + ": " + error.getMessage(), error);
        }
        said("picture drawn", begun);
        System.out.printf(Locale.ROOT, "kite-droid: own memory %.1f MB%n", ownMemory());
        System.exit(0);
    }

    /** Memory that no other process shares, in MB of 1024 kB, as tools/measure.py counts private dirty. */
    private static double ownMemory() {
        Path file = Path.of("/proc/self/smaps_rollup");
        try {
            for (String line : Files.readAllLines(file)) {
                if (line.startsWith("Private_Dirty:")) {
                    return Long.parseLong(line.replaceAll("[^0-9]", "")) / 1024.0;
                }
            }
        } catch (IOException error) {
            throw new UncheckedIOException("cannot read " + file, error);
        }
        throw new IllegalStateException(file + " does not say how much is private");
    }

    /** Says it, with the time since the process began to start the app. */
    private static void said(String what, long begun) {
        Log.i(TAG, what);
        double took = (System.nanoTime() - begun) / 1e6;
        System.out.printf(Locale.ROOT, "kite-droid: %s in %.0f ms%n", what, took);
    }

    /**
     * Once what has been left to the main thread is done; or after a second, because an app that shows
     * something in motion always has a next frame to draw.
     */
    private static void endWhenIdle() {
        new Handler(Looper.getMainLooper()).postDelayed(() -> System.exit(0), 1000);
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
