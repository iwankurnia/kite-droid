package org.kitedroid.services;

import android.hardware.display.IDisplayManager;
import android.view.Display;
import android.view.DisplayInfo;

/** One screen, at its real density in real pixels (T16). Without it there is no window, or one of no size. */
final class DisplayHandler extends Handler {
    // Until the desktop says its own (docs/PROTOCOL.md, `hello`, whose example these are).
    private static final int WIDTH = 600;
    private static final int HEIGHT = 1000;
    private static final int DENSITY = 200;
    private static final float REFRESH = 60;
    /** How long before a frame is shown it must be drawn, in nanoseconds; the proof's figure. */
    private static final long DEADLINE = 5_000_000;

    DisplayHandler() {
        super(IDisplayManager.class);
    }

    int[] getDisplayIds() {
        return new int[] {Display.DEFAULT_DISPLAY};
    }

    DisplayInfo getDisplayInfo(int id) {
        if (id != Display.DEFAULT_DISPLAY) {
            return null;
        }
        DisplayInfo info = new DisplayInfo();
        info.displayId = Display.DEFAULT_DISPLAY;
        info.type = Display.TYPE_INTERNAL;
        info.state = Display.STATE_ON;
        info.name = "kite-droid screen";
        info.uniqueId = "kite-droid:0";
        info.logicalWidth = info.appWidth = WIDTH;
        info.logicalHeight = info.appHeight = HEIGHT;
        info.smallestNominalAppWidth = info.largestNominalAppWidth = WIDTH;
        info.smallestNominalAppHeight = info.largestNominalAppHeight = HEIGHT;
        info.logicalDensityDpi = DENSITY;
        info.physicalXDpi = info.physicalYDpi = DENSITY;
        Display.Mode mode = new Display.Mode(1, WIDTH, HEIGHT, REFRESH);
        info.supportedModes = new Display.Mode[] {mode};
        info.modeId = info.defaultModeId = mode.getModeId();
        info.renderFrameRate = REFRESH;
        info.supportedColorModes = new int[] {Display.COLOR_MODE_DEFAULT};
        info.presentationDeadlineNanos = DEADLINE;
        return info;
    }
}
