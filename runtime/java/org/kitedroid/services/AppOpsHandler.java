package org.kitedroid.services;

import android.app.AppOpsManager;
import android.app.SyncNotedAppOp;
import android.content.AttributionSource;
import android.content.AttributionSourceState;
import android.os.IBinder;
import com.android.internal.app.IAppOpsService;

/**
 * The service behind {@code AppOpsManager}: what the owner of a phone would see switched on or off for this
 * app. Unanswered, every operation reads as 0, "allowed" (T62).
 *
 * <p>There are three kinds. An operation that belongs to a permission follows {@link Grants}, and one that
 * the owner switches on in the settings is off. The rest are as Android has them for a new app. Asking,
 * noting and starting an operation give the same answer.
 */
final class AppOpsHandler extends Handler {
    private final AppHolder app;

    AppOpsHandler(AppHolder app) {
        super(IAppOpsService.class);
        this.app = app;
    }

    int checkOperation(int code, int uid, String packageName) {
        return app.opMode(code, uid, packageName);
    }

    int checkOperationForDevice(int code, int uid, String packageName) {
        return app.opMode(code, uid, packageName);
    }

    int checkOperationRaw(int code, int uid, String packageName) {
        return app.opMode(code, uid, packageName);
    }

    int checkOperationRawForDevice(int code, int uid, String packageName) {
        return app.opMode(code, uid, packageName);
    }

    int checkAudioOperation(int code, int usage, int uid, String packageName) {
        return app.opMode(code, uid, packageName);
    }

    SyncNotedAppOp noteOperation(int code, int uid, String packageName, String tag) {
        return noted(code, uid, packageName, tag);
    }

    SyncNotedAppOp noteOperationForDevice(int code, int uid, String packageName, String tag) {
        return noted(code, uid, packageName, tag);
    }

    SyncNotedAppOp startOperation(IBinder client, int code, int uid, String packageName, String tag) {
        return noted(code, uid, packageName, tag);
    }

    SyncNotedAppOp startOperationForDevice(IBinder client, int code, int uid, String packageName,
            String tag) {
        return noted(code, uid, packageName, tag);
    }

    /* On behalf of another: there is no other app, so the one asked about is the last of the chain. */

    SyncNotedAppOp noteProxyOperation(int code, AttributionSource source) {
        return noted(code, source);
    }

    SyncNotedAppOp startProxyOperation(IBinder client, int code, AttributionSource source) {
        return noted(code, source);
    }

    SyncNotedAppOp noteProxyOperationWithState(int code, AttributionSourceState source) {
        return noted(code, source);
    }

    SyncNotedAppOp startProxyOperationWithState(IBinder client, int code, AttributionSourceState source) {
        return noted(code, source);
    }

    int checkPackage(int uid, String packageName) {
        InstalledApp held = app.runningAs(uid);
        return held != null && held.name().equals(packageName)
                ? AppOpsManager.MODE_ALLOWED
                : AppOpsManager.MODE_ERRORED;
    }

    /** Unanswered this would be operation 0, the approximate location. */
    int permissionToOpCode(String permission) {
        return AppOpsManager.permissionToOpCode(permission);
    }

    private SyncNotedAppOp noted(int code, int uid, String packageName, String tag) {
        return new SyncNotedAppOp(app.opMode(code, uid, packageName), code, tag, packageName);
    }

    private SyncNotedAppOp noted(int code, AttributionSource source) {
        AttributionSource asked = source.getNext() == null ? source : source.getNext();
        return noted(code, asked.getUid(), asked.getPackageName(), asked.getAttributionTag());
    }

    private SyncNotedAppOp noted(int code, AttributionSourceState source) {
        AttributionSourceState asked =
                source.next == null || source.next.length == 0 ? source : source.next[0];
        return noted(code, asked.uid, asked.packageName, asked.attributionTag);
    }
}
