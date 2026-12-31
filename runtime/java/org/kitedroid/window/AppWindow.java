package org.kitedroid.window;

import android.content.res.Configuration;
import android.graphics.Rect;
import android.os.IBinder;
import android.view.IWindow;
import android.view.InputChannel;
import android.view.WindowManager;

/** One window of the app's as the session knows it. Guarded by the session. */
final class AppWindow {
    final IWindow window;
    /** The window this one belongs to, such as a menu's, or null. */
    final AppWindow parent;
    /** As last described: Android leaves the description out when nothing in it changed. */
    final WindowManager.LayoutParams asked = new WindowManager.LayoutParams();
    final Rect frame = new Rect();
    /** Our end of the way that touches and keys take, or null where the window wants none. */
    final InputChannel input;
    int width = Placement.NOT_MEASURED;
    int height = Placement.NOT_MEASURED;
    /** Whether the app wants it shown; its screen may be hidden all the same. */
    boolean shown;
    /** What its frame was worked out for. */
    Configuration placedFor;

    AppWindow(IWindow window, AppWindow parent, WindowManager.LayoutParams asked, InputChannel input) {
        this.window = window;
        this.parent = parent;
        this.asked.copyFrom(asked);
        this.input = input;
    }

    /** What the window that all of this hangs on was opened for: a screen's token, or something else. */
    IBinder token() {
        return parent == null ? asked.token : parent.token();
    }

    boolean takesKeys() {
        return (asked.flags & WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE) == 0;
    }

    /** How far above its parent, by the kind of window: what is negative lies under it, as a video does. */
    int layer() {
        return switch (asked.type) {
            case WindowManager.LayoutParams.TYPE_APPLICATION_MEDIA -> -2;
            case WindowManager.LayoutParams.TYPE_APPLICATION_MEDIA_OVERLAY -> -1;
            case WindowManager.LayoutParams.TYPE_APPLICATION_SUB_PANEL -> 2;
            case WindowManager.LayoutParams.TYPE_APPLICATION_ABOVE_SUB_PANEL -> 3;
            default -> 1;
        };
    }
}
