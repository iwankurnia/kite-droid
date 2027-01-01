package org.kitedroid.services;

import android.app.ActivityThread;
import android.content.Context;
import android.os.Looper;
import com.android.internal.os.ApplicationSharedMemory;
import org.kitedroid.start.Features;

/**
 * The system's context for tests that need one (the services, MediaRecorder): the stand-ins for Android's
 * services and the system context, set up once as an app's start does (T12).
 */
public final class SystemContext {
    private static Context context;
    private static Registry registry;

    private SystemContext() {}

    // prepareMainLooper is deprecated, and ActivityThread wants a main looper to be there.
    @SuppressWarnings("deprecation")
    public static synchronized Context get() {
        if (context == null) {
            Looper.prepareMainLooper();
            // With Wi-Fi: Android hands out its manager only where it is claimed.
            registry = Registry.install(Features.here(true));
            // As every app's process does before its first manager (start/AppStart).
            ActivityThread.initializeMainlineModules();
            ApplicationSharedMemory.setInstance(ApplicationSharedMemory.create());
            context = ActivityThread.systemMain().getSystemContext();
        }
        return context;
    }

    public static synchronized Registry registry() {
        get();
        return registry;
    }
}
