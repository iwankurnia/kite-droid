package org.kitedroid.services;

import android.app.ActivityManager;
import android.app.IActivityClientController;
import android.app.IRequestFinishCallback;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.os.Bundle;
import android.os.IBinder;
import android.os.PersistableBundle;
import android.os.RemoteException;
import android.window.SizeConfigurationBuckets;
import org.kitedroid.Parcels;
import org.kitedroid.screens.ScreenStack;

/**
 * What an activity tells and asks the system about itself. Android gets this interface from the activity
 * task service. Unanswered it would say that every activity is the root of task 0 and wants to be in
 * landscape.
 */
final class ClientHandler extends Handler {
    private final AppHolder app;

    ClientHandler(AppHolder app) {
        super(IActivityClientController.class);
        this.app = app;
    }

    void setTaskDescription(IBinder token, ActivityManager.TaskDescription description) {
        ScreenStack screens = app.screens();
        if (screens != null && description != null) {
            screens.describe(token, description.getLabel(), description.getPrimaryColor());
        }
    }

    boolean finishActivity(IBinder token, int resultCode, Intent data, int finishTask) {
        ScreenStack screens = app.screens();
        return screens != null && screens.finish(token, resultCode, data, finishTask);
    }

    boolean finishActivityAffinity(IBinder token) {
        ScreenStack screens = app.screens();
        return screens != null && screens.finishAffinity(token);
    }

    void finishSubActivity(IBinder token, String resultWho, int requestCode) {
        ScreenStack screens = app.screens();
        if (screens != null) {
            screens.finishChild(token, requestCode);
        }
    }

    boolean navigateUpTo(IBinder token, Intent up, String type, int resultCode, Intent data) {
        ScreenStack screens = app.screens();
        return screens != null && screens.navigateUp(token, up, resultCode, data);
    }

    boolean moveActivityTaskToBack(IBinder token, boolean nonRoot) {
        ScreenStack screens = app.screens();
        return screens != null && screens.moveToBack(token, nonRoot);
    }

    /** Back that nothing in the app took: the screen closes. */
    void onBackPressed(IBinder token, IRequestFinishCallback callback) throws RemoteException {
        ScreenStack screens = app.screens();
        if (screens == null || !screens.backAtFirst(token)) {
            callback.requestFinish();
        }
    }

    /**
     * A phone's system server keeps what a stopped screen saved, and so it must pass through a parcel. It is
     * sent through one here too, so that what cannot is found out here as there. The screens keep it for when
     * the app was ended and is started again ({@code start/States}).
     */
    void activityStopped(IBinder token, Bundle state, PersistableBundle persistentState) {
        Parcels.send(state);
        Parcels.send(persistentState);
        ScreenStack screens = app.screens();
        if (screens != null) {
            screens.stopped(token, state, persistentState);
        }
    }

    void reportSizeConfigurations(IBinder token, SizeConfigurationBuckets sizes) {
        ScreenStack screens = app.screens();
        if (screens != null) {
            screens.sizes(token, sizes);
        }
    }

    boolean isTopOfTask(IBinder token) {
        ScreenStack screens = app.screens();
        return screens != null && screens.isTopOfTask(token);
    }

    boolean willActivityBeVisible(IBinder token) {
        ScreenStack screens = app.screens();
        return screens != null && screens.isOnTop(token);
    }

    int getTaskForActivity(IBinder token, boolean onlyRoot) {
        ScreenStack screens = app.screens();
        return screens == null ? -1 : screens.taskNumber(token, onlyRoot);
    }

    ComponentName getCallingActivity(IBinder token) {
        ScreenStack screens = app.screens();
        return screens == null ? null : screens.caller(token);
    }

    String getCallingPackage(IBinder token) {
        ComponentName caller = getCallingActivity(token);
        return caller == null ? null : caller.getPackageName();
    }

    void setRequestedOrientation(IBinder token, int orientation) {
        ScreenStack screens = app.screens();
        if (screens != null) {
            screens.orientation(token, orientation);
        }
    }

    int getRequestedOrientation(IBinder token) {
        ScreenStack screens = app.screens();
        return screens == null ? ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED : screens.orientation(token);
    }

    /* Where a screen was started from: always from within. */

    int getLaunchedFromUid(IBinder token) {
        return InstalledApp.UID;
    }

    String getLaunchedFromPackage(IBinder token) {
        InstalledApp held = app.get();
        return held == null ? null : held.name();
    }
}
