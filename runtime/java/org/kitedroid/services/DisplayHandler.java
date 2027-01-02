package org.kitedroid.services;

import android.content.res.Configuration;
import android.hardware.display.IDisplayManager;
import android.hardware.display.WifiDisplayStatus;
import android.view.Display;
import android.view.DisplayInfo;
import java.util.List;
import org.kitedroid.screens.ScreenStack;

/** One screen, at its real density in real pixels (T16). Without it there is no window, or one of no size. */
final class DisplayHandler extends Handler {
    // Before the app has screens; until the desktop says its own (docs/PROTOCOL.md, `hello`, whose example
    // these are).
    private static final int WIDTH = 600;
    private static final int HEIGHT = 1000;
    private static final int DENSITY = 200;
    private static final float REFRESH = 60;
    /** How long before a frame is shown it must be drawn, in nanoseconds; the proof's figure. */
    private static final long DEADLINE = 5_000_000;

    private final AppHolder app;

    DisplayHandler(AppHolder app) {
        super(IDisplayManager.class);
        this.app = app;
    }

    int[] getDisplayIds() {
        return new int[] {Display.DEFAULT_DISPLAY};
    }

    /** No wireless screens. The media router reads it as it is made, without looking for nothing. */
    WifiDisplayStatus getWifiDisplayStatus() {
        return new WifiDisplayStatus();
    }

    DisplayInfo getDisplayInfo(int id) {
        if (id != Display.DEFAULT_DISPLAY) {
            return null;
        }
        int width = WIDTH;
        int height = HEIGHT;
        int density = DENSITY;
        ScreenStack screens = app.screens();
        if (screens != null) {
            Configuration now = screens.configuration();
            width = now.windowConfiguration.getBounds().width();
            height = now.windowConfiguration.getBounds().height();
            density = now.densityDpi;
        }
        DisplayInfo info = new DisplayInfo();
        info.displayId = Display.DEFAULT_DISPLAY;
        info.type = Display.TYPE_INTERNAL;
        info.state = Display.STATE_ON;
        info.name = "kite-droid screen";
        info.uniqueId = "kite-droid:0";
        info.logicalWidth = info.appWidth = width;
        info.logicalHeight = info.appHeight = height;
        info.smallestNominalAppWidth = info.largestNominalAppWidth = width;
        info.smallestNominalAppHeight = info.largestNominalAppHeight = height;
        info.logicalDensityDpi = density;
        info.physicalXDpi = info.physicalYDpi = density;
        Display.Mode mode = new Display.Mode(1, width, height, REFRESH);
        info.supportedModes = new Display.Mode[] {mode};
        info.modeId = info.defaultModeId = mode.getModeId();
        info.renderFrameRate = REFRESH;
        info.supportedColorModes = new int[] {Display.COLOR_MODE_DEFAULT};
        // No rates by the speed of scrolling; the web view reads the list without looking for it.
        info.frameRateVelocityMapping = List.of();
        info.presentationDeadlineNanos = DEADLINE;
        return info;
    }
}
