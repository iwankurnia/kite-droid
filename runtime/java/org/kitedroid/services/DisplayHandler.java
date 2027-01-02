package org.kitedroid.services;

import android.content.res.Configuration;
import android.hardware.display.IDisplayManager;
import android.hardware.display.IVirtualDisplayCallback;
import android.hardware.display.VirtualDisplayConfig;
import android.hardware.display.WifiDisplayStatus;
import android.media.projection.IMediaProjection;
import android.os.IBinder;
import android.os.RemoteException;
import android.util.Log;
import android.view.Display;
import android.view.DisplayInfo;
import android.view.Surface;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.kitedroid.camera.Share;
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
    private final Projections projections;
    /** The displays that shares of the screen are drawn into, by the app's word for each. */
    private final Map<IBinder, Virtual> shared = new HashMap<>();
    private int lastDisplay = Display.DEFAULT_DISPLAY;

    private static final class Virtual {
        int id;
        int width;
        int height;
        int density;
        String name;
        Share share;
    }

    DisplayHandler(AppHolder app, Projections projections) {
        super(IDisplayManager.class);
        this.app = app;
        this.projections = projections;
    }

    /** Only a share of the screen gets a display of its own. */
    synchronized int createVirtualDisplay(VirtualDisplayConfig config, IVirtualDisplayCallback callback,
            IMediaProjection projection, String packageName) {
        ProjectionHandler held = projections.of(projection);
        if (held == null) {
            throw new SecurityException("only a share of the screen gets a display of its own");
        }
        Virtual display = new Virtual();
        display.share = held.display(() -> stopped(callback));
        display.id = ++lastDisplay;
        display.width = config.getWidth();
        display.height = config.getHeight();
        display.density = config.getDensityDpi();
        display.name = config.getName();
        shared.put(callback.asBinder(), display);
        display.share.into(config.getSurface(), display.width, display.height);
        return display.id;
    }

    synchronized void setVirtualDisplaySurface(IVirtualDisplayCallback callback, Surface surface) {
        Virtual display = shared.get(callback.asBinder());
        if (display != null) {
            display.share.to(surface);
        }
    }

    synchronized void resizeVirtualDisplay(IVirtualDisplayCallback callback, int width, int height,
            int density) {
        Virtual display = shared.get(callback.asBinder());
        if (display != null) {
            display.width = width;
            display.height = height;
            display.density = density;
            display.share.resize(width, height);
        }
    }

    synchronized void releaseVirtualDisplay(IVirtualDisplayCallback callback) {
        Virtual display = shared.remove(callback.asBinder());
        if (display != null) {
            display.share.into(null, 0, 0);
        }
    }

    private void stopped(IVirtualDisplayCallback callback) {
        synchronized (this) {
            shared.remove(callback.asBinder());
        }
        try {
            callback.onStopped();
        } catch (RemoteException error) {
            Log.w("kite-droid", "the app did not hear that its display is gone", error);
        }
    }

    private synchronized Virtual virtual(int id) {
        return shared.values().stream().filter(one -> one.id == id).findFirst().orElse(null);
    }

    int[] getDisplayIds() {
        return new int[] {Display.DEFAULT_DISPLAY};
    }

    /** No wireless screens. The media router reads it as it is made, without looking for nothing. */
    WifiDisplayStatus getWifiDisplayStatus() {
        return new WifiDisplayStatus();
    }

    DisplayInfo getDisplayInfo(int id) {
        Virtual virtual = id == Display.DEFAULT_DISPLAY ? null : virtual(id);
        if (id != Display.DEFAULT_DISPLAY && virtual == null) {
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
        if (virtual != null) {
            width = virtual.width;
            height = virtual.height;
            density = virtual.density;
        }
        DisplayInfo info = new DisplayInfo();
        info.displayId = id;
        info.type = virtual == null ? Display.TYPE_INTERNAL : Display.TYPE_VIRTUAL;
        info.state = Display.STATE_ON;
        info.name = virtual == null ? "kite-droid screen" : virtual.name;
        info.uniqueId = "kite-droid:" + id;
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
