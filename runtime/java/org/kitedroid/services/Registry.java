package org.kitedroid.services;

import android.app.ActivityThread;
import android.content.Context;
import android.content.pm.FeatureInfo;
import android.os.Binder;
import android.os.IBinder;
import android.os.IInterface;
import android.os.IServiceManager;
import android.os.LocaleList;
import android.os.Service;
import android.os.ServiceManager;
import android.os.ServiceWithMetadata;
import android.util.Log;
import android.view.IWindowSession;
import java.io.File;
import java.lang.reflect.InvocationHandler;
import java.lang.reflect.Method;
import java.lang.reflect.Proxy;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicReference;
import org.kitedroid.Hidden;
import org.kitedroid.files.SharedFiles;
import org.kitedroid.screens.ScreenStack;
import org.kitedroid.start.Features;
import org.kitedroid.window.WindowSession;

/**
 * Android's system services, inside the app's own process. Every name has one, every interface of one is a
 * stand-in, and a call is answered by the interface's {@link Handler} or else with an empty value
 * ({@link Empty}) that is counted ({@link CallLog}). docs/SERVICES.md says what must be answered.
 *
 * <p>These are for Java. Native code asks the binder driver's stand-in, which knows no service.
 */
public final class Registry {
    private static final String TAG = "kite-droid";
    /**
     * Services this computer has no hardware for, by what the log calls it: asked for by name, there is none,
     * and Android's managers then say what they say on a device without it. No adapter for Bluetooth.
     */
    private static final Map<String, String> ABSENT = Map.of("bluetooth_manager", "Bluetooth");

    private static final Hidden.Field<ServiceManager, IServiceManager> MANAGER =
            Hidden.field(ServiceManager.class, "sServiceManager");

    /** By interface. Filled before the first stand-in is made, then only read, from any thread. */
    private final Map<Class<?>, Handler> handlers = new HashMap<>();
    private final Map<String, LocalBinder> services = new ConcurrentHashMap<>();
    /** The stand-ins for interfaces that calls return: one of each is enough. */
    private final Map<Class<?>, IInterface> returned = new ConcurrentHashMap<>();
    final CallLog calls = new CallLog();
    /** What the stand-ins know of the app. */
    private final AppHolder app;
    /** Null where only some handlers were asked for, as tests do. */
    private WindowSession windows;
    private ConnectivityHandler connectivity;
    private DrawingProcesses drawing;
    private SharedFiles files;
    private ServiceRunner runner;
    private Projections projections;
    private Broadcasts broadcasts;
    private Notifications notifications;
    private MediaSessions media;
    private Schedules schedules;

    /** Stops at the first handler that does not fit its interface. */
    Registry(List<Handler> list) {
        this(new AppHolder(), list);
    }

    private Registry(AppHolder app, List<Handler> list) {
        this.app = app;
        List<Handler> all = new ArrayList<>(list);
        all.add(new Manager());
        for (Handler handler : all) {
            handler.bind();
            if (handlers.put(handler.answered(), handler) != null) {
                throw new IllegalStateException("two handlers for " + handler.answered().getSimpleName());
            }
        }
    }

    /**
     * From now on every service that Android's Java code asks for is a stand-in of ours. Call it before
     * anything asks: some classes of Android keep the first answer. With {@code KD_CALLS=1} set, the
     * unanswered calls are printed when the process ends by itself. No app is known to them yet: see
     * {@link #installed}.
     */
    public static Registry install(Map<String, FeatureInfo> features) {
        AppHolder app = new AppHolder();
        WindowSession windows = new WindowSession(app::screens);
        AtomicReference<Registry> made = new AtomicReference<>();
        ConnectivityHandler connectivity = new ConnectivityHandler(System.getenv("KD_NETWORK"));
        WebViewHandler web = new WebViewHandler(new File(Features.WEB_VIEW),
                () -> {
            Context system = ActivityThread.currentActivityThread().getSystemContext();
            return system.getPackageManager();
        });
        DrawingProcesses drawing = new DrawingProcesses();
        SharedFiles files = new SharedFiles();
        ServiceRunner runner = new ServiceRunner(app);
        Projections projections = new Projections(runner::screen, own -> made.get().object(own));
        Broadcasts broadcasts = new Broadcasts(app);
        ActivityHandler activity = new ActivityHandler(app, drawing, files, runner, broadcasts);
        Notifications notifications = new Notifications(app, activity.pending);
        runner.notifications = notifications;
        MediaSessions media = new MediaSessions(own -> made.get().object(own));
        Schedules schedules = new Schedules(app, activity.pending, runner);
        Registry registry = install(app, List.of(
                connectivity,
                web,
                new PackageHandler(app, features, web, files),
                new PermissionHandler(app),
                new PermissionCheckerHandler(app),
                new AppOpsHandler(app),
                activity,
                new NotificationHandler(notifications),
                new SessionManagerHandler(media),
                new AlarmHandler(app, schedules.alarms()),
                new JobHandler(schedules.jobs()),
                new UriGrantsHandler(files),
                new ContentHandler(),
                new TaskHandler(app),
                new ClientHandler(app),
                new DisplayHandler(app, projections),
                new InputHandler(windows),
                new LocaleHandler(LocaleList.getDefault()),
                new UsersHandler(),
                new StorageHandler(new File("/data/media/0")),
                new ClipboardHandler(files),
                new ThermalHandler(),
                new MediaMetricsHandler(),
                new LocationHandler(),
                new VibratorHandler(),
                new BiometricHandler(),
                new WifiHandler(),
                new AutofillHandler(),
                new WindowManagerHandler(() -> (IWindowSession) made.get().standIn(IWindowSession.class)),
                new WindowHandler(windows),
                new InputMethodHandler(windows),
                new AudioHandler(),
                new CameraHandler(app, own -> made.get().object(own))));
        registry.windows = windows;
        registry.connectivity = connectivity;
        registry.drawing = drawing;
        registry.files = files;
        registry.runner = runner;
        registry.projections = projections;
        registry.broadcasts = broadcasts;
        registry.notifications = notifications;
        registry.media = media;
        registry.schedules = schedules;
        made.set(registry);
        if ("1".equals(System.getenv("KD_CALLS"))) {
            Runnable print = () -> System.out.print(registry.calls.report());
            Runtime.getRuntime().addShutdownHook(new Thread(print));
        }
        return registry;
    }

    /** The connection's side; null where only some handlers were asked for. */
    public ConnectivityHandler connectivity() {
        return connectivity;
    }

    /** The web view's drawing processes; null where only some handlers were asked for. */
    public DrawingProcesses drawingProcesses() {
        return drawing;
    }

    /** The person's files; null where only some handlers were asked for. */
    public SharedFiles files() {
        return files;
    }

    /** The window service's side; null where only some handlers were asked for. */
    public WindowSession windows() {
        return windows;
    }

    /** The app's own services; null where only some handlers were asked for. */
    public ServiceRunner services() {
        return runner;
    }

    public MediaSessions media() {
        return media;
    }

    public Schedules schedules() {
        return schedules;
    }

    public Notifications notifications() {
        return notifications;
    }

    public Broadcasts broadcasts() {
        return broadcasts;
    }

    static Registry install(List<Handler> handlers) {
        return install(new AppHolder(), handlers);
    }

    private static Registry install(AppHolder app, List<Handler> handlers) {
        Registry registry = new Registry(app, handlers);
        MANAGER.set(null, (IServiceManager) registry.standInFor(IServiceManager.class, new Binder()));
        return registry;
    }

    /** From now on the package and permission services know this app: the only one there is. */
    public void installed(InstalledApp held) {
        app.hold(held);
        if (files != null) {
            files.installed(held.application());
        }
    }

    /** And the activity task services move these, and the windows follow them. */
    public void shown(ScreenStack screens) {
        app.hold(screens);
        if (projections != null) {
            screens.sharing(projections::consent);
        }
        if (files != null) {
            screens.elsewhere(files.pickers());
        }
        screens.whenChanged(windows::screensChanged);
    }

    /** A stand-in for one of many objects of an interface, such as a session, answered by {@code own}. */
    IInterface object(Handler own) {
        own.bind();
        Binder binder = new Binder();
        IInterface face = face(own.answered(), binder, own);
        binder.attachInterface(face, own.answered().getName());
        return face;
    }

    /** The stand-in for an interface that is not asked for by a service's name. */
    IInterface standIn(Class<?> type) {
        return returned.computeIfAbsent(type, wanted -> new LocalBinder(null).face(wanted));
    }

    private LocalBinder service(String name) {
        calls.asked(name);
        String missing = ABSENT.get(name);
        if (missing != null) {
            Absent.once(missing);
            return null;
        }
        return services.computeIfAbsent(name, LocalBinder::new);
    }

    private IInterface standInFor(Class<?> type, IBinder binder) {
        return face(type, binder, null);
    }

    /** {@code own} answers for it, or else the service's handler of that interface, where there is one. */
    private IInterface face(Class<?> type, IBinder binder, Handler own) {
        InvocationHandler answer = (self, method, arguments) -> {
            if (method.getDeclaringClass() == Object.class) {
                return ofObject(self, type, method, arguments);
            }
            if (arguments == null && method.getName().equals("asBinder")) {
                return binder;
            }
            Handler handler = own != null ? own : handlers.get(type);
            if (handler != null && handler.answers(method)) {
                return handler.answer(method, arguments);
            }
            calls.unanswered(method);
            Class<?> result = method.getReturnType();
            // Another service's interface: the caller goes on to call it, so null will not do.
            return isInterfaceOfAService(result) ? standIn(result) : Empty.of(result);
        };
        ClassLoader loader = Registry.class.getClassLoader();
        return (IInterface) Proxy.newProxyInstance(loader, new Class<?>[] {type}, answer);
    }

    private static boolean isInterfaceOfAService(Class<?> type) {
        return type.isInterface() && type != IInterface.class && IInterface.class.isAssignableFrom(type);
    }

    /** equals, hashCode and toString: maps and sets need them. */
    private static Object ofObject(Object self, Class<?> type, Method method, Object[] arguments) {
        return switch (method.getName()) {
            case "equals" -> self == arguments[0];
            case "hashCode" -> System.identityHashCode(self);
            default -> "stand-in for " + type.getName();
        };
    }

    /**
     * What a service's name stands for. {@code IThing.Stub.asInterface} asks it for the interface by its full
     * name, and so which interface a service has need not be written down anywhere.
     */
    private final class LocalBinder extends Binder {
        /** Null for a stand-in that a call returned. */
        private final String name;
        private final Map<String, IInterface> faces = new ConcurrentHashMap<>();

        LocalBinder(String name) {
            this.name = name;
        }

        @Override
        public IInterface queryLocalInterface(String descriptor) {
            IInterface made = faces.get(descriptor);
            if (made != null) {
                return made;
            }
            try {
                Class<?> type = Class.forName(descriptor, false, Registry.class.getClassLoader());
                return isInterfaceOfAService(type) ? face(type) : null;
            } catch (ClassNotFoundException error) {
                Log.w(TAG, "service " + name + ": asked for " + descriptor + ", which is no interface here");
                return null;
            }
        }

        IInterface face(Class<?> type) {
            if (name != null && handlers.containsKey(type)) {
                calls.answered(name);
            }
            return faces.computeIfAbsent(type.getName(), ignored -> standInFor(type, this));
        }
    }

    /** The list of services itself is a service: every name is in it. */
    private final class Manager extends Handler {
        Manager() {
            super(IServiceManager.class);
        }

        IBinder getService(String name) {
            return service(name);
        }

        IBinder checkService(String name) {
            return service(name);
        }

        Service getService2(String name) {
            return wrapped(name);
        }

        Service checkService2(String name) {
            return wrapped(name);
        }

        private Service wrapped(String name) {
            ServiceWithMetadata found = new ServiceWithMetadata();
            found.service = service(name);
            return Service.serviceWithMetadata(found);
        }
    }
}
