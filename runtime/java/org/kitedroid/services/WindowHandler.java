package org.kitedroid.services;

import android.app.WindowConfiguration;
import android.content.res.Configuration;
import android.graphics.Rect;
import android.os.IBinder;
import android.view.AddWindowResult;
import android.view.IWindow;
import android.view.IWindowSession;
import android.view.SurfaceControl;
import android.view.WindowInsets;
import android.view.WindowLayout;
import android.view.WindowManager;
import android.view.WindowRelayoutResult;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Supplier;

/**
 * The window service's side of one process: says where each window of the app goes, so that Android's view
 * roots measure and lay them out. No window has a surface yet (M2), so Android draws none of them itself
 * and none gets input.
 */
final class WindowHandler extends Handler {
    private final Supplier<Configuration> screen;
    /** As each was last described: Android leaves the description out when nothing in it changed. */
    private final Map<IBinder, WindowManager.LayoutParams> windows = new HashMap<>();

    WindowHandler(Supplier<Configuration> screen) {
        super(IWindowSession.class);
        this.screen = screen;
    }

    AddWindowResult addToDisplay(IWindow window, WindowManager.LayoutParams attributes) {
        return add(window, attributes);
    }

    AddWindowResult addToDisplayAsUser(IWindow window, WindowManager.LayoutParams attributes) {
        return add(window, attributes);
    }

    synchronized int relayout(IWindow window, WindowManager.LayoutParams attributes, int width, int height,
            int visibility, int flags, int number, int lastSync, SurfaceControl surface,
            WindowRelayoutResult result) {
        WindowManager.LayoutParams known = windows.get(window.asBinder());
        if (known != null && result != null) {
            if (attributes != null) {
                known.copyFrom(attributes);
            }
            place(known, width, height, result);
        }
        return 0;
    }

    synchronized void relayoutAsync(IWindow window, WindowManager.LayoutParams attributes) {
        WindowManager.LayoutParams known = windows.get(window.asBinder());
        if (known != null && attributes != null) {
            known.copyFrom(attributes);
        }
    }

    synchronized void remove(IBinder window) {
        windows.remove(window);
    }

    private synchronized AddWindowResult add(IWindow window, WindowManager.LayoutParams attributes) {
        WindowManager.LayoutParams known = new WindowManager.LayoutParams();
        known.copyFrom(attributes);
        windows.put(window.asBinder(), known);
        AddWindowResult added = new AddWindowResult();
        added.returnCode = 0;
        added.appVisible = true;
        added.inTouchMode = true;
        added.relayoutResult = new WindowRelayoutResult();
        // It has not been measured yet, and so asks for no size.
        place(known, WindowLayout.UNSPECIFIED_LENGTH, WindowLayout.UNSPECIFIED_LENGTH, added.relayoutResult);
        return added;
    }

    /** Where a window of this description and size goes, by the same rules as on a phone. */
    private void place(WindowManager.LayoutParams attributes, int width, int height,
            WindowRelayoutResult result) {
        Configuration now = screen.get();
        Rect whole = new Rect(now.windowConfiguration.getBounds());
        result.insetsState.setDisplayFrame(whole);
        Rect clear = new Rect();
        result.insetsState.getDisplayCutoutSafe(clear);
        new WindowLayout().computeFrames(attributes, result.insetsState, clear, whole,
                WindowConfiguration.WINDOWING_MODE_FULLSCREEN, width, height,
                WindowInsets.Type.defaultVisible(), 1f, result.frames);
        result.mergedConfiguration.setConfiguration(now, new Configuration());
    }
}
