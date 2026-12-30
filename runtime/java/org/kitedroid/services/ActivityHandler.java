package org.kitedroid.services;

import android.app.IActivityManager;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.IBinder;
import java.util.List;

/**
 * The activity service, as far as who may do what: {@code Context.checkSelfPermission} asks here, and an
 * unanswered call would say 0, "granted". Screens are the activity task service's ({@link TaskHandler}).
 */
final class ActivityHandler extends Handler {
    private final AppHolder app;

    ActivityHandler(AppHolder app) {
        super(IActivityManager.class);
        this.app = app;
    }

    int checkPermission(String permission, int pid, int uid) {
        return AppHolder.answer(app.runningAs(uid), permission);
    }

    int checkPermissionForDevice(String permission, int pid, int uid, int device) {
        return AppHolder.answer(app.runningAs(uid), permission);
    }

    /** An app may open its own providers' addresses; there is nothing else it was ever handed. */
    int checkUriPermission(Uri uri, int pid, int uid, int mode, int userId, IBinder caller) {
        return ownUri(uri, uid);
    }

    int checkContentUriPermissionFull(Uri uri, int pid, int uid, int mode, int userId) {
        return ownUri(uri, uid);
    }

    int[] checkUriPermissions(List<?> uris, int pid, int uid, int mode, int userId, IBinder caller) {
        return uris.stream().mapToInt(uri -> ownUri((Uri) uri, uid)).toArray();
    }

    private int ownUri(Uri uri, int uid) {
        InstalledApp held = app.runningAs(uid);
        return held != null && held.provider(uri.getAuthority()) != null
                ? PackageManager.PERMISSION_GRANTED
                : PackageManager.PERMISSION_DENIED;
    }
}
