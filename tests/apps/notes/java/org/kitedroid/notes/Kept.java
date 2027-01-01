package org.kitedroid.notes;

import android.app.Notification;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;

/** A foreground service, which stays. */
public final class Kept extends Service {
    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(9, new Notification.Builder(this, MainActivity.CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Service")
                .build());
        return START_NOT_STICKY;
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
