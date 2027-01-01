package org.kitedroid.services;

import android.app.job.IJobScheduler;
import android.app.job.JobInfo;
import android.content.pm.ParceledListSlice;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Map;

/** {@code JobScheduler} ({@link Jobs}). Work queued to a job ({@code enqueue}) is not taken. */
final class JobHandler extends Handler {
    private final Jobs jobs;

    JobHandler(Jobs jobs) {
        super(IJobScheduler.class);
        this.jobs = jobs;
    }

    int schedule(String namespace, JobInfo job) {
        return jobs.schedule(namespace, job);
    }

    void cancel(String namespace, int id) {
        jobs.cancel(namespace, id);
    }

    void cancelAll() {
        jobs.cancelAll(null, true);
    }

    void cancelAllInNamespace(String namespace) {
        jobs.cancelAll(namespace, false);
    }

    JobInfo getPendingJob(String namespace, int id) {
        return jobs.pending(namespace, id);
    }

    @SuppressWarnings("rawtypes")
    ParceledListSlice getAllPendingJobsInNamespace(String namespace) {
        return new ParceledListSlice<>(new ArrayList<>(jobs.all(namespace, false).values()));
    }

    @SuppressWarnings("rawtypes")
    Map getAllPendingJobs() {
        Map<String, ParceledListSlice<JobInfo>> found = new LinkedHashMap<>();
        jobs.byNamespace().forEach((name, its) -> found.put(name, new ParceledListSlice<>(its)));
        return found;
    }
}
