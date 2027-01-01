package org.kitedroid.parts;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Handler;
import android.os.Binder;
import android.os.IBinder;
import android.os.Looper;
import android.util.Log;

/** The services and the receiver, and how all of them say what happens. */
public final class Parts {
    private Parts() {}

    static void say(String words) {
        Log.w("parts", "parts " + words);
    }

    public static class Started extends Service {
        String name() {
            return "started";
        }

        @Override
        public void onCreate() {
            say(name() + " create");
        }

        @Override
        public int onStartCommand(Intent intent, int flags, int startId) {
            say(name() + " start " + startId);
            return START_NOT_STICKY;
        }

        @Override
        public void onDestroy() {
            say(name() + " destroy");
        }

        @Override
        public IBinder onBind(Intent intent) {
            return null;
        }
    }

    public static final class Other extends Started {
        @Override
        String name() {
            return "other";
        }
    }

    public static final class Bound extends Started {
        @Override
        String name() {
            return "bound";
        }

        @Override
        public IBinder onBind(Intent intent) {
            say("bound bind");
            return new Binder();
        }

        @Override
        public boolean onUnbind(Intent intent) {
            say("bound unbind");
            return true;
        }

        @Override
        public void onRebind(Intent intent) {
            say("bound rebind");
        }
    }

    /** Does not ask to hear of the next to bind: its one answer is kept. */
    public static final class Cached extends Started {
        @Override
        String name() {
            return "cached";
        }

        @Override
        public IBinder onBind(Intent intent) {
            say("cached bind");
            return new Binder();
        }

        @Override
        public boolean onUnbind(Intent intent) {
            say("cached unbind");
            return false;
        }
    }

    public static final class Fore extends Started {
        @Override
        String name() {
            return "fore";
        }

        @Override
        public int onStartCommand(Intent intent, int flags, int startId) {
            getSystemService(NotificationManager.class).createNotificationChannel(
                    new NotificationChannel("c", "c", NotificationManager.IMPORTANCE_LOW));
            Notification shown = new Notification.Builder(this, "c")
                    .setContentTitle("Parts")
                    .build();
            startForeground(1, shown);
            say("fore in front as " + getForegroundServiceType());
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
    }

    /** At login, which an app hears of without a window: its screen waits until the person opens it. */
    public static final class Booted extends BroadcastReceiver {
        @Override
        public void onReceive(Context context, Intent intent) {
            say("booted");
            context.startForegroundService(new Intent(context, Keep.class));
            context.startActivity(
                    new Intent(context, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        }
    }

    /** Stays in front for some seconds, long enough to see that the app goes on without a window. */
    public static final class Keep extends Started {
        private static final long STAY = 8000;

        @Override
        String name() {
            return "keep";
        }

        @Override
        public int onStartCommand(Intent intent, int flags, int startId) {
            getSystemService(NotificationManager.class).createNotificationChannel(
                    new NotificationChannel("c", "c", NotificationManager.IMPORTANCE_LOW));
            startForeground(1, new Notification.Builder(this, "c").setContentTitle("Parts").build());
            say("keep in front");
            new Handler(Looper.getMainLooper()).postDelayed(this::stopSelf, STAY);
            return START_NOT_STICKY;
        }
    }

    public static final class Declared extends BroadcastReceiver {
        @Override
        public void onReceive(Context context, Intent intent) {
            say("declared got " + intent.getStringExtra("word"));
        }
    }
}
