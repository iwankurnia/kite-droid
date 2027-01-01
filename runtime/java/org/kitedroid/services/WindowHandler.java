package org.kitedroid.services;

import android.content.ClipData;
import android.os.IBinder;
import android.view.AddWindowResult;
import android.view.IWindow;
import android.view.IWindowSession;
import android.view.SurfaceControl;
import android.view.WindowManager;
import android.view.WindowRelayoutResult;
import org.kitedroid.window.WindowSession;

/**
 * Hands what Android's view roots ask of the window service to {@link WindowSession}. No window has a surface
 * yet (M2.4), so Android draws none of them itself.
 */
final class WindowHandler extends Handler {
    private final WindowSession session;

    WindowHandler(WindowSession session) {
        super(IWindowSession.class);
        this.session = session;
    }

    AddWindowResult addToDisplay(IWindow window, WindowManager.LayoutParams attributes) {
        return add(window, attributes);
    }

    AddWindowResult addToDisplayAsUser(IWindow window, WindowManager.LayoutParams attributes) {
        return add(window, attributes);
    }

    int relayout(IWindow window, WindowManager.LayoutParams attributes, int width, int height,
            int visibility, int flags, int number, int lastSync, SurfaceControl surface,
            WindowRelayoutResult result) {
        session.layOut(window, attributes, width, height, visibility,
                result == null ? new WindowRelayoutResult() : result);
        return 0;
    }

    /** The view root has worked out its new frame itself, by the same rules, and waits for no answer. */
    void relayoutAsync(IWindow window, WindowManager.LayoutParams attributes, int width, int height,
            int visibility) {
        session.layOut(window, attributes, width, height, visibility, new WindowRelayoutResult());
    }

    IBinder performDrag(IWindow window, int flags, SurfaceControl shadow, int touchSource, int touchDevice,
            int pointer, int display, float x, float y, float thumbX, float thumbY, ClipData data) {
        return session.dragging().start(flags, data);
    }

    void reportDropResult(IWindow window, boolean consumed) {
        session.dragging().dropped(consumed);
    }

    void remove(IBinder window) {
        session.remove(window);
    }

    private AddWindowResult add(IWindow window, WindowManager.LayoutParams attributes) {
        AddWindowResult added = new AddWindowResult();
        added.returnCode = 0;
        added.appVisible = true;
        added.inTouchMode = true;
        added.relayoutResult = new WindowRelayoutResult();
        added.inputChannel = session.add(window, attributes, added.relayoutResult);
        return added;
    }
}
