package org.kitedroid.services;

import android.net.DhcpInfo;
import android.net.wifi.IWifiManager;
import android.net.wifi.WifiInfo;
import android.net.wifi.WifiManager;

/**
 * Wi-Fi as an app without the right to scan sees it: switched on, nothing known of the network's name or
 * addresses, no scan. Only a computer that has Wi-Fi claims it (start/Features), and only then does Android
 * hand out the manager.
 */
final class WifiHandler extends Handler {
    WifiHandler() {
        super(IWifiManager.class);
    }

    int getWifiEnabledState() {
        return WifiManager.WIFI_STATE_ENABLED;
    }

    /** Android's own "unknown": no name, and the address every app is given. */
    WifiInfo getConnectionInfo() {
        return new WifiInfo.Builder().build();
    }

    DhcpInfo getDhcpInfo() {
        return new DhcpInfo();
    }

    boolean startScan() {
        Absent.once("a scan for Wi-Fi networks");
        return false;
    }
}
