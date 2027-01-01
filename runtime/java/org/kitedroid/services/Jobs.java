package org.kitedroid.services;

import android.app.job.IJobCallback;
import android.app.job.IJobService;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobWorkItem;
import android.app.IServiceConnection;
import android.app.IBinderSession;
import android.app.Notification;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.os.IBinder;
import android.os.Parcel;
import android.os.RemoteException;
import android.util.Log;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/**
 * The app's jobs. When one runs is decided by the desktop's side; here its service is bound and told to
 * start or stop, as the job service of a phone does it.
 */
final class Jobs {
    private static final String TAG = "kite-droid";
    /** As the desktop's side allows (schedule.py). */
    private static final int AT_MOST = 100;

    /** A job that the app has now. */
    private final class Run extends IJobCallback.Stub {
        final String token;
        final String namespace;
        final JobInfo job;
        IJobService service;
        JobParameters parameters;
        final IServiceConnection connection = new IServiceConnection.Stub() {
            @Override
            public void connected(ComponentName name, IBinder binder, IBinderSession session,
                    boolean dead) {
                began(Run.this, binder);
            }
        };

        Run(String token, String namespace, JobInfo job) {
            this.token = token;
            this.namespace = namespace;
            this.job = job;
        }

        @Override
        public void acknowledgeStartMessage(int id, boolean ongoing) {
            if (!ongoing) {
                over(this, false);
            }
        }

        @Override
        public void jobFinished(int id, boolean again) {
            over(this, again);
        }

        @Override
        public void acknowledgeStopMessage(int id, boolean again) {
            over(this, again);
        }

        @Override
        public boolean completeWork(int id, int work) {
            return false;
        }

        @Override
        public JobWorkItem dequeueWork(int id) {
            return null;
        }

        @Override
        public void handleAbandonedJob(int id) {}

        @Override
        public void setNotification(int id, int notificationId, Notification notification, int policy) {}

        @Override
        public void updateEstimatedNetworkBytes(int id, JobWorkItem item, long down, long up) {}

        @Override
        public void updateTransferredNetworkBytes(int id, JobWorkItem item, long down, long up) {}

        @Override
        public void acknowledgeGetTransferredDownloadBytesMessage(int id, int work, long bytes) {}

        @Override
        public void acknowledgeGetTransferredUploadBytesMessage(int id, int work, long bytes) {}
    }

    private final Schedules schedules;
    private final AppHolder app;
    private final ServiceRunner services;
    private final Map<String, Run> running = new HashMap<>();

    Jobs(Schedules schedules, AppHolder app, ServiceRunner services) {
        this.schedules = schedules;
        this.app = app;
        this.services = services;
    }

    synchronized int schedule(String namespace, JobInfo job) {
        if (!job.getService().getPackageName().equals(app.get().name())) {
            throw new SecurityException("a job's service must be the app's own");
        }
        String token = token(namespace, job.getId());
        JSONObject entries = schedules.entries(Schedules.JOBS);
        if (entries.length() >= AT_MOST && !entries.has(token)) {
            return JobScheduler.RESULT_FAILURE;
        }
        Parcel parcel = Parcel.obtain();
        try {
            job.writeToParcel(parcel, 0);
            entries.put(token, new JSONObject()
                    .put("namespace", namespace == null ? JSONObject.NULL : namespace)
                    .put("persisted", job.isPersisted())
                    .put("job", Base64.getEncoder().encodeToString(parcel.marshall())));
        } catch (JSONException impossible) {
            throw new IllegalStateException(impossible);
        } catch (RuntimeException error) {
            // Something in it that cannot be written down, as a file or a binder.
            Log.w(TAG, "a job cannot be kept: " + error.getMessage());
            return JobScheduler.RESULT_FAILURE;
        } finally {
            parcel.recycle();
        }
        schedules.write();
        Run old = running.remove(token);
        if (old != null) {
            services.unbind(old.connection);
        }
        // What waits for a change of some content is never due: nothing here says that it changed.
        if (job.getTriggerContentUris() == null) {
            schedules.send(described(token, job));
        }
        return JobScheduler.RESULT_SUCCESS;
    }

    private static Message described(String token, JobInfo job) {
        NetworkRequest network = job.getRequiredNetwork();
        String wanted = network == null ? ""
                : network.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED) ? "unmetered" : "any";
        boolean periodic = job.isPeriodic();
        return Message.event("job")
                .with("token", token)
                .with("delay", Math.max(0, job.getMinLatencyMillis()))
                .with("deadline", Math.max(0, job.getMaxExecutionDelayMillis()))
                .with("every", periodic ? job.getIntervalMillis() : 0L)
                .with("flex", periodic ? job.getFlexMillis() : 0L)
                .with("network", wanted)
                .with("charging", job.isRequireCharging())
                .with("idle", job.isRequireDeviceIdle())
                .with("persisted", job.isPersisted())
                .with("backoff", job.getInitialBackoffMillis())
                .with("doubling", job.getBackoffPolicy() == JobInfo.BACKOFF_POLICY_EXPONENTIAL);
    }

    synchronized void start(String token) {
        JSONObject one = schedules.entries(Schedules.JOBS).optJSONObject(token);
        JobInfo job = one == null ? null : read(one);
        if (job == null) {
            schedules.entries(Schedules.JOBS).remove(token);
            schedules.send(Message.event("unschedule").with("token", token).with("jobs", true));
            return;
        }
        String namespace = one.isNull("namespace") ? null : one.optString("namespace");
        Run run = new Run(token, namespace, job);
        running.put(token, run);
        Intent intent = new Intent().setComponent(job.getService());
        if (services.bind(intent, run.connection, Context.BIND_AUTO_CREATE) == 0) {
            Log.w(TAG, "a job's service is not there: " + job.getService());
            over(run, false);
        }
    }

    private synchronized void began(Run run, IBinder binder) {
        if (running.get(run.token) != run || binder == null) {
            return;
        }
        run.service = IJobService.Stub.asInterface(binder);
        run.parameters = new JobParameters(run, run.namespace, run.job.getId(), run.job.getExtras(),
                run.job.getTransientExtras(), run.job.getClipData(), run.job.getClipGrantFlags(), false,
                false, false, null, null, null);
        try {
            run.service.startJob(run.parameters);
        } catch (RemoteException | RuntimeException error) {
            Log.w(TAG, "a job could not be started", error);
            over(run, true);
        }
    }

    synchronized void stop(String token) {
        Run run = running.get(token);
        if (run != null && run.service != null) {
            try {
                run.service.stopJob(run.parameters);
            } catch (RemoteException | RuntimeException error) {
                Log.w(TAG, "a job could not be stopped", error);
                over(run, true);
            }
        }
    }

    private synchronized void over(Run run, boolean again) {
        if (!running.remove(run.token, run)) {
            return;
        }
        services.unbind(run.connection);
        if (!again && !run.job.isPeriodic()) {
            schedules.entries(Schedules.JOBS).remove(run.token);
            schedules.write();
        }
        schedules.send(Message.event("job_done").with("token", run.token).with("again", again));
    }

    synchronized void cancel(String namespace, int id) {
        drop(token(namespace, id));
    }

    /** All of one namespace, or with {@code every} all there are. */
    synchronized void cancelAll(String namespace, boolean every) {
        for (Map.Entry<String, JobInfo> one : all(namespace, every).entrySet()) {
            drop(one.getKey());
        }
    }

    synchronized JobInfo pending(String namespace, int id) {
        JSONObject one = schedules.entries(Schedules.JOBS).optJSONObject(token(namespace, id));
        return one == null ? null : read(one);
    }

    /** The pending jobs by token; with {@code every} of all namespaces. */
    synchronized Map<String, JobInfo> all(String namespace, boolean every) {
        Map<String, JobInfo> found = new LinkedHashMap<>();
        JSONObject entries = schedules.entries(Schedules.JOBS);
        for (Iterator<String> tokens = entries.keys(); tokens.hasNext(); ) {
            String token = tokens.next();
            JSONObject one = entries.optJSONObject(token);
            String its = one.isNull("namespace") ? null : one.optString("namespace");
            JobInfo job = every || java.util.Objects.equals(its, namespace) ? read(one) : null;
            if (job != null) {
                found.put(token, job);
            }
        }
        return found;
    }

    /** By namespace, as the service of a phone answers; the one without a name is "". */
    synchronized Map<String, List<JobInfo>> byNamespace() {
        Map<String, List<JobInfo>> found = new LinkedHashMap<>();
        all(null, true).forEach((token, job) -> {
            JSONObject one = schedules.entries(Schedules.JOBS).optJSONObject(token);
            String its = one.isNull("namespace") ? null : one.optString("namespace");
            found.computeIfAbsent(its, key -> new ArrayList<>()).add(job);
        });
        return found;
    }

    private void drop(String token) {
        Run run = running.remove(token);
        if (run != null) {
            services.unbind(run.connection);
        }
        schedules.entries(Schedules.JOBS).remove(token);
        schedules.write();
        schedules.send(Message.event("unschedule").with("token", token).with("jobs", true));
    }

    private static String token(String namespace, int id) {
        return Schedules.token('j', (namespace == null ? "" : "n" + namespace) + "\0" + id);
    }

    private static JobInfo read(JSONObject one) {
        Parcel parcel = Parcel.obtain();
        try {
            byte[] bytes = Base64.getDecoder().decode(one.optString("job"));
            parcel.unmarshall(bytes, 0, bytes.length);
            parcel.setDataPosition(0);
            return JobInfo.CREATOR.createFromParcel(parcel);
        } catch (RuntimeException error) {
            // Written by another version of Android.
            Log.w(TAG, "a job cannot be read: " + error.getMessage());
            return null;
        } finally {
            parcel.recycle();
        }
    }
}
