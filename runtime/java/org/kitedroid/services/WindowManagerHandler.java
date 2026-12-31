package org.kitedroid.services;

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
}
