package org.kitedroid.services;

import android.app.ContentProviderHolder;
import android.content.Intent;
import android.content.ComponentName;
import android.app.IServiceConnection;
import android.app.IApplicationThread;
import android.app.IActivityManager;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.IBinder;
import java.util.List;
import org.kitedroid.files.PickedFiles;
import org.kitedroid.files.SharedFiles;

/**
 * The activity service, as far as who may do what: {@code Context.checkSelfPermission} asks here, and an
 * unanswered call would say 0, "granted". Screens are the activity task service's ({@link TaskHandler}).
 */
final class ActivityHandler extends Handler {
    private final AppHolder app;
    private final DrawingProcesses drawing;

    private final SharedFiles files;

    ActivityHandler(AppHolder app, DrawingProcesses drawing, SharedFiles files) {
        super(IActivityManager.class);
        this.app = app;
        this.drawing = drawing;
        this.files = files;
    }

    /** The app's own providers are in its process already; ours of the picked files is asked for here. */
    ContentProviderHolder getContentProvider(IApplicationThread caller, String opPackage, String name,
            int userId, boolean stable) {
        return files != null && PickedFiles.AUTHORITY.equals(name) ? files.provider() : null;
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

    /** An app may open its own providers' addresses, and the picked files as far as it was given them. */
    int checkUriPermission(Uri uri, int pid, int uid, int mode, int userId, IBinder caller) {
        return mayOpen(uri, uid, mode);
    }

    int checkContentUriPermissionFull(Uri uri, int pid, int uid, int mode, int userId) {
        return mayOpen(uri, uid, mode);
    }

    int[] checkUriPermissions(List<?> uris, int pid, int uid, int mode, int userId, IBinder caller) {
        return uris.stream().mapToInt(uri -> mayOpen((Uri) uri, uid, mode)).toArray();
    }

    private int mayOpen(Uri uri, int uid, int mode) {
        InstalledApp held = app.runningAs(uid);
        boolean may = held != null
                && (held.provider(uri.getAuthority()) != null || files != null && files.allows(uri, mode));
        return may ? PackageManager.PERMISSION_GRANTED : PackageManager.PERMISSION_DENIED;
    }
}
