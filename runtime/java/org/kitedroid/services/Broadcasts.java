package org.kitedroid.services;

import android.Manifest;
import android.app.ActivityThread;
import android.app.IApplicationThread;
import android.content.ComponentName;
import android.content.IIntentReceiver;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ActivityInfo;
import android.content.res.CompatibilityInfo;
import android.content.res.Resources;
import android.content.res.XmlResourceParser;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Looper;
import android.os.RemoteException;
import android.util.Log;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.kitedroid.Hidden;
import org.xmlpull.v1.XmlPullParser;
import org.xmlpull.v1.XmlPullParserException;

/**
 * Broadcasts within the app: to the receivers it has registered and those of its manifest. The only sender
 * besides the app is this side itself, for what the desktop tells ({@link #fromSystem}); what only a
 * phone's system may send is refused to the app.
 *
 * <p>An ordered broadcast goes to one receiver after the other, each when the one before has finished.
 */
public final class Broadcasts {
    private static final String TAG = "kite-droid";
    private static final int STATE = 11;
    /** As long as a phone gives a receiver in the background. */
    private static final long RECEIVER_MILLIS = 60_000;

    private static final Hidden.Method<ActivityThread, Object> THREAD =
            Hidden.method(ActivityThread.class, "getApplicationThread");

    private record Registered(IIntentReceiver receiver, IntentFilter filter) {}

    /** One that is to get it: registered, or else of the manifest. */
    private record Target(Registered registered, ActivityInfo declared, int priority) {}

    private static final class Ordered {
        final Intent intent;
        final Deque<Target> left;
        final IIntentReceiver last;
        int code;
        String data;
        Bundle extras;
        /** The one that is to say that it is done. */
        Target awaited;

        Ordered(Intent intent, Deque<Target> left, IIntentReceiver last) {
            this.intent = intent;
            this.left = left;
            this.last = last;
        }
    }

    private final AppHolder app;
    private final List<Registered> registered = new ArrayList<>();
    private final Map<String, Intent> stickies = new LinkedHashMap<>();
    private final Deque<Ordered> queue = new ArrayDeque<>();
    private Set<String> protectedActions;

    Broadcasts(AppHolder app) {
        this.app = app;
        // Until the desktop says otherwise. Apps read it without asking whether there is anything.
        Intent full = battery(100, true);
        stickies.put(full.getAction() + " " + full.getDataString(), full);
    }

    /** What Android says of a battery; a computer without one is full and on the mains. */
    public static Intent battery(int level, boolean charging) {
        int status = !charging ? BatteryManager.BATTERY_STATUS_DISCHARGING
                : level >= 100 ? BatteryManager.BATTERY_STATUS_FULL : BatteryManager.BATTERY_STATUS_CHARGING;
        return new Intent(Intent.ACTION_BATTERY_CHANGED)
                .putExtra(BatteryManager.EXTRA_PRESENT, true)
                .putExtra(BatteryManager.EXTRA_LEVEL, level)
                .putExtra(BatteryManager.EXTRA_SCALE, 100)
                .putExtra(BatteryManager.EXTRA_HEALTH, BatteryManager.BATTERY_HEALTH_GOOD)
                .putExtra(BatteryManager.EXTRA_PLUGGED, charging ? BatteryManager.BATTERY_PLUGGED_AC : 0)
                .putExtra(BatteryManager.EXTRA_STATUS, status);
    }

    /** Returns what a sticky broadcast that fits the filter said last, as {@code registerReceiver} does. */
    synchronized Intent register(IIntentReceiver receiver, IntentFilter filter) {
        List<Intent> kept = stickies.values().stream().filter(one -> fits(filter, one, null)).toList();
        if (receiver != null) {
            Registered one = new Registered(receiver, filter);
            registered.add(one);
            for (Intent sticky : kept) {
                receive(one, new Intent(sticky), 0, null, null, false, true);
            }
        }
        return kept.isEmpty() ? null : new Intent(kept.get(0));
    }

    synchronized void unregister(IIntentReceiver receiver) {
        // One that an ordered broadcast waits for still says that it is done: the framework sees to it.
        registered.removeIf(one -> one.receiver().asBinder() == receiver.asBinder());
    }

    /** What the app sends. */
    synchronized void send(Intent intent, String type, IIntentReceiver resultTo, int code, String data,
            Bundle extras, boolean ordered, boolean sticky) {
        if (intent.getAction() != null && systemOnly().contains(intent.getAction())) {
            throw new SecurityException(
                    "Permission Denial: not allowed to send broadcast " + intent.getAction());
        }
        spread(new Intent(intent), type, resultTo, code, data, extras, ordered, sticky);
    }

    /** What the desktop tells, as a phone's system would: to registered receivers only, since Android 7. */
    public synchronized void fromSystem(Intent intent, boolean sticky) {
        intent.addFlags(Intent.FLAG_RECEIVER_REGISTERED_ONLY);
        spread(intent, null, null, 0, null, null, false, sticky);
    }

    /**
     * The computer has started and the person let this app run in the background: told to the receivers of
     * its manifest, where it holds the permission for it. The app itself cannot send these.
     */
    public synchronized void bootCompleted() {
        InstalledApp held = app.get();
        if (held == null || !held.holds(Manifest.permission.RECEIVE_BOOT_COMPLETED)) {
            return;
        }
        for (String action : new String[] {
                Intent.ACTION_LOCKED_BOOT_COMPLETED, Intent.ACTION_BOOT_COMPLETED}) {
            // Before the first unlock a phone reaches those alone that say they can run then.
            boolean early = action.equals(Intent.ACTION_LOCKED_BOOT_COMPLETED);
            Intent intent = new Intent(action).setPackage(held.name());
            for (Target target : targets(held, intent, null)) {
                if (target.declared() != null && (!early || target.declared().directBootAware)) {
                    deliver(target, new Intent(intent), 0, null, null, false);
                }
            }
        }
    }

    synchronized void forget(Intent intent) {
        stickies.values().removeIf(one -> one.filterEquals(intent));
    }

    /** A receiver of an ordered broadcast is done with it. Every one of them is named by the app's thread. */
    synchronized void finished(IBinder who, int code, String data, Bundle extras, boolean abort) {
        Ordered now = queue.peek();
        if (now == null || now.awaited == null || who != thread().asBinder()) {
            return;
        }
        now.awaited = null;
        now.code = code;
        now.data = data;
        now.extras = extras;
        if (abort) {
            now.left.clear();
        }
        next();
    }

    private void spread(Intent intent, String type, IIntentReceiver resultTo, int code, String data,
            Bundle extras, boolean ordered, boolean sticky) {
        InstalledApp held = app.get();
        if (held == null || intent.getPackage() != null && !intent.getPackage().equals(held.name())
                || intent.getComponent() != null
                        && !intent.getComponent().getPackageName().equals(held.name())) {
            return;
        }
        if (sticky) {
            stickies.values().removeIf(one -> one.filterEquals(intent));
            stickies.put(intent.getAction() + " " + intent.getDataString(), new Intent(intent));
        }
        List<Target> targets = targets(held, intent, type);
        if (ordered) {
            targets.sort(Comparator.comparingInt(Target::priority).reversed());
            Ordered one = new Ordered(intent, new ArrayDeque<>(targets), resultTo);
            one.code = code;
            one.data = data;
            one.extras = extras;
            queue.add(one);
            if (queue.size() == 1) {
                next();
            }
            return;
        }
        for (Target target : targets) {
            deliver(target, new Intent(intent), code, data, extras, false);
        }
        if (resultTo != null) {
            receive(new Registered(resultTo, null), new Intent(intent), code, data, extras, false, false);
        }
    }

    /** A receiver that never says that it is done must not hold up all that comes after it. */
    private synchronized void overdue(Ordered one, Target target) {
        if (queue.peek() == one && one.awaited == target) {
            Log.w(TAG, "a receiver has not finished " + one.intent.getAction() + " in time");
            one.awaited = null;
            next();
        }
    }

    private void next() {
        while (!queue.isEmpty() && queue.peek().awaited == null) {
            Ordered now = queue.peek();
            Target target = now.left.poll();
            if (target != null) {
                now.awaited = target;
                new android.os.Handler(Looper.getMainLooper())
                        .postDelayed(() -> overdue(now, target), RECEIVER_MILLIS);
                deliver(target, new Intent(now.intent), now.code, now.data, now.extras, true);
                continue;
            }
            queue.poll();
            if (now.last != null) {
                receive(new Registered(now.last, null), now.intent, now.code, now.data, now.extras,
                        false, false);
            }
        }
    }

    private List<Target> targets(InstalledApp held, Intent intent, String type) {
        List<Target> found = new ArrayList<>();
        if (intent.getComponent() == null) {
            for (Registered one : registered) {
                if (fits(one.filter(), intent, type)) {
                    found.add(new Target(one, null, one.filter().getPriority()));
                }
            }
        }
        if ((intent.getFlags() & Intent.FLAG_RECEIVER_REGISTERED_ONLY) != 0) {
            return found;
        }
        ActivityInfo[] receivers = held.info().receivers;
        for (ActivityInfo declared : receivers == null ? new ActivityInfo[0] : receivers) {
            if (!declared.enabled) {
                continue;
            }
            if (intent.getComponent() != null) {
                if (declared.name.equals(intent.getComponent().getClassName())) {
                    found.add(new Target(null, declared, 0));
                }
                continue;
            }
            // Since Android 8 a broadcast that names nobody does not reach a manifest's receiver.
            if (intent.getPackage() == null
                    && held.application().targetSdkVersion >= Build.VERSION_CODES.O
                    && !systemOnly().contains(intent.getAction())) {
                continue;
            }
            held.filters().getOrDefault(declared.name, List.of()).stream()
                    .filter(filter -> fits(filter, intent, type))
                    .findFirst()
                    .ifPresent(filter -> found.add(new Target(null, declared, filter.getPriority())));
        }
        return found;
    }

    private static boolean fits(IntentFilter filter, Intent intent, String type) {
        return filter.match(intent.getAction(), type != null ? type : intent.getType(), intent.getScheme(),
                intent.getData(), intent.getCategories(), TAG) >= 0;
    }

    private static void deliver(Target target, Intent intent, int code, String data, Bundle extras,
            boolean ordered) {
        if (target.registered() != null) {
            receive(target.registered(), intent, code, data, extras, ordered, false);
            return;
        }
        ActivityInfo declared = target.declared();
        intent.setComponent(new ComponentName(declared.packageName, declared.name));
        try {
            thread().scheduleReceiver(intent, declared, CompatibilityInfo.DEFAULT_COMPATIBILITY_INFO, code,
                    data, extras, ordered, !ordered, 0, STATE, InstalledApp.UID, declared.packageName);
        } catch (RemoteException impossible) {
            throw new IllegalStateException("a call within the process failed", impossible);
        }
    }

    private static void receive(Registered to, Intent intent, int code, String data, Bundle extras,
            boolean ordered, boolean sticky) {
        try {
            // Only an ordered one is answered (finishReceiver).
            thread().scheduleRegisteredReceiver(to.receiver(), intent, code, data, extras, ordered, sticky,
                    !ordered, 0, STATE, InstalledApp.UID, null);
        } catch (RemoteException | RuntimeException error) {
            Log.w(TAG, "a receiver failed", error);
        }
    }

    private static IApplicationThread thread() {
        return (IApplicationThread) THREAD.call(ActivityThread.currentActivityThread());
    }

    /** The framework's own list of the actions that no app may send. */
    private Set<String> systemOnly() {
        if (protectedActions == null) {
            Set<String> found = new HashSet<>();
            try (XmlResourceParser manifest =
                    Resources.getSystem().getAssets().openXmlResourceParser("AndroidManifest.xml")) {
                for (int what = manifest.next(); what != XmlPullParser.END_DOCUMENT; what = manifest.next()) {
                    if (what == XmlPullParser.START_TAG && manifest.getName().equals("protected-broadcast")) {
                        found.add(manifest.getAttributeValue(
                                "http://schemas.android.com/apk/res/android", "name"));
                    }
                }
            } catch (IOException | XmlPullParserException error) {
                throw new IllegalStateException("cannot read the system's broadcasts", error);
            }
            if (!found.contains(Intent.ACTION_BOOT_COMPLETED)) {
                throw new IllegalStateException("the system's manifest names no protected broadcasts");
            }
            protectedActions = found;
        }
        return protectedActions;
    }
}
