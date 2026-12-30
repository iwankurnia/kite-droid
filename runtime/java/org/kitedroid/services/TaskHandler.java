package org.kitedroid.services;

import android.app.ActivityManager;
import android.app.IActivityTaskManager;
import android.app.IApplicationThread;
import android.content.Intent;
import android.os.IBinder;
import org.kitedroid.screens.ScreenStack;

/**
 * The activity task service: starting activities, for the app's own alone (M4.5 adds the outside). What a
 * screen asks about itself goes to {@link ClientHandler}.
 */
final class TaskHandler extends Handler {
    private final AppHolder app;

    TaskHandler(AppHolder app) {
        super(IActivityTaskManager.class);
        this.app = app;
    }

    int startActivity(IApplicationThread caller, String callingPackage, String feature, Intent intent,
            String type, IBinder resultTo, String resultWho, int requestCode) {
        ScreenStack screens = app.screens();
        return screens == null
                ? ActivityManager.START_INTENT_NOT_RESOLVED
                : screens.start(intent, type, resultTo, resultWho, requestCode);
    }

    /** Several at once, each on top of the last; the first that cannot be started ends it. */
    int startActivities(IApplicationThread caller, String callingPackage, String feature, Intent[] intents,
            String[] types, IBinder resultTo) {
        int said = ActivityManager.START_SUCCESS;
        for (int i = 0; i < intents.length && said >= ActivityManager.START_SUCCESS; i++) {
            said = startActivity(caller, callingPackage, feature, intents[i], types[i], resultTo, null, -1);
        }
        return said;
    }
}
