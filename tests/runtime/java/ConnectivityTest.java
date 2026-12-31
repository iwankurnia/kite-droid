package org.kitedroid.services;

import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import org.json.JSONException;
import org.json.JSONObject;

/** The connection as an app asks for it, and its callbacks, while the desktop's side says how it changes. */
public final class ConnectivityTest {
    private final BlockingQueue<String> heard = new LinkedBlockingQueue<>();

    private final class Listener extends ConnectivityManager.NetworkCallback {
        @Override
        public void onAvailable(Network network) {
            heard.add("available");
        }

        @Override
        public void onCapabilitiesChanged(Network network, NetworkCapabilities found) {
            heard.add("validated " + found.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
                    + " metered " + !found.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
                    + " wifi " + found.hasTransport(NetworkCapabilities.TRANSPORT_WIFI));
        }

        @Override
        public void onLost(Network network) {
            heard.add("lost");
        }
    }

    private String next() throws InterruptedException {
        return heard.poll(2, TimeUnit.SECONDS);
    }

    private static void tell(boolean connected, boolean validated, boolean metered) throws JSONException {
        ServicesTest.registry.connectivity().changed.accept(new JSONObject().put("connected", connected)
                .put("validated", validated).put("metered", metered).put("wifi", true));
    }

    public void testCallbacksFollowTheConnection() throws InterruptedException, JSONException {
        ConnectivityManager manager = ServicesTest.context().getSystemService(ConnectivityManager.class);
        tell(false, false, false);
        assert manager.getActiveNetwork() == null;
        Listener listener = new Listener();
        manager.registerDefaultNetworkCallback(listener);
        try {
            tell(true, true, false);
            assert "available".equals(next());
            assert "validated true metered false wifi true".equals(next());
            assert manager.getActiveNetwork() != null && !manager.isActiveNetworkMetered();
            tell(true, false, true);
            assert "validated false metered true wifi true".equals(next());
            tell(false, false, false);
            assert "lost".equals(next());
            assert manager.getActiveNetworkInfo() == null;
        } finally {
            manager.unregisterNetworkCallback(listener);
        }
        tell(true, true, false);
        assert next() == null : "nobody listens";
        // The other tests of this process expect none.
        tell(false, false, false);
    }

    public void testARequestForMobileDataIsNotMet() throws InterruptedException, JSONException {
        ConnectivityManager manager = ServicesTest.context().getSystemService(ConnectivityManager.class);
        tell(true, true, false);
        Listener listener = new Listener();
        manager.registerNetworkCallback(new NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_CELLULAR).build(), listener);
        try {
            assert next() == null;
        } finally {
            manager.unregisterNetworkCallback(listener);
            tell(false, false, false);
        }
    }
}
