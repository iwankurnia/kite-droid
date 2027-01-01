package org.kitedroid.clock;

import android.app.Activity;
import android.app.AlarmManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;

/**
 * Sets, the first time it is opened: an exact alarm 45 s ahead, one it cancels again, one on a listener
 * after 3 s, a job to run at once and one every quarter of an hour.
 */
public final class MainActivity extends Activity {
    static final long AHEAD = 45_000;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        TextView text = new TextView(this);
        text.setTextSize(30);
        text.setText("Clock");
        setContentView(text);
        if (getSharedPreferences("clock", 0).getBoolean("set", false)) {
            return;
        }
        getSharedPreferences("clock", 0).edit().putBoolean("set", true).apply();
        AlarmManager alarms = getSystemService(AlarmManager.class);
        long due = System.currentTimeMillis() + AHEAD;
        say("exact may " + alarms.canScheduleExactAlarms());
        alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, due, ring("exact", due));
        alarms.set(AlarmManager.RTC_WAKEUP, due, ring("cancelled", due));
        alarms.cancel(ring("cancelled", 0));
        alarms.setExact(AlarmManager.RTC, System.currentTimeMillis() + 3_000, "listener",
                () -> say("listener rang"), null);

        JobScheduler jobs = getSystemService(JobScheduler.class);
        ComponentName work = new ComponentName(this, Work.class);
        jobs.schedule(new JobInfo.Builder(1, work).setMinimumLatency(1_000).build());
        jobs.schedule(new JobInfo.Builder(2, work).setPeriodic(900_000).setPersisted(false).build());
        say("pending " + (jobs.getPendingJob(1) != null) + " " + jobs.getAllPendingJobs().size());
        say("set");
    }

    private PendingIntent ring(String which, long due) {
        Intent intent = new Intent(this, Ring.class).setAction(which).putExtra("due", due);
        return PendingIntent.getBroadcast(this, 0, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    static void say(String what) {
        Log.i("clock", "clock " + what);
    }
}
