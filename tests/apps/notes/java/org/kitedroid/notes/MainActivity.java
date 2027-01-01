package org.kitedroid.notes;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.RemoteInput;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;

/** At its start it posts a message with two buttons and a progress; a press on the message opens it anew. */
public final class MainActivity extends Activity {
    static final String CHANNEL = "messages";

    @SuppressWarnings("deprecation") // Action.Builder with a number: the other takes a class javac trips on
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        TextView text = new TextView(this);
        text.setTextSize(30);
        setContentView(text);
        if (getIntent().getBooleanExtra("pressed", false)) {
            text.setText("Opened by a press");
            say("opened by a press");
            startForegroundService(new Intent(this, Kept.class));
            return;
        }
        text.setText("Posting");
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(
                new NotificationChannel(CHANNEL, "Messages", NotificationManager.IMPORTANCE_DEFAULT));

        Bitmap picture = Bitmap.createBitmap(600, 300, Bitmap.Config.ARGB_8888);
        picture.eraseColor(Color.RED);
        PendingIntent open = PendingIntent.getActivity(this, 1,
                new Intent(this, MainActivity.class).putExtra("pressed", true),
                PendingIntent.FLAG_IMMUTABLE);
        PendingIntent mark = PendingIntent.getBroadcast(this, 2,
                new Intent(this, Heard.class).putExtra("word", "marked"), PendingIntent.FLAG_IMMUTABLE);
        PendingIntent answer = PendingIntent.getBroadcast(this, 3,
                new Intent(this, Heard.class).putExtra("word", "answered"), PendingIntent.FLAG_MUTABLE);
        Notification.Builder message = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("<b>Apple</b>")
                .setContentText("A < B & \u202etext")
                .setContentIntent(open)
                .addAction(new Notification.Action.Builder(0, "Mark", mark).build())
                .addAction(new Notification.Action.Builder(0, "Reply", answer)
                        .addRemoteInput(new RemoteInput.Builder("reply").build())
                        .build());
        message.getExtras().putParcelable(Notification.EXTRA_PICTURE, picture);
        manager.notify(1, message.build());
        manager.notify("copy", 2, new Notification.Builder(this, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("Copying")
                .setProgress(200, 80, false)
                .build());
        say("posted");
    }

    static void say(String words) {
        Log.w("notes", "notes " + words);
    }
}
