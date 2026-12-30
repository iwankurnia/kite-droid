package org.kitedroid.services;

import android.content.pm.PackageManager;

/**
 * What the stand-ins know of the app: nothing until it is bound, then this one app. Set on the main thread,
 * read from any.
 */
final class AppHolder {
    private volatile InstalledApp app;

    void hold(InstalledApp held) {
        if (app != null) {
            throw new IllegalStateException("this process has its app already");
        }
        app = held;
    }

    /** Null before the app is bound. */
    InstalledApp get() {
        return app;
    }

    /** The app, if this is its package name; otherwise null. */
    InstalledApp called(String packageName) {
        InstalledApp held = app;
        return held != null && held.name().equals(packageName) ? held : null;
    }

    /** The app, if it is what runs as that number; otherwise null. */
    InstalledApp runningAs(int uid) {
        return uid == InstalledApp.UID ? app : null;
    }

    /** {@code PackageManager.PERMISSION_GRANTED} or {@code _DENIED}, for whoever asks. */
    static int answer(InstalledApp held, String permission) {
        return held != null && held.grants().holds(permission)
                ? PackageManager.PERMISSION_GRANTED
                : PackageManager.PERMISSION_DENIED;
    }
}
