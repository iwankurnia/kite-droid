package org.kitedroid.clock;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

public final class Ring extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        long late = System.currentTimeMillis() - intent.getLongExtra("due", 0);
        MainActivity.say("rang " + intent.getAction() + " late " + late);
    }
}
