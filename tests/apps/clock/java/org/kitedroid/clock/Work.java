package org.kitedroid.clock;

import android.app.job.JobParameters;
import android.app.job.JobService;

public final class Work extends JobService {
    @Override
    public boolean onStartJob(JobParameters parameters) {
        MainActivity.say("job " + parameters.getJobId() + " ran");
        return false;
    }

    @Override
    public boolean onStopJob(JobParameters parameters) {
        return true;
    }
}
