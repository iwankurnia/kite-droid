package org.kitedroid.start;

import android.app.ActivityThread;
import android.app.ActivityManager;
import android.app.Application;
import android.app.Instrumentation;
import android.app.LoadedApk;
import android.app.ResourcesManager;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.FeatureInfo;
import android.content.pm.PackageInfo;
import android.content.pm.ProviderInfo;
import android.content.pm.SystemFeaturesCache;
import android.content.res.CompatibilityInfo;
import android.content.res.Configuration;
import android.ddm.DdmHandleAppName;
import android.graphics.Typeface;
import android.hardware.display.DisplayManagerGlobal;
import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.LocaleList;
import android.os.Looper;
import android.os.Process;
import android.os.StrictMode;
import android.security.keystore2.AndroidKeyStoreProvider;
import android.security.net.config.NetworkSecurityConfigProvider;
import android.util.ArrayMap;
import android.view.Display;
import android.view.DisplayInfo;
import android.view.ThreadedRenderer;
import com.android.internal.os.ApplicationSharedMemory;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TimeZone;
import org.kitedroid.Hidden;
import org.kitedroid.camera.Cameras;
import org.kitedroid.files.SharedFiles;
import org.kitedroid.media.Media;
import org.kitedroid.screens.ScreenStack;
import org.kitedroid.services.ConnectivityHandler;
import org.kitedroid.services.Broadcasts;
import org.kitedroid.services.MediaSessions;
import org.kitedroid.services.Notifications;
import org.kitedroid.services.DrawingProcesses;
import org.kitedroid.services.InstalledApp;
import org.kitedroid.services.Registry;
import org.kitedroid.services.Schedules;
import org.kitedroid.services.ServiceRunner;
import org.kitedroid.window.FrameClock;
import org.kitedroid.window.WindowSession;
import org.kitedroid.window.Layers;
import org.kitedroid.window.AppConfiguration;

/**
 * Starts an app as Android's {@code ActivityThread.handleBindApplication} does. The order is the whole
 * difficulty (T10): compare with Android's source before changing it.
 *
 * <p>Two halves. {@link #prepare} does what is the same for every app, and knows nothing of any;
 * {@link #bind} does the rest. M8.3 will prepare once and bind in many copies of the prepared process, so
 * nothing that depends on the app may move up.
 */
public final class AppStart {
    private static final Hidden.Field<ActivityThread, Boolean> SYSTEM_THREAD =
            Hidden.field(ActivityThread.class, "mSystemThread");
    private static final Hidden.Field<ActivityThread, Handler> MAIN_HANDLER =
            Hidden.field(ActivityThread.class, "sMainThreadHandler");
    private static final Hidden.Field<ActivityThread, Object> BOUND =
            Hidden.field(ActivityThread.class, "mBoundApplication");
    private static final Hidden.Field<ActivityThread, Instrumentation> INSTRUMENTATION =
            Hidden.field(ActivityThread.class, "mInstrumentation");
    private static final Hidden.Field<ActivityThread, Application> APPLICATION =
            Hidden.field(ActivityThread.class, "mInitialApplication");
    private static final Hidden.Field<ActivityThread, Object> PROFILER =
            Hidden.field(ActivityThread.class, "mProfiler");
    private static final Hidden.Constructor<Object> NEW_PROFILER =
            Hidden.constructor(Hidden.type("android.app.ActivityThread$Profiler"));
    private static final Hidden.Method<ActivityThread, Void> INSTALL_PROVIDERS =
            Hidden.method(ActivityThread.class, "installContentProviders", Context.class, List.class);

    private static final Hidden.Field<Object, Boolean> ALLOCATOR_WARMED =
            Hidden.field(Hidden.type("android.view.ViewRootImpl"), "sPreInitializedBufferAllocator");

    private static final Hidden.Method<Service, Void> ATTACH = Hidden.method(Service.class, "attach",
            Context.class, ActivityThread.class, String.class, IBinder.class, Application.class,
            Object.class);
    private static final Hidden.Type BIND_DATA = Hidden.type("android.app.ActivityThread$AppBindData");
    private static final Hidden.Constructor<Object> NEW_BIND_DATA = Hidden.constructor(BIND_DATA);
    private static final Hidden.Field<Object, String> PROCESS_NAME = Hidden.field(BIND_DATA, "processName");
    private static final Hidden.Field<Object, ApplicationInfo> APP_INFO = Hidden.field(BIND_DATA, "appInfo");
    private static final Hidden.Field<Object, CompatibilityInfo> COMPAT =
            Hidden.field(BIND_DATA, "compatInfo");
    private static final Hidden.Field<Object, Configuration> CONFIG = Hidden.field(BIND_DATA, "config");
    private static final Hidden.Field<Object, List<ProviderInfo>> PROVIDERS =
            Hidden.field(BIND_DATA, "providers");
    private static final Hidden.Field<Object, LoadedApk> LOADED = Hidden.field(BIND_DATA, "info");

    private static final Hidden.Method<Object, Context> APP_CONTEXT = Hidden.method(
            Hidden.type("android.app.ContextImpl"),
            "createAppContext",
            ActivityThread.class,
            LoadedApk.class);
    private static final Hidden.Method<Instrumentation, Void> BASIC_INIT =
            Hidden.method(Instrumentation.class, "basicInit", ActivityThread.class);

    private static final Hidden.Type VM = Hidden.type("dalvik.system.VMRuntime");
    private static final Hidden.Method<Object, Object> THE_VM = Hidden.method(VM, "getRuntime");
    private static final Hidden.Method<Object, Void> TARGET_SDK =
            Hidden.method(VM, "setTargetSdkVersion", int.class);
    private static final Hidden.Method<Object, Void> DATA_FOLDER =
            Hidden.method(VM, "setProcessDataDirectory", String.class);

    private static boolean prepared;

    private final Stages stages;
    private final Registry registry;
    private final ActivityThread thread;
    private final Configuration screen;
    private boolean bound;
    private ScreenStack screens;
    private InstalledApp installed;

    private AppStart(Stages stages, Registry registry, ActivityThread thread, Configuration screen) {
        this.stages = stages;
        this.registry = registry;
        this.thread = thread;
        this.screen = screen;
    }

    /**
     * Everything that does not know which app it is for. Once per process, on the main thread, before
     * anything of Android's has asked for a service.
     */
    public static AppStart prepare(ArrayMap<String, FeatureInfo> features) {
        if (prepared) {
            throw new IllegalStateException("this process is prepared already");
        }
        prepared = true;
        Stages stages = new Stages();
        prepareMainThread();
        Registry registry = stages.get("stand-in services", () -> Registry.install(features));
        // Before anything of Android's asks for sound (docs/sound.md).
        stages.run("sound", Media::install);
        stages.run("cameras", Cameras::install);
        // Before anything draws (T12).
        stages.run("shared settings block",
                () -> ApplicationSharedMemory.setInstance(ApplicationSharedMemory.create()));
        stages.run("compatibility rules", Changes::read);
        // Without a graphics chip Android draws on the processor, and has no use for its render thread.
        ThreadedRenderer.sRendererEnabled = stages.get("graphics", Layers::install);
        // The first window would warm up the phone's buffer allocator, which aborts without one (T22).
        ALLOCATOR_WARMED.set(null, true);
        ActivityThread thread = stages.get("activity thread", ActivityThread::systemMain);
        // Looked at whenever a screen has been resumed and the main thread is idle.
        PROFILER.set(thread, NEW_PROFILER.call());
        Configuration screen = stages.get("screen configuration", () -> configureScreen(thread));
        stages.run("mainline modules", ActivityThread::initializeMainlineModules);
        stages.run("key store provider", AndroidKeyStoreProvider::install);
        stages.run("features", () -> SystemFeaturesCache.setInstance(new SystemFeaturesCache(features)));
        stages.run("fonts", Typeface::loadPreinstalledSystemFontMap);
        FrameClock.start();
        return new AppStart(stages, registry, thread, screen);
    }

    /** As an app's process has it. Android's own start does this, so it is deprecated for everybody else. */
    @SuppressWarnings("deprecation")
    private static void prepareMainThread() {
        if (Looper.getMainLooper() == null) {
            Looper.prepareMainLooper();
        }
    }

    /** Android's package service as this process has it, for reading a package without starting it. */
    public Context systemContext() {
        return thread.getSystemContext();
    }

    /** The activities of the app, from the moment it is bound. */
    /** The window service's side of the process. */
    public ConnectivityHandler connectivity() {
        return registry.connectivity();
    }

    public ServiceRunner services() {
        return registry.services();
    }

    public MediaSessions media() {
        return registry.media();
    }

    public Schedules schedules() {
        return registry.schedules();
    }

    public Notifications notifications() {
        return registry.notifications();
    }

    public Broadcasts broadcasts() {
        return registry.broadcasts();
    }

    public DrawingProcesses drawingProcesses() {
        return registry.drawingProcesses();
    }

    public SharedFiles files() {
        return registry.files();
    }

    public WindowSession windows() {
        return registry.windows();
    }

    /** The app that was bound; null before. */
    public InstalledApp app() {
        return installed;
    }

    public ScreenStack screens() {
        return screens;
    }

    /** The app of this package file, started up to the end of its {@code Application.onCreate}. */
    public Application bind(File apk) throws BadPackage, StartFailed {
        if (bound) {
            throw new IllegalStateException("this process has its app already");
        }
        bound = true;
        try {
            InstalledApp app = stages.get("package", () -> install(apk));
            Object data = stages.get("bind data", () -> bindData(app));
            LoadedApk loaded = stages.get("loaded apk", () -> load(app, data));
            stages.run("instrumentation", this::instrument);
            Application application = stages.get("application", () -> makeApplication(loaded));
            stages.run("providers", () -> makeProviders(application, PROVIDERS.get(data)));
            stages.run("onCreate", () -> create(application));
            return application;
        } catch (Unreadable unreadable) {
            throw unreadable.why;
        } catch (RuntimeException | LinkageError error) {
            throw new StartFailed(stages.running(), error);
        }
    }

    /**
     * One service of a package, for a process that runs nothing else. The package's application is made
     * first, as on a phone; its screens and providers are not.
     *
     * @return what the service's {@code onBind} answered
     */
    public IBinder serve(PackageInfo info, String service, Intent intent) throws StartFailed {
        if (bound) {
            throw new IllegalStateException("this process has its app already");
        }
        bound = true;
        try {
            InstalledApp app = InstalledApp.of(info, Map.of());
            makeFolder(app.application().dataDir);
            makeFolder(app.application().deviceProtectedDataDir);
            registry.installed(app);
            Object data = bindData(app);
            LoadedApk loaded = load(app, data);
            instrument();
            Application application = makeApplication(loaded);
            create(application);
            Object instance = loaded.getClassLoader().loadClass(service).getConstructor().newInstance();
            Service made = (Service) instance;
            ATTACH.call(made, APP_CONTEXT.call(null, thread, loaded), thread, service, new Binder(),
                    application, ActivityManager.getService());
            made.onCreate();
            return made.onBind(intent);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            throw new StartFailed("service " + service, error);
        }
    }

    private InstalledApp install(File apk) {
        InstalledApp app;
        Context system = thread.getSystemContext();
        try {
            app = PackageReader.read(system.getPackageManager(), apk);
        } catch (BadPackage bad) {
            throw new Unreadable(bad);
        }
        makeFolder(app.application().dataDir);
        makeFolder(app.application().deviceProtectedDataDir);
        registry.installed(app);
        installed = app;
        screens = new ScreenStack(thread, app, screen);
        registry.shown(screens);
        return app;
    }

    /** The app's own, and nobody else's. Nothing in it outlives the box; real folders come with M3. */
    private static void makeFolder(String path) {
        try {
            Files.createDirectories(new File(path).toPath(), PosixFilePermissions.asFileAttribute(
                    PosixFilePermissions.fromString("rwx------")));
        } catch (IOException error) {
            throw new IllegalStateException("cannot make the app's folder " + path, error);
        }
    }

    private Object bindData(InstalledApp app) {
        ApplicationInfo info = app.application();
        // Both before the application is made: without the handler, the first app that saves its settings
        // from another thread stops (T11).
        SYSTEM_THREAD.set(thread, false);
        if (MAIN_HANDLER.get(null) == null) {
            MAIN_HANDLER.set(null, thread.getHandler());
        }
        Object data = NEW_BIND_DATA.call();
        PROCESS_NAME.set(data, info.processName);
        APP_INFO.set(data, info);
        COMPAT.set(data, CompatibilityInfo.DEFAULT_COMPATIBILITY_INFO);
        CONFIG.set(data, new Configuration(screen));
        PROVIDERS.set(data, app.providers());
        BOUND.set(thread, data);

        Process.setArgV0(info.processName);
        DdmHandleAppName.setAppName(info.processName, info.packageName, 0);
        Object vm = THE_VM.call(null);
        TARGET_SDK.call(vm, info.targetSdkVersion);
        // Before any code of the app's asks what it gets (T69).
        Changes.apply(info.targetSdkVersion);
        DATA_FOLDER.call(vm, info.dataDir);
        android.graphics.Compatibility.setTargetSdkVersion(info.targetSdkVersion);
        TimeZone.setDefault(null);
        LocaleList.setDefault(screen.getLocales());
        StrictMode.initThreadDefaults(info);
        StrictMode.initVmDefaults(info);
        return data;
    }

    private LoadedApk load(InstalledApp app, Object data) {
        LoadedApk loaded =
                thread.getPackageInfoNoCheck(app.application(), CompatibilityInfo.DEFAULT_COMPATIBILITY_INFO);
        LOADED.set(data, loaded);
        return loaded;
    }

    private void instrument() {
        Instrumentation instrumentation = new Instrumentation();
        BASIC_INIT.call(instrumentation, thread);
        INSTRUMENTATION.set(thread, instrumentation);
    }

    private Application makeApplication(LoadedApk loaded) {
        // Before any code of the app's: it sets whom the app trusts on the network.
        NetworkSecurityConfigProvider.install(APP_CONTEXT.call(null, thread, loaded));
        Application application = loaded.makeApplicationInner(false, null);
        APPLICATION.set(thread, application);
        return application;
    }

    /** Before the application's {@code onCreate}: apps count on it. */
    private void makeProviders(Application application, List<ProviderInfo> providers) {
        if (!providers.isEmpty()) {
            INSTALL_PROVIDERS.call(thread, application, new ArrayList<>(providers));
        }
    }

    private void create(Application application) {
        Instrumentation instrumentation = INSTRUMENTATION.get(thread);
        instrumentation.onCreate(null);
        instrumentation.callApplicationOnCreate(application);
    }

    /** The configuration of the one screen, as the display service describes it. */
    private static Configuration configureScreen(ActivityThread thread) {
        DisplayInfo display = DisplayManagerGlobal.getInstance().getDisplayInfo(Display.DEFAULT_DISPLAY);
        Context system = thread.getSystemContext();
        Configuration screen = AppConfiguration.sized(system.getResources().getConfiguration(),
                display.logicalWidth, display.logicalHeight, display.logicalDensityDpi);
        ResourcesManager.getInstance().applyConfigurationToResources(screen, null);
        return screen;
    }

    /** Carries a {@link BadPackage} out of a stage. */
    private static final class Unreadable extends RuntimeException {
        private static final long serialVersionUID = 1;
        private final BadPackage why;

        Unreadable(BadPackage why) {
            super(why);
            this.why = why;
        }
    }
}
