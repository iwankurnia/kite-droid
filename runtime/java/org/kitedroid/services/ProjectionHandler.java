package org.kitedroid.services;

import android.app.ActivityOptions;
import android.media.projection.IMediaProjection;
import android.media.projection.IMediaProjectionCallback;
import android.os.IBinder;
import android.os.RemoteException;
import android.util.Log;
import android.view.Display;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.BooleanSupplier;
import org.kitedroid.camera.Share;

/** One share of the screen, as Android knows it: the app gets video, never sound. */
final class ProjectionHandler extends Handler {
    private static final String TAG = "kite-droid";
    private static final String NEEDS_SERVICE =
            "Media projections require a foreground service of type "
                    + "ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION";

    private final Share share;
    private final BooleanSupplier service;
    private final Map<IBinder, IMediaProjectionCallback> callbacks = new LinkedHashMap<>();
    /** What hears the end besides: the virtual display. */
    private Runnable display;
    private boolean displayed;
    private boolean over;

    ProjectionHandler(Share share, BooleanSupplier service) {
        super(IMediaProjection.class);
        this.share = share;
        this.service = service;
    }

    void start(IMediaProjectionCallback callback) {
        synchronized (this) {
            if (over) {
                throw new IllegalStateException("The person ended this share");
            }
        }
        if (!service.getAsBoolean() || !share.start()) {
            throw new SecurityException(NEEDS_SERVICE);
        }
        registerCallback(callback);
    }

    synchronized void registerCallback(IMediaProjectionCallback callback) {
        if (callback != null) {
            callbacks.put(callback.asBinder(), callback);
        }
    }

    synchronized void unregisterCallback(IMediaProjectionCallback callback) {
        if (callback != null) {
            callbacks.remove(callback.asBinder());
        }
    }

    /** The app ends it: the socket shuts, and the end is heard as any other. */
    void stop(int reason) {
        share.close();
    }

    boolean canProjectAudio() {
        return false;
    }

    boolean canProjectVideo() {
        return true;
    }

    boolean canProjectSecureVideo() {
        return false;
    }

    int applyVirtualDisplayFlags(int flags) {
        return flags;
    }

    synchronized boolean isValid() {
        return !over;
    }

    int getDisplayId() {
        return Display.DEFAULT_DISPLAY;
    }

    int getTaskId() {
        return -1;
    }

    ActivityOptions.LaunchCookie getLaunchCookie() {
        return null;
    }

    boolean isRecordingOverlay() {
        return false;
    }

    /** The one display that a share has, as on Android since 14. {@code stopped} hears the share's end. */
    synchronized Share display(Runnable stopped) {
        if (over || displayed) {
            throw new SecurityException(
                    "Don't re-use the resultData to retrieve the same projection instance, and don't take "
                            + "multiple captures by invoking MediaProjection#createVirtualDisplay multiple "
                            + "times on the same instance.");
        }
        displayed = true;
        display = stopped;
        return share;
    }

    boolean shares(Share asked) {
        return share == asked;
    }

    void ended() {
        List<IMediaProjectionCallback> told;
        Runnable stopped;
        synchronized (this) {
            over = true;
            told = new ArrayList<>(callbacks.values());
            callbacks.clear();
            stopped = display;
            display = null;
        }
        for (IMediaProjectionCallback callback : told) {
            try {
                callback.onStop();
            } catch (RemoteException error) {
                Log.w(TAG, "the app did not hear that the share is over", error);
            }
        }
        if (stopped != null) {
            stopped.run();
        }
    }
}
