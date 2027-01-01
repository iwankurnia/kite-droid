package org.kitedroid.services;

import android.app.AlarmManager;
import android.app.IAlarmCompleteListener;
import android.app.IAlarmListener;
import android.app.PendingIntent;
import android.content.IIntentSender;
import android.content.Intent;
import android.os.IBinder;
import android.os.RemoteException;
import android.os.SystemClock;
import android.util.Log;
import java.util.HashMap;
import java.util.Iterator;
import java.util.Map;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/** The app's alarms: those with a pending intent are written down, those with a listener are not. */
final class Alarms {
    private static final String TAG = "kite-droid";
    /** As the desktop's side allows (schedule.py). */
    private static final int AT_MOST = 100;
    private static final long DAY = 24 * 60 * 60 * 1000;

    private record Listener(IAlarmListener asked, long every) {}

    private final Schedules schedules;
    private final PendingIntents pending;
    /** The senders of this process, and the listeners, by token. */
    private final Map<String, IIntentSender> live = new HashMap<>();
    private final Map<String, Listener> listeners = new HashMap<>();
    private final Map<IBinder, String> named = new HashMap<>();
    private int names;
    private boolean exact = true;

    Alarms(Schedules schedules, PendingIntents pending) {
        this.schedules = schedules;
        this.pending = pending;
    }

    synchronized void exact(boolean may) {
        exact = may;
    }

    synchronized boolean mayBeExact() {
        return exact;
    }

    synchronized void set(int type, long at, long window, long every, PendingIntent operation,
            IAlarmListener listener, AlarmManager.AlarmClockInfo clock) {
        if (window == 0 && listener == null && !exact) {
            throw new SecurityException("Caller needs SCHEDULE_EXACT_ALARM or USE_EXACT_ALARM to set "
                    + "exact alarms.");
        }
        String token = tokenOf(operation, listener, true);
        if (token == null) {
            return;
        }
        boolean wall = type == AlarmManager.RTC || type == AlarmManager.RTC_WAKEUP;
        if (listener != null) {
            if (listeners.size() >= AT_MOST && !listeners.containsKey(token)) {
                return;
            }
            listeners.put(token, new Listener(listener, every));
        } else {
            IIntentSender sender = operation.getTarget();
            JSONObject entries = schedules.entries(Schedules.ALARMS);
            if (entries.length() >= AT_MOST && !entries.has(token)) {
                dropPassed(entries);
                if (entries.length() >= AT_MOST) {
                    return;
                }
            }
            live.put(token, sender);
            try {
                JSONObject one = new JSONObject()
                        .put("intent", pending.kept(sender, null, Integer.MAX_VALUE))
                        .put("due", wall ? at
                                : at - SystemClock.elapsedRealtime() + System.currentTimeMillis())
                        .put("every", every);
                if (clock != null) {
                    one.put("clock", clock.getTriggerTime());
                }
                entries.put(token, one);
            } catch (JSONException impossible) {
                throw new IllegalStateException(impossible);
            }
            schedules.write();
        }
        schedules.send(Message.event("alarm")
                .with("token", token)
                .with("wall", wall)
                .with("at", wall ? at : at - SystemClock.elapsedRealtime())
                .with("window", window)
                .with("every", every)
                .with("live", listener != null));
    }

    /** Alarms long past that never rang, as when the desktop's side has lost its plan. */
    private static void dropPassed(JSONObject entries) {
        long passed = System.currentTimeMillis() - DAY;
        for (Iterator<String> all = entries.keys(); all.hasNext(); ) {
            JSONObject one = entries.optJSONObject(all.next());
            if (one == null || one.optLong("every") <= 0 && one.optLong("due") < passed) {
                all.remove();
            }
        }
    }

    synchronized void remove(PendingIntent operation, IAlarmListener listener) {
        String token = tokenOf(operation, listener, false);
        if (token != null) {
            forget(token);
            schedules.send(Message.event("unschedule").with("token", token).with("jobs", false));
        }
    }

    synchronized void removeAll() {
        live.clear();
        listeners.clear();
        JSONObject entries = schedules.entries(Schedules.ALARMS);
        named.clear();
        for (Iterator<String> all = entries.keys(); all.hasNext(); ) {
            all.next();
            all.remove();
        }
        schedules.write();
        schedules.send(Message.event("unschedule").with("token", "").with("jobs", false));
    }

    /** The next alarm that the person is to see, as a clock app sets them. */
    synchronized AlarmManager.AlarmClockInfo next() {
        JSONObject entries = schedules.entries(Schedules.ALARMS);
        long next = Long.MAX_VALUE;
        for (Iterator<String> all = entries.keys(); all.hasNext(); ) {
            next = Math.min(next, entries.optJSONObject(all.next()).optLong("clock", Long.MAX_VALUE));
        }
        return next == Long.MAX_VALUE ? null : new AlarmManager.AlarmClockInfo(next, null);
    }

    synchronized void ring(String token) {
        Listener listener = listeners.get(token);
        if (listener != null) {
            if (listener.every() <= 0) {
                listeners.remove(token);
                named.values().remove(token);
            }
            try {
                listener.asked().doAlarm(new IAlarmCompleteListener.Stub() {
                    @Override
                    public void alarmComplete(IBinder who) {}
                });
            } catch (RemoteException | RuntimeException error) {
                Log.w(TAG, "an alarm's listener failed", error);
            }
            return;
        }
        JSONObject one = schedules.entries(Schedules.ALARMS).optJSONObject(token);
        if (one == null) {
            return;
        }
        IIntentSender sender = live.get(token);
        if (sender == null) {
            PendingIntents.Kept kept = pending.restored(one.optString("intent"));
            sender = kept == null ? null : kept.sender();
        }
        if (one.optLong("every") <= 0) {
            forget(token);
        }
        if (sender != null) {
            pending.send(sender, 0, new Intent().putExtra(Intent.EXTRA_ALARM_COUNT, 1), null);
        }
    }

    private void forget(String token) {
        live.remove(token);
        listeners.remove(token);
        named.values().remove(token);
        schedules.entries(Schedules.ALARMS).remove(token);
        schedules.write();
    }

    /** Null where there is nothing to name; with {@code make} a new listener gets a name. */
    private String tokenOf(PendingIntent operation, IAlarmListener listener, boolean make) {
        if (listener != null) {
            IBinder binder = listener.asBinder();
            if (make) {
                return named.computeIfAbsent(binder, one -> Schedules.token('l', "" + names++));
            }
            return named.get(binder);
        }
        String key = operation == null ? null : pending.key(operation.getTarget());
        return key == null ? null : Schedules.token('a', key);
    }
}
