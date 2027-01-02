package org.kitedroid.services;

import android.app.Activity;
import android.content.Intent;
import android.media.projection.IMediaProjection;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.IInterface;
import android.os.Looper;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.BiConsumer;
import java.util.function.BooleanSupplier;
import java.util.function.Function;
import org.kitedroid.camera.Share;

/** The app's shares of the screen: Android's {@code MediaProjection}, each on one {@link Share}. */
final class Projections {
    /** MediaProjectionManager.EXTRA_MEDIA_PROJECTION */
    private static final String EXTRA = "android.media.projection.extra.EXTRA_MEDIA_PROJECTION";

    private final BooleanSupplier service;
    private final Function<org.kitedroid.services.Handler, IInterface> object;
    /** By the binder that the app holds. */
    private final Map<IBinder, ProjectionHandler> made = new ConcurrentHashMap<>();

    /** {@code service}: whether a foreground service for sharing the screen runs. */
    Projections(BooleanSupplier service, Function<org.kitedroid.services.Handler, IInterface> object) {
        this.service = service;
        this.object = object;
    }

    /**
     * Android's screen that asks before a share. {@code answered} runs on the main thread, once, with an
     * {@code Activity.RESULT_*} and what {@code getMediaProjection} reads.
     */
    void consent(BiConsumer<Integer, Intent> answered) {
        Handler main = new Handler(Looper.getMainLooper());
        Share.ask(share -> {
            Intent data = share == null ? null : handedOut(share);
            main.post(() -> answered.accept(
                    data == null ? Activity.RESULT_CANCELED : Activity.RESULT_OK, data));
        }, this::ended);
    }

    private Intent handedOut(Share share) {
        ProjectionHandler projection = new ProjectionHandler(share, service);
        IBinder binder = object.apply(projection).asBinder();
        made.put(binder, projection);
        Bundle extras = new Bundle();
        extras.putBinder(EXTRA, binder);
        return new Intent().putExtras(extras);
    }

    /** Null for what is not a share of ours, or one that is over. */
    ProjectionHandler of(IMediaProjection projection) {
        return projection == null ? null : made.get(projection.asBinder());
    }

    private void ended(Share share) {
        made.values().removeIf(one -> {
            if (!one.shares(share)) {
                return false;
            }
            one.ended();
            return true;
        });
    }
}
