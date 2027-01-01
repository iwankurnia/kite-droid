package org.kitedroid.services;

import android.app.AlarmManager;
import android.app.IAlarmListener;
import android.app.IAlarmManager;
import android.app.PendingIntent;
import android.os.WorkSource;

/** {@code AlarmManager}. The times themselves are the desktop side's to watch ({@link Alarms}). */
final class AlarmHandler extends Handler {
    private final AppHolder app;
    private final Alarms alarms;

    AlarmHandler(AppHolder app, Alarms alarms) {
        super(IAlarmManager.class);
        this.app = app;
        this.alarms = alarms;
    }

    void set(String packageName, int type, long at, long window, long every, int flags,
            PendingIntent operation, IAlarmListener listener, String tag, WorkSource source,
            AlarmManager.AlarmClockInfo clock) {
        if (app.called(packageName) != null) {
            alarms.set(type, at, window, every, operation, listener, clock);
        }
    }

    void remove(PendingIntent operation, IAlarmListener listener) {
        alarms.remove(operation, listener);
    }

    void removeAll(String packageName) {
        if (app.called(packageName) != null) {
            alarms.removeAll();
        }
    }

    boolean canScheduleExactAlarms(String packageName) {
        return alarms.mayBeExact();
    }

    boolean hasScheduleExactAlarm(String packageName, int user) {
        return alarms.mayBeExact();
    }

    AlarmManager.AlarmClockInfo getNextAlarmClock(int user) {
        return alarms.next();
    }
}
