package org.kitedroid.services;

import android.app.IServiceConnection;
import android.content.ComponentName;
import android.content.Intent;
import android.net.LocalSocket;
import android.os.IBinder;
import android.os.Parcel;
import android.os.RemoteException;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Log;
import java.io.FileDescriptor;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;
import org.kitedroid.link.Relay;
import org.kitedroid.start.ChildProcess;

/**
 * The web view's drawing process, which it asks for as a service of its package. It is a process in a box of
 * its own, made by the desktop's side; the app says only that it wants one more. Without a desktop's side
 * there is none, and no page is drawn: never in the app's own process.
 */
public final class DrawingProcesses {
    private static final String TAG = "kite-droid";

    /** One process and those bound to it; guarded by the outer object. */
    private static final class Child {
        final ComponentName component;
        final List<IServiceConnection> connections = new ArrayList<>();
        Relay relay;
        IBinder service;
        boolean over;

        Child(ComponentName component) {
            this.component = component;
        }
    }

    private final Map<String, Child> children = new HashMap<>();
    private volatile Link link;

    public void join(Link desktop) {
        link = desktop;
    }

    /** Whether the process is coming: then the connection hears of it, or that there is none. */
    synchronized boolean bind(Intent intent, String instance, IServiceConnection connection) {
        Link desktop = link;
        ComponentName component = intent.getComponent();
        if (desktop == null) {
            return false;
        }
        String key = component.flattenToString() + " " + instance;
        Child child = children.get(key);
        if (child == null) {
            child = new Child(component);
            children.put(key, child);
            child.connections.add(connection);
            start(desktop, key, child, new Intent(intent));
        } else {
            child.connections.add(connection);
            if (child.service != null) {
                tell(connection, component, child.service, false);
            }
        }
        return true;
    }

    /** Whether it was one of ours. */
    synchronized boolean unbind(IServiceConnection connection) {
        for (Map.Entry<String, Child> one : children.entrySet()) {
            Child child = one.getValue();
            if (child.connections.removeIf(held -> held.asBinder() == connection.asBinder())) {
                if (child.connections.isEmpty()) {
                    children.remove(one.getKey());
                    end(child);
                }
                return true;
            }
        }
        return false;
    }

    private void start(Link desktop, String key, Child child, Intent intent) {
        desktop.requestFile(Message.request("child")).whenComplete((socket, error) -> {
            // Off the thread that reads the desktop's side: the call below takes as long as the process.
            new Thread(() -> started(key, child, intent, socket, error), "kite-droid child").start();
        });
    }

    private void started(String key, Child child, Intent intent, FileDescriptor socket, Throwable error) {
        IBinder service = null;
        Relay relay = null;
        try {
            if (error != null) {
                throw error;
            }
            relay = new Relay(new LocalSocket(socket), () -> {
                gone(key, child);
                close(socket);
            });
            relay.start();
            Parcel data = Parcel.obtain();
            Parcel reply = Parcel.obtain();
            data.writeString(child.component.getClassName());
            intent.writeToParcel(data, 0);
            if (relay.first().transact(ChildProcess.BIND, data, reply, 0)) {
                reply.setDataPosition(0);
                service = reply.readStrongBinder();
            }
        } catch (Throwable failed) {
            Log.w(TAG, "no drawing process", failed);
        }
        synchronized (this) {
            child.relay = relay;
            child.service = service;
            if (service == null || child.over || children.get(key) != child) {
                children.remove(key, child);
                for (IServiceConnection one : child.connections) {
                    tell(one, child.component, null, true);
                }
                end(child);
                return;
            }
            for (IServiceConnection one : child.connections) {
                tell(one, child.component, service, false);
            }
        }
    }

    /** The process is gone: its connections are told, as when a service's process dies. */
    private synchronized void gone(String key, Child child) {
        child.over = true;
        if (child.service != null && children.remove(key, child)) {
            for (IServiceConnection one : child.connections) {
                tell(one, child.component, null, false);
            }
        }
    }

    /** A LocalSocket made of a file leaves it open. */
    private static void close(FileDescriptor socket) {
        try {
            Os.close(socket);
        } catch (ErrnoException error) {
            Log.w(TAG, "cannot close the socket of a drawing process", error);
        }
    }

    private static void end(Child child) {
        if (child.relay != null) {
            child.relay.close();
        }
    }

    private static void tell(IServiceConnection connection, ComponentName component, IBinder service,
            boolean never) {
        try {
            connection.connected(component, service, null, never);
        } catch (RemoteException | RuntimeException error) {
            Log.w(TAG, "a service connection failed", error);
        }
    }
}
