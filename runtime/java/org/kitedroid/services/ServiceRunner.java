package org.kitedroid.services;

import android.app.ActivityThread;
import android.app.IApplicationThread;
import android.app.IServiceConnection;
import android.app.Notification;
import android.app.Service;
import android.app.ServiceStartArgs;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ParceledListSlice;
import android.content.pm.ServiceInfo;
import android.content.res.CompatibilityInfo;
import android.os.Binder;
import android.os.IBinder;
import android.os.RemoteException;
import android.util.Log;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Consumer;
import org.kitedroid.Hidden;

/**
 * The app's own services, as the activity service runs them. Which calls a service gets, and in which order,
 * is decided here; {@code ActivityThread} makes them, with the code it has on a phone. Each is posted to the
 * main thread in the order asked.
 *
 * <p>A part that asks for a process of its own runs in the app's one: calls between two processes need a
 * transport that there is not yet (M11.1).
 */
public final class ServiceRunner {
    /** Set once, before the app's code; null in a test of the services alone. */
    Notifications notifications;

    private static final String TAG = "kite-droid";
    /** What the app sees of itself while a service of its runs: {@code PROCESS_STATE_SERVICE}. */
    private static final int STATE = 10;

    private static final Hidden.Method<ActivityThread, Object> THREAD =
            Hidden.method(ActivityThread.class, "getApplicationThread");

    private static final class Binding {
        final Intent intent;
        final IBinder token = new Binder();
        final List<Connection> connections = new ArrayList<>();
        IBinder published;
        /** onBind was asked for, and its answer has come: once in a service's life, as Android keeps it. */
        boolean requested;
        boolean received;
        /** onUnbind is owed when the last connection goes. */
        boolean bound;
        /** onUnbind asked to hear of the next to bind. */
        boolean rebind;

        Binding(Intent intent) {
            this.intent = intent;
        }
    }

    private record Connection(IServiceConnection asked, long flags) {}

    private static final class Running {
        final ServiceInfo info;
        final IBinder token = new Binder();
        final List<Binding> bindings = new ArrayList<>();
        boolean started;
        boolean sticky;
        int startId;
        boolean foreground;
        int type;

        Running(ServiceInfo info) {
            this.info = info;
        }

        ComponentName name() {
            return new ComponentName(info.packageName, info.name);
        }
    }

    private final AppHolder app;
    private final Map<String, Running> services = new LinkedHashMap<>();
    private Consumer<Boolean> claimed = on -> {};
    private Runnable emptied = () -> {};
    private boolean claims;
    private boolean hears;
    private boolean shares;

    ServiceRunner(AppHolder app) {
        this.app = app;
    }

    /** `then` hears when the first service says that it must go on, and when the last takes that back. */
    public synchronized void whenClaims(Consumer<Boolean> then) {
        claimed = then;
        if (claims) {
            then.accept(true);
        }
    }

    public synchronized void whenEmpty(Runnable then) {
        emptied = then;
    }

    public synchronized boolean empty() {
        return services.isEmpty();
    }

    /** The services to be started again where the app's process was ended: those that asked to stay. */
    public synchronized List<String> sticky() {
        return services.values().stream()
                .filter(one -> one.started && one.sticky)
                .map(one -> one.info.name)
                .toList();
    }

    /** With no intent, as Android restarts a sticky service. */
    public synchronized void restart(String className) {
        InstalledApp held = app.get();
        ServiceInfo info = held == null ? null : InstalledApp.named(held.info().services, className);
        if (info != null && info.enabled) {
            Running one = running(info);
            one.sticky = true;
            deliver(one, null);
        }
    }

    public synchronized ComponentName start(Intent intent) {
        ServiceInfo info = resolve(intent);
        if (info == null) {
            return null;
        }
        Running one = running(info);
        deliver(one, new Intent(intent));
        return one.name();
    }

    /** 1 where there was such a service to stop, 0 where not. */
    synchronized int stop(Intent intent) {
        ServiceInfo info = resolve(intent);
        Running one = info == null ? null : services.get(info.name);
        if (one == null) {
            return 0;
        }
        one.started = false;
        endIfUnused(one);
        return 1;
    }

    /** {@code stopSelf}: with a start's number, only where no start came after it. */
    synchronized boolean stopItself(ComponentName name, int startId) {
        Running one = services.get(name.getClassName());
        if (one == null || startId >= 0 && startId != one.startId) {
            return false;
        }
        one.started = false;
        endIfUnused(one);
        return true;
    }

    synchronized int bind(Intent intent, IServiceConnection connection, long flags) {
        ServiceInfo info = resolve(intent);
        if (info == null) {
            return 0;
        }
        Running one = services.get(info.name);
        if (one == null) {
            if ((flags & Context.BIND_AUTO_CREATE) == 0) {
                // The connection waits for nothing: a service nobody started is not made.
                return 1;
            }
            one = running(info);
        }
        Binding binding = one.bindings.stream()
                .filter(other -> other.intent.filterEquals(intent))
                .findFirst()
                .orElse(null);
        if (binding == null) {
            binding = new Binding(new Intent(intent));
            one.bindings.add(binding);
        }
        binding.connections.add(new Connection(connection, flags));
        if (binding.received) {
            connected(connection, one.name(), binding.published, false);
            if (binding.rebind) {
                askToBind(one, binding, true);
            }
        } else if (!binding.requested) {
            askToBind(one, binding, false);
        }
        return 1;
    }

    synchronized boolean unbind(IServiceConnection connection) {
        boolean found = false;
        for (Running one : new ArrayList<>(services.values())) {
            for (Binding binding : one.bindings) {
                if (!binding.connections.removeIf(
                        held -> held.asked().asBinder() == connection.asBinder())) {
                    continue;
                }
                found = true;
                if (binding.connections.isEmpty() && binding.bound) {
                    binding.bound = false;
                    binding.rebind = false;
                    later(thread -> thread.scheduleUnbindService(one.token, binding.token, binding.intent));
                }
            }
            if (found) {
                endIfUnused(one);
            }
        }
        return found;
    }

    /** What {@code onBind} answered. */
    synchronized void published(IBinder token, IBinder bindToken, IBinder binder) {
        Running one = running(token);
        Binding binding = one == null ? null : binding(one, bindToken);
        if (binding == null) {
            return;
        }
        binding.published = binder;
        binding.received = true;
        for (Connection held : binding.connections) {
            connected(held.asked(), one.name(), binder, false);
        }
    }

    /** {@code onUnbind} answered true: the next to bind is said to {@code onRebind}. */
    synchronized void unbound(IBinder token, IBinder bindToken) {
        Running one = running(token);
        Binding binding = one == null ? null : binding(one, bindToken);
        if (binding != null) {
            binding.rebind = true;
            if (!binding.connections.isEmpty()) {
                askToBind(one, binding, true);
            }
        }
    }

    /** What the last {@code onStartCommand} answered. */
    synchronized void done(IBinder token, int type, int answer) {
        Running one = running(token);
        if (one != null && type == ActivityThread.SERVICE_DONE_EXECUTING_START) {
            // START_REDELIVER_INTENT wants its intent back, which is not kept: better no start than null.
            one.sticky = answer == Service.START_STICKY;
        }
    }

    synchronized void foreground(ComponentName name, int id, Notification notification, int type,
            boolean keep) {
        Running one = services.get(name.getClassName());
        if (one == null) {
            return;
        }
        one.foreground = id != 0 && notification != null;
        if (notifications != null) {
            if (one.foreground) {
                notifications.foreground(one.info.name, id, notification);
            } else {
                notifications.background(one.info.name, keep);
            }
        }
        // -1: as the manifest says (T37).
        one.type = type == ServiceInfo.FOREGROUND_SERVICE_TYPE_MANIFEST
                ? one.info.getForegroundServiceType()
                : type;
        tellClaims();
    }

    synchronized int foregroundType(ComponentName name) {
        Running one = services.get(name.getClassName());
        return one == null || !one.foreground ? 0 : one.type;
    }

    private ServiceInfo resolve(Intent intent) {
        InstalledApp held = app.get();
        if (held == null) {
            return null;
        }
        List<android.content.pm.ResolveInfo> found = held.servicesFor(intent, null);
        return found.isEmpty() ? null : found.get(0).serviceInfo;
    }

    private Running running(ServiceInfo info) {
        Running one = services.get(info.name);
        if (one == null) {
            one = new Running(info);
            services.put(info.name, one);
            if (!info.processName.equals(info.applicationInfo.processName)) {
                Log.w(TAG, info.name + " asks for a process of its own, and runs in the app's one (M11.1)");
            }
            IBinder token = one.token;
            later(thread -> thread.scheduleCreateService(
                    token, info, CompatibilityInfo.DEFAULT_COMPATIBILITY_INFO, STATE));
        }
        return one;
    }

    private Running running(IBinder token) {
        for (Running one : services.values()) {
            if (one.token == token) {
                return one;
            }
        }
        return null;
    }

    private static Binding binding(Running one, IBinder bindToken) {
        return one.bindings.stream().filter(other -> other.token == bindToken).findFirst().orElse(null);
    }

    private void deliver(Running one, Intent intent) {
        one.started = true;
        ServiceStartArgs args = new ServiceStartArgs(false, ++one.startId, 0, intent);
        later(thread -> thread.scheduleServiceArgs(one.token, new ParceledListSlice<>(List.of(args))));
    }

    private void askToBind(Running one, Binding binding, boolean rebind) {
        binding.requested = true;
        binding.bound = true;
        binding.rebind = false;
        later(thread -> thread.scheduleBindService(
                one.token, binding.token, binding.intent, rebind, STATE, 0));
    }

    /** A service goes once it is neither started nor held by a connection that made it. */
    private void endIfUnused(Running one) {
        if (one.started || one.bindings.stream().flatMap(binding -> binding.connections.stream())
                .anyMatch(held -> (held.flags() & Context.BIND_AUTO_CREATE) != 0)) {
            return;
        }
        for (Iterator<Running> all = services.values().iterator(); all.hasNext();) {
            if (all.next() == one) {
                all.remove();
            }
        }
        // Connections that did not ask for the service to be made do not hold it, and hear of its end.
        for (Binding binding : one.bindings) {
            for (Connection held : binding.connections) {
                connected(held.asked(), one.name(), null, true);
            }
        }
        later(thread -> thread.scheduleStopService(one.token));
        if (notifications != null) {
            notifications.background(one.info.name, false);
        }
        tellClaims();
        if (services.isEmpty()) {
            emptied.run();
        }
    }

    /** Whether a service that must go on is one for the microphone. */
    public synchronized boolean microphone() {
        return hears;
    }

    /** Whether a service that must go on is one for sharing the screen. */
    public synchronized boolean screen() {
        return shares;
    }

    private void tellClaims() {
        boolean now = services.values().stream().anyMatch(one -> one.foreground);
        boolean microphone = services.values().stream().anyMatch(
                one -> one.foreground && (one.type & ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) != 0);
        boolean screen = services.values().stream().anyMatch(one -> one.foreground
                && (one.type & ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION) != 0);
        if (now != claims || microphone != hears || screen != shares) {
            claims = now;
            hears = microphone;
            shares = screen;
            claimed.accept(now);
        }
    }

    private interface Call {
        void on(IApplicationThread thread) throws RemoteException;
    }

    /** Each of these only puts a message on the main thread's queue. */
    private static void later(Call call) {
        try {
            call.on((IApplicationThread) THREAD.call(ActivityThread.currentActivityThread()));
        } catch (RemoteException impossible) {
            throw new IllegalStateException("a call within the process failed", impossible);
        }
    }

    private static void connected(
            IServiceConnection connection, ComponentName name, IBinder binder, boolean dead) {
        try {
            connection.connected(name, binder, null, dead);
        } catch (RemoteException | RuntimeException error) {
            Log.w(TAG, "a service connection failed", error);
        }
    }
}
