package org.kitedroid.hello;

import android.app.Service;
import android.content.Intent;
import android.os.IBinder;

/** For the steps about services (M7). */
public class TickService extends Service {
    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
