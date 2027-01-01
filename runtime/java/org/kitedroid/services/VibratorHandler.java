package org.kitedroid.services;

import android.os.IVibratorManagerService;

/** A computer with no vibrator: the list stays empty, and what is to shake is taken and dropped. */
final class VibratorHandler extends Handler {
    VibratorHandler() {
        super(IVibratorManagerService.class);
    }

    int[] getVibratorIds() {
        return new int[0];
    }

    void vibrate() {
        Absent.once("vibration");
    }
}
