package org.kitedroid.screens;

import android.app.Activity;
import android.app.Application;
import android.content.Intent;
import android.os.Handler;
import android.os.Looper;
import java.io.File;
import java.util.Arrays;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Runner;
import org.kitedroid.start.AppStart;
import org.kitedroid.start.Features;

/**
 * For tests that drive the test app (tests/apps/hello). The main thread runs its loop, as in an app; the
 * tests run beside it and hand each action over to it.
 */
public abstract class Driven {
    protected static final String NAME = "org.kitedroid.hello";

    protected static Application app;
    protected static ScreenStack screens;
    protected static List<String> said;
    protected static List<Activity> live;

    /** Starts the app, and runs those tests of the class whose name has the word in it. */
    protected static void drive(Class<?> tests, String word) throws Exception {
        AppStart start = AppStart.prepare(Features.here(false));
        app = start.bind(new File(System.getenv("KD_TEST_APK")));
        screens = start.screens();
        Class<?> events = app.getClassLoader().loadClass(NAME + ".Events");
        said = list(events, "SAID");
        live = list(events, "LIVE");
        new Thread(() -> {
            try {
                Runner.main(new String[] {word, tests.getName()});
            } catch (ReflectiveOperationException error) {
                error.printStackTrace();
                System.exit(1);
            }
        }, "tests").start();
        Looper.loop();
    }

    @SuppressWarnings("unchecked")
    protected static <T> List<T> list(Class<?> holder, String field) throws ReflectiveOperationException {
        return (List<T>) holder.getField(field).get(null);
    }

    protected static Intent named(String screen) {
        return new Intent().setClassName(NAME, NAME + "." + screen + "Activity");
    }

    /** Runs it on the main thread, and waits until the screens have followed. */
    protected static void on(Runnable action) {
        // Waiting on the main thread for the main thread would never end.
        assert !Looper.getMainLooper().isCurrentThread() : "on() inside on()";
        CountDownLatch done = new CountDownLatch(1);
        Throwable[] failed = new Throwable[1];
        new Handler(Looper.getMainLooper()).post(() -> {
            try {
                action.run();
            } catch (RuntimeException | AssertionError error) {
                failed[0] = error;
            }
            Looper.myQueue().addIdleHandler(() -> {
                done.countDown();
                return false;
            });
        });
        try {
            assert done.await(10, TimeUnit.SECONDS) : "the main thread did not come to rest; it is at "
                    + Arrays.toString(Looper.getMainLooper().getThread().getStackTrace());
        } catch (InterruptedException error) {
            throw new IllegalStateException(error);
        }
        if (failed[0] instanceof RuntimeException error) {
            throw error;
        }
        if (failed[0] instanceof AssertionError error) {
            throw error;
        }
    }

    /** A screen under another may only be made once that one is gone, so this takes several rounds. */
    protected static void closeAll() {
        for (int round = 0; round < 5; round++) {
            on(() -> List.copyOf(live).forEach(Activity::finishAndRemoveTask));
        }
        on(() -> equal(List.of(), List.copyOf(live)));
    }

    /** Nothing but the first screen, freshly made. */
    protected static Activity opened() {
        closeAll();
        on(() -> screens.open());
        return screen("Main");
    }

    protected static Activity screen(String name) {
        Activity[] found = new Activity[1];
        on(() -> found[0] = live.stream()
                .filter(activity -> activity.getClass().getSimpleName().equals(name + "Activity"))
                .reduce((older, newer) -> newer)
                .orElseThrow(() -> new AssertionError("no " + name + " in " + live)));
        return found[0];
    }

    protected static void equal(Object expected, Object seen) {
        assert expected.equals(seen) : "expected " + expected + ", got " + seen;
    }
}
