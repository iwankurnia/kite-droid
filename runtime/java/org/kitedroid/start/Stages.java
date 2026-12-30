package org.kitedroid.start;

import android.util.Log;
import java.util.Locale;
import java.util.function.Supplier;

/** Runs the parts of an app's start one by one, and logs each one's name and time. */
final class Stages {
    private static final String TAG = "kite-droid";

    private String running = "";

    /** The stage that runs now, or ran last: where a start that failed got to. */
    String running() {
        return running;
    }

    <T> T get(String name, Supplier<T> work) {
        running = name;
        long begun = System.nanoTime();
        T result = work.get();
        Log.i(TAG, String.format(Locale.ROOT, "stage %s: %.1f ms", name, (System.nanoTime() - begun) / 1e6));
        return result;
    }

    void run(String name, Runnable work) {
        get(name, () -> {
            work.run();
            return null;
        });
    }
}
