package org.kitedroid.services;

import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.hardware.biometrics.IAuthService;
import android.hardware.biometrics.IBiometricServiceReceiver;
import android.os.IBinder;

/**
 * No fingerprint or face reader. Unanswered, {@code canAuthenticate} says 0, "ready", and a prompt is waited
 * for without end.
 */
final class BiometricHandler extends Handler {
    BiometricHandler() {
        super(IAuthService.class);
    }

    int canAuthenticate(String caller, int userId, int authenticators) {
        Absent.once("a fingerprint or face reader");
        return BiometricManager.BIOMETRIC_ERROR_NO_HARDWARE;
    }

    long authenticate(IBinder token, long session, int userId, IBiometricServiceReceiver receiver) {
        Absent.once("a fingerprint or face reader");
        Absent.later(() -> receiver.onError(0, BiometricPrompt.BIOMETRIC_ERROR_HW_NOT_PRESENT, 0));
        return 0;
    }
}
