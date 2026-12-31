package org.kitedroid.window;

import android.app.WindowConfiguration;
import android.graphics.Rect;
import android.view.InsetsState;
import android.view.WindowInsets;
import android.view.WindowLayout;
import android.view.WindowManager;
import android.window.ClientWindowFrames;

/**
 * Where a window goes. What is asked and what is around it in, the frames out; it keeps nothing. The rules
 * are Android's own {@link WindowLayout}, which a phone's window service uses too, so there is nothing here
 * that could differ from a phone. There are no bars, no camera hole, and the whole screen is the app's.
 */
final class Placement {
    /** For a window that has not been measured yet, and so asks for no size. */
    static final int NOT_MEASURED = WindowLayout.UNSPECIFIED_LENGTH;

    private Placement() {}

    /**
     * @param screen the whole screen, in pixels
     * @param parent the frame of the window that this one belongs to, or null
     * @param width as measured by the app, or {@link #NOT_MEASURED}
     * @param frames filled in
     */
    static void place(WindowManager.LayoutParams asked, Rect screen, Rect parent, int width, int height,
            ClientWindowFrames frames) {
        InsetsState bars = new InsetsState();
        bars.setDisplayFrame(screen);
        Rect clear = new Rect();
        bars.getDisplayCutoutSafe(clear);
        frames.attachedFrame = parent == null ? null : new Rect(parent);
        new WindowLayout().computeFrames(asked, bars, clear, screen,
                WindowConfiguration.WINDOWING_MODE_FULLSCREEN, width, height,
                WindowInsets.Type.defaultVisible(), 1f, frames);
    }
}
