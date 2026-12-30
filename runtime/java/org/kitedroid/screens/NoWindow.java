package org.kitedroid.screens;

import android.app.Activity;
import android.app.Application;
import android.os.Bundle;
import android.view.ThreadedRenderer;
import android.view.WindowManager;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Proxy;
import java.util.Set;
import org.kitedroid.Hidden;

/**
 * What stands in for the window until there is one (M1.7 draws a screen, M2 shows it): each activity gets a
 * window manager that takes its view and puts it nowhere. So a screen is created, resumed and closed as
 * always, and its views are made, but nothing measures, draws or touches them, and it never has the focus.
 *
 * <p>Only the activity's own window goes nowhere. A dialog or a popup still asks Android's window manager,
 * which has no window service behind it yet.
 */
public final class NoWindow implements Application.ActivityLifecycleCallbacks {
    private static final Set<String> PLACING =
            Set.of("addView", "updateViewLayout", "removeView", "removeViewImmediate");

    private static final Hidden.Field<Activity, WindowManager> WINDOWS =
            Hidden.field(Activity.class, "mWindowManager");

    private NoWindow() {}

    /** Before any activity of the app is made, and before the app registers callbacks of its own. */
    public static void install(Application application) {
        // With nothing to draw on, Android's render thread would look for a display server that is not there.
        ThreadedRenderer.sRendererEnabled = false;
        application.registerActivityLifecycleCallbacks(new NoWindow());
    }

    @Override
    public void onActivityPreCreated(Activity activity, Bundle state) {
        WINDOWS.set(activity, nowhere(WINDOWS.get(activity)));
    }

    /** Android's own for everything that is asked of it, such as the display, and nothing for placing. */
    private static WindowManager nowhere(WindowManager real) {
        return (WindowManager) Proxy.newProxyInstance(
                NoWindow.class.getClassLoader(), new Class<?>[] {WindowManager.class},
                (self, method, arguments) -> {
                    if (PLACING.contains(method.getName())) {
                        return null;
                    }
                    try {
                        return method.invoke(real, arguments);
                    } catch (InvocationTargetException error) {
                        throw error.getCause();
                    }
                });
    }

    @Override
    public void onActivityCreated(Activity activity, Bundle state) {
        // Nothing to do.
    }

    @Override
    public void onActivityStarted(Activity activity) {
        // Nothing to do.
    }

    @Override
    public void onActivityResumed(Activity activity) {
        // Nothing to do.
    }

    @Override
    public void onActivityPaused(Activity activity) {
        // Nothing to do.
    }

    @Override
    public void onActivityStopped(Activity activity) {
        // Nothing to do.
    }

    @Override
    public void onActivitySaveInstanceState(Activity activity, Bundle state) {
        // Nothing to do.
    }

    @Override
    public void onActivityDestroyed(Activity activity) {
        // Nothing to do.
    }
}
