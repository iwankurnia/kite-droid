package org.kitedroid.probe;

import android.app.ActivityThread;
import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.os.Looper;
import com.android.internal.os.ApplicationSharedMemory;
import org.kitedroid.link.Link;
import org.kitedroid.services.Registry;
import org.kitedroid.start.Features;

/**
 * Hears of the network as an app does, with a desktop's side at the socket it is given, and ends once the
 * network is lost. For tests/runtime/test_network.py.
 */
public final class NetworkWatch {
    private NetworkWatch() {}

    // prepareMainLooper is deprecated, and ActivityThread wants a main looper to be there.
    @SuppressWarnings("deprecation")
    public static void main(String[] args) {
        Looper.prepareMainLooper();
        Registry registry = Registry.install(Features.here(false));
        ApplicationSharedMemory.setInstance(ApplicationSharedMemory.create());
        Context context = ActivityThread.systemMain().getSystemContext();
        Link.to(args[0], () -> System.exit(1)).on("network", registry.connectivity().changed);
        context.getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(
                new ConnectivityManager.NetworkCallback() {
                    @Override
                    public void onAvailable(Network network) {
                        System.out.println("available");
                    }

                    @Override
                    public void onLost(Network network) {
                        System.out.println("lost");
                        System.exit(0);
                    }
                });
        Looper.loop();
    }
}
