package org.kitedroid.services;

import android.content.Intent;
import android.content.ComponentName;
import android.app.IServiceConnection;
import android.app.IApplicationThread;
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
    private final DrawingProcesses drawing;

    ActivityHandler(AppHolder app, DrawingProcesses drawing) {
        super(IActivityManager.class);
        this.app = app;
        this.drawing = drawing;
    }

    /** Services of the app's own come with M7; the web view's drawing process is the one there is. */
    int bindServiceInstance(IApplicationThread caller, IBinder token, Intent intent, String type,
            IServiceConnection connection, long flags, String instance) {
        ComponentName asked = intent.getComponent();
        boolean ofTheWebView = asked != null && asked.getPackageName().equals(WebViewHandler.PACKAGE)
                && asked.getClassName().startsWith(WebViewHandler.DRAWING_SERVICE);
        return ofTheWebView && drawing.bind(intent, instance, connection) ? 1 : 0;
    }

    boolean unbindService(IServiceConnection connection) {
        return drawing.unbind(connection);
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
