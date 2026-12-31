package org.kitedroid.window;

import android.content.res.Configuration;
import android.graphics.Rect;

/** Android's description of the one screen an app sees: as large as its window on the desktop. */
public final class AppConfiguration {
    private AppConfiguration() {}

    /** The same as before, for a window of this size in pixels and this many pixels to the inch. */
    public static Configuration sized(Configuration before, int width, int height, int density) {
        Configuration sized = new Configuration(before);
        Rect whole = new Rect(0, 0, width, height);
        sized.windowConfiguration.setBounds(whole);
        sized.windowConfiguration.setMaxBounds(whole);
        sized.windowConfiguration.setAppBounds(whole);
        sized.densityDpi = density;
        sized.screenWidthDp = width * 160 / density;
        sized.screenHeightDp = height * 160 / density;
        sized.smallestScreenWidthDp = Math.min(sized.screenWidthDp, sized.screenHeightDp);
        sized.orientation =
                width > height ? Configuration.ORIENTATION_LANDSCAPE : Configuration.ORIENTATION_PORTRAIT;
        return sized;
    }
}
