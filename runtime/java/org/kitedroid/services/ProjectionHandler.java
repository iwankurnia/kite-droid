package org.kitedroid.services;

import android.app.ActivityOptions;
import android.media.projection.IMediaProjection;
import android.media.projection.IMediaProjectionCallback;
import android.view.Display;

/**
 * Android's {@code IMediaProjection} for one share: the app gets video, never sound. Every method here that
 * is not private answers one of the interface's (Handler), so the share's state is in {@link Projection}.
 */
final class ProjectionHandler extends Handler {
    private final Projection projection;

    ProjectionHandler(Projection projection) {
        super(IMediaProjection.class);
        this.projection = projection;
    }

    void start(IMediaProjectionCallback callback) {
        projection.start(callback);
    }

    void registerCallback(IMediaProjectionCallback callback) {
        projection.registerCallback(callback);
    }

    void unregisterCallback(IMediaProjectionCallback callback) {
        projection.unregisterCallback(callback);
    }

    void stop(int reason) {
        projection.stop();
    }

    boolean isValid() {
        return projection.isValid();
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
}
