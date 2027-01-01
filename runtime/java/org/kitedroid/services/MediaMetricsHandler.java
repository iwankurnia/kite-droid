package org.kitedroid.services;

import android.media.metrics.IMediaMetricsManager;
import java.util.UUID;

/**
 * Where Android keeps figures on what is played. Nothing is kept here, but a player asks for its session's
 * name and fails on none.
 */
final class MediaMetricsHandler extends Handler {
    MediaMetricsHandler() {
        super(IMediaMetricsManager.class);
    }

    String getPlaybackSessionId(int userId) {
        return name();
    }

    String getRecordingSessionId(int userId) {
        return name();
    }

    private static String name() {
        return UUID.randomUUID().toString();
    }
}
