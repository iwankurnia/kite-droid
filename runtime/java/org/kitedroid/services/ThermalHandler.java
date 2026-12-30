package org.kitedroid.services;

import android.os.IThermalService;

/**
 * Takes listeners for the device's temperature and never calls them: the computer looks after its own heat.
 * An app that is refused stops; WebView does.
 */
final class ThermalHandler extends Handler {
    ThermalHandler() {
        super(IThermalService.class);
    }

    boolean registerThermalStatusListener() {
        return true;
    }

    boolean registerThermalStatusListenerForDevice() {
        return true;
    }

    boolean unregisterThermalStatusListener() {
        return true;
    }

    boolean registerThermalEventListener() {
        return true;
    }

    boolean registerThermalEventListenerWithType() {
        return true;
    }

    boolean unregisterThermalEventListener() {
        return true;
    }

    boolean registerThermalHeadroomListener() {
        return true;
    }

    boolean unregisterThermalHeadroomListener() {
        return true;
    }
}
