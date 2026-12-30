package org.kitedroid.services;

import android.os.IUserManager;

/**
 * The one user is there and has unlocked the phone. An app told otherwise waits for that to happen: Telegram
 * does.
 */
final class UsersHandler extends Handler {
    UsersHandler() {
        super(IUserManager.class);
    }

    boolean isUserUnlocked() {
        return true;
    }

    boolean isUserUnlockingOrUnlocked() {
        return true;
    }

    boolean isUserRunning() {
        return true;
    }

    boolean isUserForeground() {
        return true;
    }

    boolean isUserVisible() {
        return true;
    }
}
