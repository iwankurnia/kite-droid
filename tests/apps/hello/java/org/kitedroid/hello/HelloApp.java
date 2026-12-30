package org.kitedroid.hello;

import android.app.Application;
import android.content.SharedPreferences;
import android.os.Looper;
import android.util.Log;

/**
 * Says when it is made, and saves a setting from a second thread with somebody listening: Android tells that
 * listener on the main thread, through a handler an app started the wrong way does not have (T11).
 */
public class HelloApp extends Application {
    static final String TAG = "hello";

    /** A field, or the listener would be collected: the preferences hold it weakly. */
    private SharedPreferences.OnSharedPreferenceChangeListener listener;

    @Override
    public void onCreate() {
        super.onCreate();
        Log.i(TAG, "application: " + getString(R.string.greeting));
        SharedPreferences saved = getSharedPreferences("notes", MODE_PRIVATE);
        listener = (preferences, key) -> Log.i(TAG, "told of " + key + " on the main thread: "
                + Looper.getMainLooper().isCurrentThread());
        saved.registerOnSharedPreferenceChangeListener(listener);
        Thread other = new Thread(() -> {
            boolean kept = saved.edit().putString("greeting", "kept").commit();
            Log.i(TAG, "saved from a second thread: " + kept);
        }, "saver");
        other.start();
        try {
            other.join();
        } catch (InterruptedException error) {
            throw new IllegalStateException(error);
        }
    }
}
