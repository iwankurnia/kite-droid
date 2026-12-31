package org.kitedroid.services;

import android.view.Gravity;
import android.view.IWindowManager;
import android.view.IWindowSession;
import java.util.function.Supplier;

/** Hands the process its one window session, which {@link WindowHandler} answers. */
final class WindowManagerHandler extends Handler {
    private final Supplier<IWindowSession> session;

    WindowManagerHandler(Supplier<IWindowSession> session) {
        super(IWindowManager.class);
        this.session = session;
    }

    IWindowSession openSession() {
        return session.get();
    }

    /**
     * There is none to see, and it takes no room. But without one Android takes it that the device has a key
     * for menus, and leaves the three dots out of every action bar.
     */
    boolean hasNavigationBar() {
        return true;
    }

    /** Where a menu goes that no action bar holds: at the bottom, as on a phone held upright. */
    int getPreferredOptionsPanelGravity() {
        return Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
    }
}
