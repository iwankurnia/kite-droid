package org.kitedroid.services;

import android.app.ActivityThread;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.location.GnssCapabilities;
import android.location.ILocationCallback;
import android.location.ILocationListener;
import android.location.ILocationManager;
import android.location.LocationManager;
import android.location.LocationRequest;
import android.location.provider.ForwardGeocodeRequest;
import android.location.provider.IGeocodeCallback;
import android.location.provider.ProviderProperties;
import android.location.provider.ReverseGeocodeRequest;
import android.os.RemoteException;
import java.util.ArrayList;
import java.util.List;

/**
 * A tablet with location switched off: the usual providers exist, so that an app may name one, and none is
 * ever enabled or has a place to tell. There is no geocoder either. Nothing here knows where the person is.
 */
final class LocationHandler extends Handler {
    private static final List<String> PROVIDERS = List.of(LocationManager.PASSIVE_PROVIDER,
            LocationManager.NETWORK_PROVIDER, LocationManager.FUSED_PROVIDER, LocationManager.GPS_PROVIDER);
    private static final String NO_GEOCODER = "there is no geocoder";

    LocationHandler() {
        super(ILocationManager.class);
    }

    List<String> getAllProviders() {
        Absent.once("location");
        return new ArrayList<>(PROVIDERS);
    }

    @SuppressWarnings("deprecation")  // Criteria: what Android's interface takes
    List<String> getProviders(android.location.Criteria criteria, boolean enabledOnly) {
        Absent.once("location");
        return enabledOnly ? new ArrayList<>() : new ArrayList<>(PROVIDERS);
    }

    boolean hasProvider(String provider) {
        return PROVIDERS.contains(provider);
    }

    ProviderProperties getProviderProperties(String provider) {
        check(provider);
        return new ProviderProperties.Builder()
                .setPowerUsage(ProviderProperties.POWER_USAGE_LOW)
                .setAccuracy(ProviderProperties.ACCURACY_COARSE)
                .build();
    }

    /** The app hears at once, and once, that its provider is off: as Android tells a new listener. */
    void registerLocationListener(String provider, LocationRequest request, ILocationListener listener) {
        check(provider);
        Absent.once("location");
        Absent.later(() -> listener.onProviderEnabledChanged(provider, false));
    }

    void registerLocationPendingIntent(String provider, LocationRequest request, PendingIntent to) {
        check(provider);
        Absent.once("location");
        Context context = ActivityThread.currentActivityThread().getSystemContext();
        Intent off = new Intent().putExtra(LocationManager.KEY_PROVIDER_ENABLED, false);
        Absent.later(() -> to.send(context, 0, off));
    }

    void requestListenerFlush(String provider, ILocationListener listener, int request) {
        check(provider);
        Absent.later(() -> listener.onFlushComplete(request));
    }

    /** No signal to cancel with: the answer, "no location", is on its way already. */
    android.os.ICancellationSignal getCurrentLocation(String provider, LocationRequest request,
            ILocationCallback callback) {
        check(provider);
        Absent.once("location");
        Absent.later(() -> callback.onLocation(null));
        return null;
    }

    /** Android's documentation promises an object. */
    GnssCapabilities getGnssCapabilities() {
        return new GnssCapabilities.Builder().build();
    }

    void forwardGeocode(ForwardGeocodeRequest request, IGeocodeCallback callback) throws RemoteException {
        noGeocoder(callback);
    }

    void reverseGeocode(ReverseGeocodeRequest request, IGeocodeCallback callback) throws RemoteException {
        noGeocoder(callback);
    }

    /** Unanswered, {@code Geocoder} waits for ever. */
    private void noGeocoder(IGeocodeCallback callback) {
        Absent.once("a geocoder");
        Absent.later(() -> callback.onError(NO_GEOCODER));
    }

    private static void check(String provider) {
        if (!PROVIDERS.contains(provider)) {
            throw new IllegalArgumentException("provider \"" + provider + "\" does not exist");
        }
    }
}
