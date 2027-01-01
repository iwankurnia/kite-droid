package org.kitedroid.services;

import android.app.ActivityManager;
import android.app.ContentProviderHolder;
import android.app.Notification;
import android.app.Service;
import android.content.IIntentReceiver;
import android.content.IIntentSender;
import android.content.IntentFilter;
import android.os.Bundle;
import android.os.Debug;
import android.content.Intent;
import android.content.ComponentName;
import android.app.IServiceConnection;
import android.app.IApplicationThread;
import android.app.IActivityManager;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.IBinder;
import android.os.Process;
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
    private final ServiceRunner services;
    private final Broadcasts broadcasts;
    /** Of the app's pending intents; its notifications carry them. */
    final PendingIntents pending;

    ActivityHandler(AppHolder app, DrawingProcesses drawing, SharedFiles files, ServiceRunner services,
            Broadcasts broadcasts) {
        super(IActivityManager.class);
        this.app = app;
        this.drawing = drawing;
        this.files = files;
        this.services = services;
        this.broadcasts = broadcasts;
        this.pending = new PendingIntents(app, services, broadcasts);
    }

    /** The app's own providers are in its process already; ours of the picked files is asked for here. */
    ContentProviderHolder getContentProvider(IApplicationThread caller, String opPackage, String name,
            int userId, boolean stable) {
        return files != null ? files.provider(name) : null;
    }

    /** One entry for each that is asked about: a web view reads the first and ends the app where none is. */
    Debug.MemoryInfo[] getProcessMemoryInfo(int[] pids) {
        Debug.MemoryInfo[] found = new Debug.MemoryInfo[pids.length];
        for (int i = 0; i < found.length; i++) {
            found[i] = new Debug.MemoryInfo();
            if (pids[i] == Process.myPid()) {
                Debug.getMemoryInfo(found[i]);
            }
        }
        return found;
    }

    /* Services: the web view's drawing process is a box of its own, the app's run in its one process. */

    ComponentName startService(IApplicationThread caller, Intent service, String type,
            boolean requireForeground, String callingPackage, String featureId, int userId) {
        return services.start(service);
    }

    int stopService(IApplicationThread caller, Intent service, String type, int userId) {
        return services.stop(service);
    }

    boolean stopServiceToken(ComponentName className, IBinder token, int startId) {
        return services.stopItself(className, startId);
    }

    int bindServiceInstance(IApplicationThread caller, IBinder token, Intent intent, String type,
            IServiceConnection connection, long flags, String instance) {
        ComponentName asked = intent.getComponent();
        if (asked != null && asked.getPackageName().equals(WebViewHandler.PACKAGE)
                && asked.getClassName().startsWith(WebViewHandler.DRAWING_SERVICE)) {
            return drawing.bind(intent, instance, connection) ? 1 : 0;
        }
        return services.bind(intent, connection, flags);
    }

    boolean unbindService(IServiceConnection connection) {
        return drawing.unbind(connection) || services.unbind(connection);
    }

    void publishService(IBinder token, IBinder bindToken, IBinder service) {
        services.published(token, bindToken, service);
    }

    void unbindFinished(IBinder token, IBinder bindToken) {
        services.unbound(token, bindToken);
    }

    void serviceDoneExecuting(IBinder token, int type, int startId, int result) {
        services.done(token, type, result);
    }

    void setServiceForeground(ComponentName className, IBinder token, int id, Notification notification,
            int flags, int type) {
        services.foreground(className, id, notification, type,
                (flags & Service.STOP_FOREGROUND_DETACH) != 0);
    }

    int getForegroundServiceType(ComponentName className, IBinder token) {
        return services.foregroundType(className);
    }

    /* Broadcasts. */

    Intent registerReceiverWithFeature(IApplicationThread caller, String callerPackage, String featureId,
            String receiverId, IIntentReceiver receiver, IntentFilter filter, String permission,
            int userId, int flags) {
        return broadcasts.register(receiver, filter);
    }

    void unregisterReceiver(IIntentReceiver receiver) {
        broadcasts.unregister(receiver);
    }

    int broadcastIntentWithFeature(IApplicationThread caller, String featureId, Intent intent, String type,
            IIntentReceiver resultTo, int resultCode, String resultData, Bundle resultExtras,
            String[] required, String[] excluded, String[] excludedPackages, int appOp, Bundle options,
            boolean serialized, boolean sticky, int userId) {
        broadcasts.send(intent, type, resultTo, resultCode, resultData, resultExtras, serialized, sticky);
        return 0;
    }

    void unbroadcastIntent(IApplicationThread caller, Intent intent, int userId) {
        broadcasts.forget(intent);
    }

    void finishReceiver(IBinder who, int resultCode, String resultData, Bundle resultExtras,
            boolean abort, int flags) {
        broadcasts.finished(who, resultCode, resultData, resultExtras, abort);
    }

    /* Pending intents. */

    IIntentSender getIntentSenderWithFeature(int type, String packageName, String featureId, IBinder token,
            String resultWho, int requestCode, Intent[] intents, String[] types, int flags, Bundle options,
            int userId) {
        return pending.get(type, packageName, resultWho, requestCode, intents, types, flags, options);
    }

    int sendIntentSender(IApplicationThread caller, IIntentSender target, IBinder allowlist, int code,
            Intent intent, String type, IIntentReceiver finished, String permission, Bundle options) {
        return pending.send(target, code, intent, finished);
    }

    void cancelIntentSender(IIntentSender sender) {
        pending.cancel(sender);
    }

    ActivityManager.PendingIntentInfo getInfoForIntentSender(IIntentSender sender) {
        return pending.info(sender);
    }

    /** Left unanswered, a location or USB request with a pending intent is refused as aimed at nobody. */
    boolean isIntentSenderTargetedToPackage(IIntentSender sender) {
        return pending.isTargeted(sender);
    }

    boolean isIntentSenderAnActivity(IIntentSender sender) {
        return pending.isActivity(sender);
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
