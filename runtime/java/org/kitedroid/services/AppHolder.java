package org.kitedroid.services;

import android.app.AppOpsManager;
import android.content.pm.PackageManager;
import org.kitedroid.screens.ScreenStack;

/**
 * What the stand-ins know of the app: nothing until it is bound, then this one app. Set on the main thread,
 * read from any.
 */
final class AppHolder {
    private volatile InstalledApp app;
    private volatile ScreenStack screens;

    void hold(InstalledApp held) {
        if (app != null) {
            throw new IllegalStateException("this process has its app already");
        }
        app = held;
    }

    void hold(ScreenStack stack) {
        screens = stack;
    }

    /** Null before the app is bound: no code of the app's has run, so nobody asks for a screen. */
    ScreenStack screens() {
        return screens;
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

    /**
     * A {@code AppOpsManager.MODE_*}: what an operation may do for whoever asks. An operation that belongs to
     * no permission is as Android has it for a new app.
     */
    int opMode(int operation, int uid, String packageName) {
        InstalledApp held = runningAs(uid);
        if (held == null || !held.name().equals(packageName)) {
            return AppOpsManager.MODE_IGNORED;
        }
        String permission = AppOpsManager.opToPermission(operation);
        return permission == null
                ? AppOpsManager.opToDefaultMode(operation)
                : held.grants().opMode(permission);
    }
}
