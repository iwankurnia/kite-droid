package org.kitedroid.services;

import android.content.Context;
import android.permission.IPermissionManager;

/** The permission service: answers as {@link Grants} decides. */
final class PermissionHandler extends Handler {
    private final AppHolder app;

    PermissionHandler(AppHolder app) {
        super(IPermissionManager.class);
        this.app = app;
    }

    int checkPermission(String packageName, String permission, String device, int userId) {
        return AppHolder.answer(app.called(packageName), permission);
    }

    int checkUidPermission(int uid, String permission, int device) {
        return AppHolder.answer(app.runningAs(uid), permission);
    }

    boolean shouldShowRequestPermissionRationale(String packageName, String permission, int device,
            int userId) {
        InstalledApp held = app.called(packageName);
        return held != null && held.grants().explains(permission);
    }

    /** Left unanswered this would say 0, "granted" (T25). */
    int getPermissionRequestState(String packageName, String permission, int device) {
        InstalledApp held = app.called(packageName);
        return held == null
                ? Context.PERMISSION_REQUEST_STATE_UNREQUESTABLE
                : held.grants().requestState(permission);
    }
}
