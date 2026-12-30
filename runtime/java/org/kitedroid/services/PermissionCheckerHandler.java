package org.kitedroid.services;

import android.app.AppOpsManager;
import android.content.AttributionSourceState;
import android.content.Context;
import android.content.PermissionChecker;
import android.permission.IPermissionChecker;

/** The other way Android's own code asks about a permission; without an answer it reads "granted". */
final class PermissionCheckerHandler extends Handler {
    private final AppHolder app;

    PermissionCheckerHandler(AppHolder app) {
        super(IPermissionChecker.class);
        this.app = app;
    }

    int checkPermission(String permission, AttributionSourceState source, String message,
            boolean forDataDelivery, boolean startDataDelivery, boolean fromDatasource, int attributedOp) {
        InstalledApp held = app.runningAs(source.uid);
        if (held == null) {
            return PermissionChecker.PERMISSION_HARD_DENIED;
        }
        return switch (held.grants().requestState(permission)) {
            case Context.PERMISSION_REQUEST_STATE_GRANTED -> PermissionChecker.PERMISSION_GRANTED;
            case Context.PERMISSION_REQUEST_STATE_REQUESTABLE -> PermissionChecker.PERMISSION_SOFT_DENIED;
            default -> PermissionChecker.PERMISSION_HARD_DENIED;
        };
    }

    int checkOp(int op, AttributionSourceState source) {
        return switch (app.opMode(op, source.uid, source.packageName)) {
            case AppOpsManager.MODE_ALLOWED -> PermissionChecker.PERMISSION_GRANTED;
            case AppOpsManager.MODE_ERRORED -> PermissionChecker.PERMISSION_HARD_DENIED;
            default -> PermissionChecker.PERMISSION_SOFT_DENIED;
        };
    }
}
