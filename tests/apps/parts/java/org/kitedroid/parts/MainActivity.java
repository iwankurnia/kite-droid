package org.kitedroid.parts;

import static org.kitedroid.parts.Parts.say;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.ServiceConnection;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;

/** One thing after the other, each with time for what it leads to; then the screen closes. */
public final class MainActivity extends Activity {
    private static final String PING = "org.kitedroid.parts.PING";

    private final ServiceConnection one = connection("one");
    private final ServiceConnection two = connection("two");
    private final BroadcastReceiver heard = receiver("heard");

    @SuppressWarnings("deprecation") // sendStickyBroadcast: apps still call it
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        Runnable[] steps = {
            () -> {
                startService(own(Parts.Started.class));
                startService(own(Parts.Started.class));
            },
            () -> stopService(own(Parts.Started.class)),
            () -> bind(one),
            () -> bind(two),
            () -> unbindService(one),
            () -> unbindService(two),
            () -> startService(own(Parts.Bound.class)),
            () -> bind(one),
            () -> unbindService(one),
            () -> bind(one),
            () -> {
                unbindService(one);
                stopService(own(Parts.Bound.class));
            },
            () -> startService(own(Parts.Cached.class)),
            () -> bindService(own(Parts.Cached.class), one, BIND_AUTO_CREATE),
            () -> unbindService(one),
            // This one does not hold the service.
            () -> bindService(own(Parts.Cached.class), one, 0),
            () -> stopService(own(Parts.Cached.class)),
            () -> unbindService(one),
            () -> startService(own(Parts.Other.class)),
            () -> stopService(own(Parts.Other.class)),
            () -> startForegroundService(own(Parts.Fore.class)),
            () -> {
                registerReceiver(heard, new IntentFilter(PING), RECEIVER_NOT_EXPORTED);
                sendBroadcast(ping("all"));
            },
            () -> sendBroadcast(ping("to us").setPackage(getPackageName())),
            () -> sendBroadcast(ping("by name").setClass(this, Parts.Declared.class)),
            () -> {
                unregisterReceiver(heard);
                ordered();
            },
            () -> {
                sendStickyBroadcast(new Intent("org.kitedroid.parts.STICKY").putExtra("word", "kept"));
                Intent kept = registerReceiver(
                        null, new IntentFilter("org.kitedroid.parts.STICKY"), RECEIVER_NOT_EXPORTED);
                say("sticky " + kept.getStringExtra("word"));
                say("battery " + registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED))
                        .getIntExtra("level", -1));
                try {
                    sendBroadcast(new Intent(Intent.ACTION_BOOT_COMPLETED));
                    say("boot completed was sent");
                } catch (SecurityException refused) {
                    say("boot completed refused");
                }
                registerReceiver(heard, new IntentFilter(PING), RECEIVER_NOT_EXPORTED);
            },
            this::pending,
            () -> send(pendingPing(1, PendingIntent.FLAG_IMMUTABLE, "fixed"), "immutable"),
            () -> send(pendingPing(2, PendingIntent.FLAG_MUTABLE, null), "mutable"),
            () -> {
                PendingIntent once = pendingPing(
                        3, PendingIntent.FLAG_ONE_SHOT | PendingIntent.FLAG_IMMUTABLE, "once");
                send(once, "first");
                send(once, "second");
            },
            () -> {
                PendingIntent gone = pendingPing(4, PendingIntent.FLAG_IMMUTABLE, "gone");
                gone.cancel();
                send(gone, "cancelled");
            },
            this::sendAndHear,
            () -> send(PendingIntent.getService(
                    this, 0, own(Parts.Started.class), PendingIntent.FLAG_IMMUTABLE), "service"),
            () -> stopService(own(Parts.Started.class)),
            () -> {
                unregisterReceiver(heard);
                say("done");
                startForegroundService(own(Parts.Keep.class));
                finish();
            },
        };
        Handler main = new Handler(Looper.getMainLooper());
        for (int i = 0; i < steps.length; i++) {
            main.postDelayed(steps[i], 100L * (i + 1));
        }
    }

    private Intent own(Class<?> part) {
        return new Intent(this, part);
    }

    private void bind(ServiceConnection connection) {
        bindService(own(Parts.Bound.class), connection, BIND_AUTO_CREATE);
    }

    private static ServiceConnection connection(String name) {
        return new ServiceConnection() {
            @Override
            public void onServiceConnected(ComponentName component, IBinder service) {
                say("connected " + name);
            }

            @Override
            public void onServiceDisconnected(ComponentName component) {
                say("disconnected " + name);
            }
        };
    }

    private static BroadcastReceiver receiver(String name) {
        return new BroadcastReceiver() {
            @Override
            public void onReceive(Context context, Intent intent) {
                say(name + " got " + intent.getStringExtra("word"));
            }
        };
    }

    private static Intent ping(String word) {
        return new Intent(PING).putExtra("word", word);
    }

    /** The higher priority first; it changes the result and ends the round. */
    private void ordered() {
        BroadcastReceiver second = receiver("second");
        BroadcastReceiver first = new BroadcastReceiver() {
            @Override
            public void onReceive(Context context, Intent intent) {
                say("first got " + getResultData());
                // It still has the say until it returns.
                unregisterReceiver(this);
                setResultData("changed");
                abortBroadcast();
            }
        };
        IntentFilter low = new IntentFilter("org.kitedroid.parts.ORDER");
        IntentFilter high = new IntentFilter("org.kitedroid.parts.ORDER");
        high.setPriority(5);
        registerReceiver(second, low, RECEIVER_NOT_EXPORTED);
        registerReceiver(first, high, RECEIVER_NOT_EXPORTED);
        sendOrderedBroadcast(new Intent("org.kitedroid.parts.ORDER").setPackage(getPackageName()), null,
                new BroadcastReceiver() {
                    @Override
                    public void onReceive(Context context, Intent intent) {
                        say("at the end " + getResultData());
                        unregisterReceiver(second);
                    }
                }, null, RESULT_OK, "begun", null);
    }

    private void pending() {
        PendingIntent made = pendingPing(9, PendingIntent.FLAG_IMMUTABLE, "a");
        say("asked again is the same " + made.equals(pendingPing(9, PendingIntent.FLAG_IMMUTABLE, "b")));
        say("another number is another "
                + !made.equals(pendingPing(8, PendingIntent.FLAG_IMMUTABLE, "a")));
        say("a mutable one is another "
                + !made.equals(pendingPing(9, PendingIntent.FLAG_MUTABLE, "a")));
        PendingIntent none = PendingIntent.getBroadcast(this, 7, ping("x").setPackage(getPackageName()),
                PendingIntent.FLAG_NO_CREATE | PendingIntent.FLAG_IMMUTABLE);
        say("none is made on asking " + (none == null));
    }

    private void sendAndHear() {
        try {
            pendingPing(5, PendingIntent.FLAG_IMMUTABLE, "heard of").send(
                    this, 0, null, (sent, intent, code, data, extras) -> say("finished"), null);
        } catch (PendingIntent.CanceledException cancelled) {
            say("refused");
        }
    }

    private PendingIntent pendingPing(int number, int flags, String word) {
        Intent intent = new Intent(PING).setPackage(getPackageName());
        if (word != null) {
            intent.putExtra("word", word);
        }
        return PendingIntent.getBroadcast(this, number, intent, flags);
    }

    /** With a word of the sender's, which only a mutable one takes. */
    private void send(PendingIntent pending, String name) {
        try {
            pending.send(this, 0, new Intent().putExtra("word", "filled"));
            say("sent " + name);
        } catch (PendingIntent.CanceledException cancelled) {
            say("refused " + name);
        }
    }
}
