package org.kitedroid.services;

import android.app.ILocaleManager;
import android.os.LocaleList;

/** The desktop's languages. No app has languages of its own, so each follows these. */
final class LocaleHandler extends Handler {
    private final LocaleList system;

    LocaleHandler(LocaleList system) {
        super(ILocaleManager.class);
        this.system = system;
    }

    LocaleList getSystemLocales() {
        return system;
    }

    LocaleList getApplicationLocales() {
        return LocaleList.getEmptyLocaleList();
    }
}
