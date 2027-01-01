package org.kitedroid.services;

import android.util.Log;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** What the stand-ins for hardware that is not there share: one line in the log, and later answers. */
final class Absent {
    private static final String TAG = "kite-droid";
    private static final Set<String> SAID = ConcurrentHashMap.newKeySet();
    /**
     * Runs the callbacks a phone's service would send from its own process: never inside the app's call,
     * where it may hold a lock that the callback wants. The one thread ends when there is nothing to tell.
     */
    private static final ThreadPoolExecutor LATER = oneThread();

    /** What a stand-in tells an app: it may fail as a binder call does. */
    interface Telling {
        void tell() throws Exception;
    }

    private Absent() {}

    /** Says once for each kind that an app asked for it. */
    static void once(String kind) {
        if (SAID.add(kind)) {
            Log.i(TAG, "the app asks for " + kind + ": none is offered");
        }
    }

    static void later(Telling telling) {
        LATER.execute(() -> {
            try {
                telling.tell();
            } catch (Exception error) {
                Log.w(TAG, "an answer about missing hardware was not taken", error);
            }
        });
    }

    private static ThreadPoolExecutor oneThread() {
        ThreadPoolExecutor one = new ThreadPoolExecutor(1, 1, 1, TimeUnit.SECONDS,
                new LinkedBlockingQueue<>());
        one.allowCoreThreadTimeOut(true);
        return one;
    }
}
