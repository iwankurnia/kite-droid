package org.kitedroid.services;

import android.net.ConnectivityManager;
import android.net.IConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkInfo;
import android.net.NetworkRequest;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Message;
import android.os.Messenger;
import android.os.Parcelable;
import android.os.RemoteException;
import android.util.Log;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * The computer's connection, as the desktop's side tells it (host/kitedroid/connectivity.py), and the app's
 * callbacks about it. Without a word of the desktop's there is no network: an app without one has none.
 */
// NetworkInfo is old, and apps still ask for it.
@SuppressWarnings("deprecation")
public final class ConnectivityHandler extends Handler {
    /** How the connection is. The names are those of the desktop's messages. */
    record State(boolean connected, boolean validated, boolean metered, boolean vpn, boolean wifi) {
        static final State NONE = new State(false, false, false, false, false);

        static State of(JSONObject said) {
            return new State(said.optBoolean("connected"), said.optBoolean("validated"),
                    said.optBoolean("metered"), said.optBoolean("vpn"), said.optBoolean("wifi"));
        }
    }

    private static final String TAG = "kite-droid";
    private static final String INTERFACE = "wlan0";

    /** One callback of the app's. `wanted` says which networks it is about. */
    private record Watch(NetworkRequest request, Messenger to) {}

    private final List<Watch> watches = new ArrayList<>();
    private State state = State.NONE;
    /** The number of the network there is; a new one after each time without. */
    private int network = 100;
    private int requests = 1;

    ConnectivityHandler(String told) {
        super(IConnectivityManager.class);
        if (told != null) {
            try {
                state = State.of(new JSONObject(told));
            } catch (JSONException error) {
                Log.w(TAG, "the desktop's word on the network is not readable", error);
            }
        }
    }

    /**
     * Takes the desktop's side's word of how the network is now. A field, because every method of a handler
     * answers one of the interface's.
     */
    public final Consumer<JSONObject> changed = said -> change(State.of(said));

    private synchronized void change(State now) {
        State before = state;
        if (before.equals(now)) {
            return;
        }
        if (!before.connected() && now.connected()) {
            network++;
        }
        state = now;
        for (Watch watch : watches) {
            boolean had = before.connected() && satisfies(watch, before);
            boolean has = now.connected() && satisfies(watch, now);
            if (has && !had) {
                available(watch);
            } else if (had && !has) {
                tell(watch, ConnectivityManager.CALLBACK_LOST, new Network(network));
            } else if (has) {
                tell(watch, ConnectivityManager.CALLBACK_CAP_CHANGED, new Network(network),
                        capabilities(now));
            }
        }
    }

    synchronized Network getActiveNetwork() {
        return state.connected() ? new Network(network) : null;
    }

    Network getActiveNetworkForUid() {
        return getActiveNetwork();
    }

    synchronized Network[] getAllNetworks() {
        return state.connected() ? new Network[] {new Network(network)} : new Network[0];
    }

    synchronized NetworkInfo getActiveNetworkInfo() {
        return state.connected() ? info(state) : null;
    }

    NetworkInfo getActiveNetworkInfoForUid() {
        return getActiveNetworkInfo();
    }

    synchronized NetworkInfo getNetworkInfo(int type) {
        NetworkInfo active = getActiveNetworkInfo();
        return active != null && active.getType() == type ? active : null;
    }

    NetworkInfo getNetworkInfoForUid(Network asked) {
        return getActiveNetworkInfo();
    }

    synchronized NetworkInfo[] getAllNetworkInfo() {
        return state.connected() ? new NetworkInfo[] {info(state)} : new NetworkInfo[0];
    }

    synchronized NetworkCapabilities getNetworkCapabilities(Network asked) {
        return isTheOne(asked) ? capabilities(state) : null;
    }

    synchronized LinkProperties getLinkProperties(Network asked) {
        return isTheOne(asked) ? link() : null;
    }

    synchronized boolean isActiveNetworkMetered() {
        return state.metered();
    }

    synchronized NetworkRequest requestNetwork(int asUid, NetworkCapabilities wanted, int type,
            Messenger to) {
        NetworkRequest.Type[] types = NetworkRequest.Type.values();
        return watch(wanted, to, types[type >= 0 && type < types.length ? type : 0]);
    }

    synchronized NetworkRequest listenForNetwork(NetworkCapabilities wanted, Messenger to) {
        return watch(wanted, to, NetworkRequest.Type.LISTEN);
    }

    synchronized void releaseNetworkRequest(NetworkRequest released) {
        watches.removeIf(watch -> watch.request.requestId == released.requestId);
    }

    private NetworkRequest watch(NetworkCapabilities wanted, Messenger to, NetworkRequest.Type type) {
        // Asking for none in particular is asking for the default.
        NetworkCapabilities asked = wanted == null ? new NetworkCapabilities() : wanted;
        Watch watch = new Watch(new NetworkRequest(asked, -1, requests++, type), to);
        watches.add(watch);
        // The manager keeps the callback under the request's number before it takes a message.
        if (state.connected() && satisfies(watch, state)) {
            available(watch);
        }
        return watch.request;
    }

    private boolean satisfies(Watch watch, State now) {
        return watch.request.type == NetworkRequest.Type.TRACK_DEFAULT
                || watch.request.canBeSatisfiedBy(capabilities(now));
    }

    private void available(Watch watch) {
        tell(watch, ConnectivityManager.CALLBACK_AVAILABLE, new Network(network), capabilities(state),
                link());
    }

    private void tell(Watch watch, int what, Parcelable... about) {
        Message message = Message.obtain();
        message.what = what;
        Bundle bundle = new Bundle();
        // The manager looks each up by the name of its class.
        bundle.putParcelable(NetworkRequest.class.getSimpleName(), watch.request);
        for (Parcelable one : about) {
            // As an object: an interface has no `getClass` for the list of what we need from Android.
            bundle.putParcelable(((Object) one).getClass().getSimpleName(), one);
        }
        message.setData(bundle);
        try {
            watch.to.send(message);
        } catch (RemoteException gone) {
            Log.w(TAG, "a callback for the network could not be told", gone);
        }
    }

    private boolean isTheOne(Network asked) {
        return state.connected() && asked != null && asked.netId == network;
    }

    private static NetworkCapabilities capabilities(State now) {
        NetworkCapabilities found = new NetworkCapabilities();
        found.addTransportType(now.wifi()
                ? NetworkCapabilities.TRANSPORT_WIFI : NetworkCapabilities.TRANSPORT_ETHERNET);
        for (int has : new int[] {NetworkCapabilities.NET_CAPABILITY_INTERNET,
                NetworkCapabilities.NET_CAPABILITY_NOT_RESTRICTED, NetworkCapabilities.NET_CAPABILITY_TRUSTED,
                NetworkCapabilities.NET_CAPABILITY_NOT_ROAMING, NetworkCapabilities.NET_CAPABILITY_FOREGROUND,
                NetworkCapabilities.NET_CAPABILITY_NOT_CONGESTED,
                NetworkCapabilities.NET_CAPABILITY_NOT_SUSPENDED,
                        NetworkCapabilities.NET_CAPABILITY_NOT_VPN}) {
            found.addCapability(has);
        }
        if (now.vpn()) {
            found.addTransportType(NetworkCapabilities.TRANSPORT_VPN);
            found.removeCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN);
        }
        if (now.validated()) {
            found.addCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED);
        }
        if (!now.metered()) {
            found.addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED);
        }
        return found;
    }

    private static LinkProperties link() {
        LinkProperties link = new LinkProperties();
        link.setInterfaceName(INTERFACE);
        return link;
    }

    private static NetworkInfo info(State now) {
        int type = now.wifi() ? ConnectivityManager.TYPE_WIFI : ConnectivityManager.TYPE_ETHERNET;
        NetworkInfo info = new NetworkInfo(type, 0, now.wifi() ? "WIFI" : "Ethernet", "");
        info.setDetailedState(NetworkInfo.DetailedState.CONNECTED, null, null);
        info.setIsAvailable(true);
        return info;
    }
}
