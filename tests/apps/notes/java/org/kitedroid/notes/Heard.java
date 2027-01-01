package org.kitedroid.notes;

import android.app.RemoteInput;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Bundle;

/** What a button's press brings. */
public final class Heard extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        Bundle reply = RemoteInput.getResultsFromIntent(intent);
        MainActivity.say("heard " + intent.getStringExtra("word")
                + (reply == null ? "" : " " + reply.getCharSequence("reply")));
    }
}
