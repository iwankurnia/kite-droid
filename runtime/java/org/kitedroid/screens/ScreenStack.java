package org.kitedroid.screens;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.ActivityThread;
import android.app.ResourcesManager;
import android.app.ResultInfo;
import android.app.servertransaction.ActivityConfigurationChangeItem;
import android.app.servertransaction.ActivityRelaunchItem;
import android.app.servertransaction.ActivityResultItem;
import android.app.servertransaction.ClientTransaction;
import android.app.servertransaction.ClientTransactionItem;
import android.app.servertransaction.ConfigurationChangeItem;
import android.app.servertransaction.DestroyActivityItem;
import android.app.servertransaction.LaunchActivityItem;
import android.app.servertransaction.NewIntentItem;
import android.app.servertransaction.PauseActivityItem;
import android.app.servertransaction.ResumeActivityItem;
import android.app.servertransaction.StopActivityItem;
import android.app.servertransaction.TopResumedActivityChangeItem;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.res.Configuration;
import android.content.res.TypedArray;
import android.os.Binder;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.Parcelable;
import android.os.PersistableBundle;
import android.util.Log;
import android.util.MergedConfiguration;
import android.view.Display;
import android.window.ActivityWindowInfo;
import android.window.SizeConfigurationBuckets;
import com.android.internal.content.ReferrerIntent;
import java.util.function.Consumer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.function.BiConsumer;
import org.kitedroid.Parcels;
import org.kitedroid.services.InstalledApp;
import org.kitedroid.window.AppConfiguration;

/**
 * The activities of the app: which there are, in which tasks, and what each is to do next. It takes the part
 * of a phone's system server, and speaks to the app as that does, with {@code ClientTransaction}s that
 * Android's own {@code TransactionExecutor} carries out.
 *
 * <p>Calls change what is wanted, from whichever thread they come. The screens then follow on the main
 * thread, one step at a time, each step after the last one was carried out: the old screen pauses, the new
 * one is made and resumed, then the old one stops and what was closed is destroyed. Nothing is waited for by
 * looking again and again.
 */
public final class ScreenStack {
    private static final String TAG = "kite-droid";
    /** The {@link #level} of a screen that is not to be seen. */
    public static final int HIDDEN = -1;

    private final ActivityThread thread;
    private final InstalledApp app;
    private final Handler main = new Handler(Looper.getMainLooper());
    /** The tasks, the front one last. A screen that is closing is in none of them. */
    private final List<LaunchRules.Task<Screen>> tasks = new ArrayList<>();
    /** Closed, and not yet destroyed. */
    private final List<Screen> closing = new ArrayList<>();
    /** Every screen that is not destroyed, by its token. */
    private final List<Screen> alive = new ArrayList<>();

    /** What the screens are to have, and what was last asked for, which the main thread takes up. */
    private Configuration configuration;
    private Configuration wanted;
    private int lastScreen;
    private int lastTask;
    /** The front task was moved behind everything else: nothing is shown until something is started. */
    private boolean away;
    private boolean leaving;
    private boolean moving;
    private boolean opened;
    private Runnable whenEmpty = () -> {};
    private Runnable whenShown = () -> {};
    private Runnable whenChanged = () -> {};
    private BiConsumer<String, Integer> whenDescribed = (title, colour) -> {};
    private Runnable whenAway = () -> {};
    /** Null until the app is shown: then no intent leaves the app. */
    private Elsewhere elsewhere;
    private Consumer<BiConsumer<Integer, Intent>> share;
    private String toldTitle = "";
    private int toldColour;
    /** Who waits to hear that every screen has stopped and said what it saves; null for nobody. */
    private Runnable whenSaved;
    /** The screens are those of before, and the icon's press that starts the app opens no other. */
    private boolean restored;

    public ScreenStack(ActivityThread thread, InstalledApp app, Configuration configuration) {
        this.thread = thread;
        this.app = app;
        this.configuration = new Configuration(configuration);
        this.wanted = this.configuration;
    }

    /** Who answers what the app cannot. */
    public synchronized void elsewhere(Elsewhere other) {
        elsewhere = other;
    }

    /** Whether the app has no screen at all. */
    public synchronized boolean none() {
        return tasks.isEmpty();
    }

    /** Runs on the main thread when the last screen is destroyed. */
    public synchronized void whenLastClosed(Runnable then) {
        whenEmpty = then;
    }

    /** Runs on the main thread once, when a screen is resumed for the first time. */
    public synchronized void whenFirstShown(Runnable then) {
        whenShown = then;
    }

    /** Runs on the main thread each time the screens have come to rest. */
    public synchronized void whenChanged(Runnable then) {
        whenChanged = then;
    }

    /** Runs when the front screen's name or accent is another; "" and 0 where it has none. */
    public synchronized void whenDescribed(BiConsumer<String, Integer> then) {
        whenDescribed = then;
    }

    /** Runs when the person went back from the first screen. */
    public synchronized void whenAway(Runnable then) {
        whenAway = then;
    }

    /** {@code Activity.setTaskDescription}. */
    public synchronized void describe(IBinder token, CharSequence title, int colour) {
        Screen screen = screen(token);
        if (screen != null) {
            screen.title = title == null ? null : title.toString();
            screen.colour = colour;
            tellDescription();
        }
    }

    /**
     * Back at a screen that nothing took. At the first screen of all it closes nothing: the app goes behind
     * the desktop's other windows, as on Android.
     *
     * @return false if the screen is to close
     */
    public synchronized boolean backAtFirst(IBinder token) {
        Screen screen = screen(token);
        LaunchRules.Task<Screen> task = screen == null ? null : taskOf(screen);
        if (task == null || tasks.size() != 1 || task.root() != screen) {
            return false;
        }
        away = true;
        move();
        whenAway.run();
        return true;
    }

    /** The window is being closed: every screen pauses and stops, so that the app saves what it has. */
    public synchronized void leave() {
        leaving = true;
        move();
    }

    /** Every screen pauses and stops, and {@code then} runs on the main thread once all have saved. */
    public synchronized void save(Runnable then) {
        whenSaved = then;
        leave();
        tellSaved();
    }

    /** The desktop's window is there again: the front screen goes on, and nobody waits for a save. */
    public synchronized void show() {
        whenSaved = null;
        leaving = false;
        away = false;
        // Screens restored for a start without a window are shown now.
        restored = false;
        move();
    }

    /** {@code activityStopped}: what the screen saved. */
    public synchronized void stopped(IBinder token, Bundle state, PersistableBundle persistent) {
        Screen screen = screen(token);
        if (screen != null) {
            screen.saved = state;
            screen.kept = persistent;
            screen.saving = false;
            tellSaved();
        }
    }

    private void tellSaved() {
        if (whenSaved != null && !moving && alive.stream().noneMatch(screen -> screen.saving)) {
            Runnable then = whenSaved;
            whenSaved = null;
            main.post(then);
        }
    }

    /** The desktop's window is used again. */
    public synchronized void comeBack() {
        if (away && !tasks.isEmpty()) {
            away = false;
            move();
        }
    }

    private void tellDescription() {
        Screen front = front();
        if (front == null || front.outside) {
            return;
        }
        String title = front.title == null ? "" : front.title;
        if (!title.equals(toldTitle) || front.colour != toldColour) {
            toldTitle = title;
            toldColour = front.colour;
            whenDescribed.accept(title, front.colour);
        }
    }

    /* What the app and the desktop ask for. */

    /** The activity that the desktop's icon would open, or false when the app has none. */
    public boolean open() {
        synchronized (this) {
            if (restored) {
                restored = false;
                move();
                return true;
            }
        }
        for (String category : new String[] {Intent.CATEGORY_INFO, Intent.CATEGORY_LAUNCHER}) {
            Intent intent = new Intent(Intent.ACTION_MAIN).addCategory(category).setPackage(app.name());
            List<ResolveInfo> found = app.activitiesFor(intent, null, false);
            if (!found.isEmpty()) {
                intent.setClassName(app.name(), found.get(0).activityInfo.name);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                return start(intent, null, null, null, -1) >= 0;
            }
        }
        return false;
    }

    /** What the desktop hands the app: a file or a link it was opened with, or what another app shared. */
    public void received(Intent intent) {
        intent.setPackage(app.name()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        int said = start(intent, intent.getType(), null, null, -1);
        if (said < ActivityManager.START_SUCCESS) {
            Log.w("kite-droid", "the app has no screen for " + intent.getAction() + " " + intent.getType());
        }
    }

    /**
     * {@code startActivity} and {@code startActivityForResult}.
     *
     * @param intent as the call brought it; it is copied
     * @param from the token of the screen that asks, or null
     * @return one of {@code ActivityManager.START_*}
     */
    public synchronized int start(Intent intent, String type, IBinder from, String resultWho,
            int requestCode) {
        Intent copy = Parcels.copy(intent, Intent.CREATOR);
        if (PackageManager.ACTION_REQUEST_PERMISSIONS.equals(copy.getAction())) {
            return answerPermissions(copy, screen(from), resultWho, requestCode);
        }
        if (share != null && asksToShare(copy.getComponent())) {
            return askToShare(copy, screen(from), resultWho, requestCode);
        }
        Intent handedOut = elsewhere == null ? null : elsewhere.handedOut(copy, app.name());
        if (handedOut != null) {
            return ask(handedOut, screen(from), resultWho, requestCode);
        }
        ActivityInfo info;
        ComponentName component = copy.getComponent();
        if (component != null) {
            if (!component.getPackageName().equals(app.name())) {
                return ActivityManager.START_INTENT_NOT_RESOLVED;
            }
            info = app.activity(component.getClassName());
            if (info == null) {
                return ActivityManager.START_CLASS_NOT_FOUND;
            }
        } else {
            // Since Android 14 an intent that names no package reaches exported screens alone.
            boolean anyone = copy.getPackage() == null;
            List<ResolveInfo> found = app.activitiesFor(copy, type, true).stream()
                    .filter(one -> !anyone || one.activityInfo.exported
                            || one.activityInfo.applicationInfo.targetSdkVersion
                                    < Build.VERSION_CODES.UPSIDE_DOWN_CAKE)
                    .toList();
            if (found.isEmpty()) {
                if (elsewhere == null || !elsewhere.takes(copy, app.name())) {
                    return ActivityManager.START_INTENT_NOT_RESOLVED;
                }
                Screen source = screen(from);
                // What is done outside says nothing back.
                if (source != null && !source.closing && requestCode >= 0) {
                    cancel(source, resultWho, requestCode);
                    move();
                }
                return ActivityManager.START_SUCCESS;
            }
            info = found.get(0).activityInfo;
            copy.setComponent(new ComponentName(app.name(), info.name));
        }
        return start(new ActivityInfo(info), copy, screen(from), resultWho, requestCode);
    }

    /**
     * Android's permission dialog is a screen of its own. Here the desktop's side asks the person, in its own
     * window; where there is nothing to ask about, it is answered at once, as Android answers for a
     * permission it may not ask about: what the app holds is granted, and the rest is refused.
     */
    private int answerPermissions(Intent asked, Screen from, String resultWho, int requestCode) {
        String[] names = asked.getStringArrayExtra(PackageManager.EXTRA_REQUEST_PERMISSIONS_NAMES);
        if (from == null || names == null) {
            return ActivityManager.START_INTENT_NOT_RESOLVED;
        }
        List<String> missing = Arrays.stream(names).filter(name -> !app.holds(name)).toList();
        if (app.info().applicationInfo.targetSdkVersion >= Build.VERSION_CODES.TIRAMISU) {
            // As on a phone, the old storage permissions give a newer app nothing.
            missing = missing.stream().filter(name -> !name.endsWith("_EXTERNAL_STORAGE")).toList();
        }
        // Refused at once where there is nothing to ask the person.
        if (elsewhere != null && !from.closing && requestCode >= 0
                && elsewhere.asksFor(missing)) {
            Screen screen = outside(asked, from, resultWho, requestCode);
            List<String> wanted = missing;
            elsewhere.permit(wanted, (allowed, again) -> {
                app.answered(wanted, allowed, again);
                finish(screen.token, Activity.RESULT_OK, answerTo(asked, names), 0);
            });
            return ActivityManager.START_SUCCESS;
        }
        from.results.add(new ResultInfo(resultWho, requestCode, Activity.RESULT_OK, answerTo(asked, names)));
        move();
        return ActivityManager.START_SUCCESS;
    }

    private Intent answerTo(Intent asked, String[] names) {
        int[] results = Arrays.stream(names)
                .mapToInt(name -> app.holds(name)
                        ? PackageManager.PERMISSION_GRANTED
                        : PackageManager.PERMISSION_DENIED)
                .toArray();
        return new Intent(asked.getAction())
                .putExtra(PackageManager.EXTRA_REQUEST_PERMISSIONS_NAMES, names)
                .putExtra(PackageManager.EXTRA_REQUEST_PERMISSIONS_RESULTS, results);
    }

    /**
     * Android's question before the screen is shared is a screen of the system's. Here {@code share} has the
     * person asked, and answers later on the main thread.
     */
    public synchronized void sharing(Consumer<BiConsumer<Integer, Intent>> share) {
        this.share = share;
    }

    private static boolean asksToShare(ComponentName component) {
        return component != null && component.getPackageName().equals("com.android.systemui")
                && component.getClassName().endsWith("MediaProjectionPermissionActivity");
    }

    private int askToShare(Intent intent, Screen source, String resultWho, int requestCode) {
        if (source == null || source.closing || requestCode < 0) {
            return ActivityManager.START_INTENT_NOT_RESOLVED;
        }
        Screen screen = outside(intent, source, resultWho, requestCode);
        share.accept((code, data) -> finish(screen.token, code, data, 0));
        return ActivityManager.START_SUCCESS;
    }

    /** A screen that only waits for what the desktop's side says, on top of who asked. */
    private int ask(Intent intent, Screen source, String resultWho, int requestCode) {
        // Without anybody to take the answer there is nothing to ask for.
        if (source == null || source.closing || requestCode < 0) {
            return ActivityManager.START_INTENT_NOT_RESOLVED;
        }
        Screen screen = outside(intent, source, resultWho, requestCode);
        elsewhere.ask(intent, (code, data) -> finish(screen.token, code, data, 0));
        return ActivityManager.START_SUCCESS;
    }

    private Screen outside(Intent intent, Screen source, String resultWho, int requestCode) {
        ActivityInfo info = new ActivityInfo();
        info.name = "org.kitedroid.files.Question";
        info.packageName = app.name();
        info.taskAffinity = source.info.taskAffinity;
        Screen screen = new Screen(++lastScreen, info, intent);
        screen.outside = true;
        screen.resultTo = source;
        screen.resultWho = resultWho;
        screen.requestCode = requestCode;
        LaunchRules.Task<Screen> task = taskOf(source);
        tasks.remove(task);
        tasks.add(task);
        task.screens().add(screen);
        alive.add(screen);
        away = false;
        move();
        return screen;
    }

    private int start(ActivityInfo info, Intent intent, Screen source, String resultWho, int requestCode) {
        Screen resultTo = requestCode >= 0 ? source : null;
        if (source != null && (intent.getFlags() & Intent.FLAG_ACTIVITY_FORWARD_RESULT) != 0) {
            resultTo = source.resultTo;
            resultWho = source.resultWho;
            requestCode = source.requestCode;
            source.resultTo = null;
        }
        // Asked for in so many words, a new task takes no result back.
        if (resultTo != null && (intent.getFlags() & Intent.FLAG_ACTIVITY_NEW_TASK) != 0) {
            cancel(resultTo, resultWho, requestCode);
            resultTo = null;
        }
        LaunchRules.Request request = new LaunchRules.Request(Screen.className(info),
                LaunchRules.Mode.values()[info.launchMode], info.taskAffinity, intent.getFlags(),
                new Intent.FilterComparison(intent));
        LaunchRules.Decision<Screen> decision =
                LaunchRules.decide(tasks, source == null || source.closing ? null : source, request);

        LaunchRules.Task<Screen> task = decision.task() != null
                ? decision.task()
                : new LaunchRules.Task<>(++lastTask, info.taskAffinity, new ArrayList<>());
        tasks.remove(task);
        for (Screen screen : decision.finish()) {
            close(screen, task);
        }
        tasks.add(task);
        away = false;
        int said = ActivityManager.START_SUCCESS;
        switch (decision.kind()) {
            case NEW -> {
                Screen screen = new Screen(++lastScreen, info, intent);
                screen.resultTo = resultTo;
                screen.resultWho = resultWho;
                screen.requestCode = resultTo == null ? -1 : requestCode;
                task.screens().add(screen);
                alive.add(screen);
            }
            case AGAIN -> {
                Screen screen = decision.screen();
                task.screens().remove(screen);
                task.screens().add(screen);
                screen.intents.add(new ReferrerIntent(intent, app.name()));
                said = ActivityManager.START_DELIVERED_TO_TOP;
            }
            case AS_IT_IS -> said = ActivityManager.START_TASK_TO_FRONT;
        }
        // No screen was made that could answer.
        if (resultTo != null && decision.kind() != LaunchRules.Kind.NEW) {
            cancel(resultTo, resultWho, requestCode);
        }
        move();
        return said;
    }

    /** {@code finish}, and {@code finishAndRemoveTask}. */
    public synchronized boolean finish(IBinder token, int resultCode, Intent data, int finishTask) {
        Screen screen = screen(token);
        if (screen == null || screen.closing) {
            return screen != null;
        }
        screen.resultCode = resultCode;
        screen.resultData = data == null ? null : Parcels.copy(data, Intent.CREATOR);
        LaunchRules.Task<Screen> task = taskOf(screen);
        boolean whole = finishTask == Activity.FINISH_TASK_WITH_ACTIVITY
                || finishTask == Activity.FINISH_TASK_WITH_ROOT_ACTIVITY && screen == task.root();
        List<Screen> gone = whole ? topFirst(task.screens()) : List.of(screen);
        gone.forEach(this::close);
        move();
        return true;
    }

    /**
     * The screen and those right under it that share its affinity: as they are now, and none that is opened
     * after (T13).
     */
    public synchronized boolean finishAffinity(IBinder token) {
        Screen screen = screen(token);
        if (screen == null || screen.closing) {
            return false;
        }
        List<Screen> screens = taskOf(screen).screens();
        List<Screen> gone = new ArrayList<>();
        for (int i = screens.indexOf(screen); i >= 0; i--) {
            String affinity = screens.get(i).info.taskAffinity;
            if (affinity == null || !affinity.equals(screen.info.taskAffinity)) {
                break;
            }
            gone.add(screens.get(i));
        }
        if (gone.isEmpty()) {
            gone.add(screen);
        }
        gone.forEach(this::close);
        move();
        return true;
    }

    /** {@code finishActivity(requestCode)}: what this screen started for that number. */
    public synchronized void finishChild(IBinder token, int requestCode) {
        Screen parent = screen(token);
        List<Screen> gone = alive.stream()
                .filter(screen -> parent != null && screen.resultTo == parent && !screen.closing
                        && screen.requestCode == requestCode)
                .toList();
        gone.forEach(this::close);
        move();
    }

    /** The Up button: back to that screen if it is under this one. */
    public synchronized boolean navigateUp(IBinder token, Intent up, int resultCode, Intent data) {
        Screen screen = screen(token);
        if (screen == null || screen.closing || up.getComponent() == null) {
            return false;
        }
        List<Screen> screens = taskOf(screen).screens();
        int at = screens.indexOf(screen) - 1;
        while (at >= 0 && !screens.get(at).info.name.equals(up.getComponent().getClassName())) {
            at--;
        }
        if (at < 0) {
            return false;
        }
        Screen parent = screens.get(at);
        screen.resultCode = resultCode;
        screen.resultData = data == null ? null : Parcels.copy(data, Intent.CREATOR);
        List<Screen> gone = topFirst(screens.subList(at + 1, screens.size()));
        gone.forEach(this::close);
        if (parent.mode() == LaunchRules.Mode.STANDARD
                && (up.getFlags() & Intent.FLAG_ACTIVITY_CLEAR_TOP) == 0) {
            close(parent);
            start(new ActivityInfo(parent.info), Parcels.copy(up, Intent.CREATOR), null, null, -1);
        } else {
            parent.intents.add(new ReferrerIntent(Parcels.copy(up, Intent.CREATOR), app.name()));
            move();
        }
        return true;
    }

    public synchronized boolean moveToBack(IBinder token, boolean nonRoot) {
        Screen screen = screen(token);
        LaunchRules.Task<Screen> task = screen == null ? null : taskOf(screen);
        if (task == null || !nonRoot && task.root() != screen) {
            return false;
        }
        tasks.remove(task);
        tasks.add(0, task);
        away = tasks.size() == 1;
        move();
        return true;
    }

    /** The screen as the app's screens have it now: its size, its density and the rest. */
    public synchronized Configuration configuration() {
        return new Configuration(configuration);
    }

    /** As that screen has it, which may be behind; for anything else, as it is now. Not to be changed. */
    public synchronized Configuration configuration(IBinder token) {
        Screen screen = screen(token);
        return screen == null || screen.given == null ? configuration : screen.given;
    }

    /**
     * How far up a screen lies: a greater number is nearer to the front. {@link #HIDDEN} for one that is not
     * to be seen, and more than any screen's for a token that is no screen's.
     */
    public synchronized int level(IBinder token) {
        Screen screen = screen(token);
        if (screen == null) {
            return Integer.MAX_VALUE;
        }
        if (screen.state != Screen.State.RESUMED && screen.state != Screen.State.PAUSED) {
            return HIDDEN;
        }
        int level = 0;
        for (LaunchRules.Task<Screen> task : tasks) {
            int at = task.screens().indexOf(screen);
            if (at >= 0) {
                return level + at;
            }
            level += task.screens().size();
        }
        // On its way out: over the others until it is gone.
        return level;
    }

    /** The level of the screen in front; when there is none, more than any has. */
    public synchronized int frontLevel() {
        Screen front = front();
        return front == null || front.state == Screen.State.NOT_LAUNCHED
                ? Integer.MAX_VALUE
                : level(front.token);
    }

    /** The window has another size, in pixels, or another number of them to the inch. */
    public synchronized void resize(int width, int height, int density) {
        take(AppConfiguration.sized(wanted, width, height, density));
    }

    /** And dark or light, with text this much larger than usual. */
    public synchronized void resize(int width, int height, int density, boolean dark, float font) {
        take(AppConfiguration.looking(
                AppConfiguration.sized(wanted, width, height, density), dark, font));
    }

    private void take(Configuration next) {
        if (wanted.diff(next) == 0) {
            return;
        }
        next.seq = Math.max(1, wanted.seq + 1);
        wanted = next;
        main.post(() -> reconfigured(next));
    }

    /** On the main thread, so that no screen follows before the process has the new configuration. */
    private synchronized void reconfigured(Configuration next) {
        ResourcesManager.getInstance().applyConfigurationToResources(next, null);
        configuration = next;
        send(new ConfigurationChangeItem(next, Display.DEFAULT_DISPLAY));
        move();
    }

    /* What the app asks about a screen. */

    /** Whether it is the screen in front of everything. */
    public synchronized boolean isOnTop(IBinder token) {
        Screen front = front();
        return front != null && front.token == token;
    }

    public synchronized boolean isTopOfTask(IBinder token) {
        Screen screen = screen(token);
        LaunchRules.Task<Screen> task = screen == null ? null : taskOf(screen);
        return task != null && task.top() == screen;
    }

    /** The number of the screen's task; -1 when it is not there, or not the first and only that counts. */
    public synchronized int taskNumber(IBinder token, boolean onlyRoot) {
        Screen screen = screen(token);
        LaunchRules.Task<Screen> task = screen == null ? null : taskOf(screen);
        return task == null || onlyRoot && task.root() != screen ? -1 : task.id();
    }

    /** Who asked for a result of this screen, or null. */
    public synchronized ComponentName caller(IBinder token) {
        Screen screen = screen(token);
        return screen == null || screen.resultTo == null
                ? null
                : new ComponentName(app.name(), screen.resultTo.info.name);
    }

    /** What the app last said it wants; nothing turns the screen for it yet (M2). */
    public synchronized void orientation(IBinder token, int wanted) {
        Screen screen = screen(token);
        if (screen != null) {
            screen.orientation = wanted;
        }
    }

    public synchronized int orientation(IBinder token) {
        Screen screen = screen(token);
        return screen == null ? ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED : screen.orientation;
    }

    public synchronized void sizes(IBinder token, SizeConfigurationBuckets sizes) {
        Screen screen = screen(token);
        if (screen != null) {
            screen.sizes = sizes;
        }
    }

    /* Kept over the app's end. */

    /**
     * The tasks and their screens, with what each saved, in the form {@link #restore} reads. A part that no
     * parcel can be stored with (an open file, a call back) is left out.
     */
    public synchronized byte[] state() {
        Parcel all = Parcel.obtain();
        try {
            List<Screen> order = new ArrayList<>();
            tasks.forEach(task -> order.addAll(task.screens()));
            order.removeIf(screen -> screen.outside);
            all.writeInt(tasks.size());
            for (LaunchRules.Task<Screen> task : tasks) {
                List<Screen> screens = task.screens().stream().filter(screen -> !screen.outside).toList();
                all.writeString(task.affinity());
                all.writeInt(screens.size());
                for (Screen screen : screens) {
                    all.writeString(screen.info.name);
                    Intent bare = new Intent(screen.intent).replaceExtras((Bundle) null);
                    all.writeByteArray(packed(screen.intent, bare));
                    all.writeByteArray(packed(screen.saved, null));
                    all.writeByteArray(packed(screen.kept, null));
                    all.writeInt(order.indexOf(screen.resultTo));
                    all.writeString(screen.resultWho);
                    all.writeInt(screen.requestCode);
                    // What it waits for from the desktop: nothing will come, and it must be told so.
                    List<Screen> asked = alive.stream()
                            .filter(other -> other.outside && other.resultTo == screen && !other.closing)
                            .toList();
                    all.writeInt(asked.size());
                    for (Screen question : asked) {
                        all.writeString(question.resultWho);
                        all.writeInt(question.requestCode);
                    }
                }
            }
            return all.marshall();
        } finally {
            all.recycle();
        }
    }

    private static byte[] packed(Parcelable what, Parcelable otherwise) {
        Parcel parcel = Parcel.obtain();
        try {
            parcel.writeParcelable(what, 0);
            return parcel.marshall();
        } catch (RuntimeException error) {
            Log.w(TAG, "part of a screen's state cannot be kept", error);
            return otherwise == null ? null : packed(otherwise, null);
        } finally {
            parcel.recycle();
        }
    }

    private static <T extends Parcelable> T unpacked(byte[] packed, Class<T> kind) {
        if (packed == null) {
            return null;
        }
        Parcel parcel = Parcel.obtain();
        try {
            parcel.unmarshall(packed, 0, packed.length);
            parcel.setDataPosition(0);
            // The app's own classes in it are read when the app first looks, with its own loader.
            return parcel.readParcelable(ScreenStack.class.getClassLoader(), kind);
        } finally {
            parcel.recycle();
        }
    }

    /** Before {@link #open}. A screen is made when it first comes to the front, as after a restart. */
    public synchronized void restore(byte[] state) {
        Parcel all = Parcel.obtain();
        try {
            all.unmarshall(state, 0, state.length);
            all.setDataPosition(0);
            List<Screen> order = new ArrayList<>();
            List<Integer> askers = new ArrayList<>();
            // Taken over only when all of it could be read.
            List<LaunchRules.Task<Screen>> found = new ArrayList<>();
            for (int tasksLeft = all.readInt(); tasksLeft > 0; tasksLeft--) {
                String affinity = all.readString();
                LaunchRules.Task<Screen> task =
                        new LaunchRules.Task<>(++lastTask, affinity, new ArrayList<>());
                for (int left = all.readInt(); left > 0; left--) {
                    ActivityInfo info = app.activity(all.readString());
                    Intent intent = unpacked(all.createByteArray(), Intent.class);
                    Bundle saved = unpacked(all.createByteArray(), Bundle.class);
                    PersistableBundle kept = unpacked(all.createByteArray(), PersistableBundle.class);
                    int asker = all.readInt();
                    String resultWho = all.readString();
                    int requestCode = all.readInt();
                    List<ResultInfo> unanswered = new ArrayList<>();
                    for (int asked = all.readInt(); asked > 0; asked--) {
                        String who = all.readString();
                        unanswered.add(new ResultInfo(who, all.readInt(), Activity.RESULT_CANCELED, null));
                    }
                    if (info == null || intent == null) {
                        // Switched off since; what lay under it stays.
                        order.add(null);
                        askers.add(-1);
                        continue;
                    }
                    Screen screen = new Screen(++lastScreen, new ActivityInfo(info), intent);
                    screen.saved = saved;
                    screen.kept = kept;
                    screen.resultWho = resultWho;
                    screen.requestCode = requestCode;
                    screen.results.addAll(unanswered);
                    task.screens().add(screen);
                    order.add(screen);
                    askers.add(asker);
                }
                if (!task.screens().isEmpty()) {
                    found.add(task);
                }
            }
            for (int i = 0; i < order.size(); i++) {
                if (order.get(i) != null) {
                    int asker = askers.get(i);
                    order.get(i).resultTo = asker >= 0 && asker < order.size() ? order.get(asker) : null;
                    alive.add(order.get(i));
                }
            }
            tasks.addAll(found);
            restored = !tasks.isEmpty();
        } finally {
            all.recycle();
        }
    }

    /* The bookkeeping. */

    private void close(Screen screen) {
        close(screen, null);
    }

    /** @param keep a task that stays even when this was its last screen, as another is about to go in */
    private void close(Screen screen, LaunchRules.Task<Screen> keep) {
        LaunchRules.Task<Screen> task = keep != null && keep.screens().contains(screen)
                ? keep
                : taskOf(screen);
        if (screen.closing || task == null) {
            return;
        }
        screen.closing = true;
        task.screens().remove(screen);
        if (task.screens().isEmpty() && task != keep) {
            tasks.remove(task);
        }
        closing.add(screen);
        if (screen.resultTo != null && !screen.resultTo.closing) {
            screen.resultTo.results.add(new ResultInfo(
                    screen.resultWho, screen.requestCode, screen.resultCode, screen.resultData));
        }
        // A question whose asker is gone has nobody to answer to.
        alive.stream()
                .filter(other -> other.outside && other.resultTo == screen)
                .toList()
                .forEach(this::close);
    }

    private static void cancel(Screen to, String resultWho, int requestCode) {
        to.results.add(new ResultInfo(resultWho, requestCode, Activity.RESULT_CANCELED, null));
    }

    /** A copy with the top one first. */
    private static List<Screen> topFirst(List<Screen> screens) {
        List<Screen> turned = new ArrayList<>(screens);
        Collections.reverse(turned);
        return turned;
    }

    private Screen screen(IBinder token) {
        return alive.stream().filter(screen -> screen.token == token).findFirst().orElse(null);
    }

    private LaunchRules.Task<Screen> taskOf(Screen screen) {
        return tasks.stream().filter(task -> task.screens().contains(screen)).findFirst().orElse(null);
    }

    private Screen front() {
        return away || leaving || tasks.isEmpty() ? null : tasks.get(tasks.size() - 1).top();
    }

    /* The moves. */

    /** Has the screens follow what is wanted, once the main thread is through with what it has. */
    private synchronized void move() {
        if (!moving) {
            moving = true;
            main.post(this::step);
        }
    }

    /** One transaction towards what is wanted, and another step after it; on the main thread. */
    private void step() {
        Runnable then = null;
        Runnable changed;
        synchronized (this) {
            if (pauseOne() || showFront() || stopOne() || destroyOne()) {
                main.post(this::step);
                return;
            }
            moving = false;
            changed = whenChanged;
            tellSaved();
            tellDescription();
            Screen front = front();
            if (front != null && front.state == Screen.State.RESUMED && !opened) {
                opened = true;
                then = whenShown;
            } else if (alive.isEmpty() && tasks.isEmpty() && lastScreen > 0) {
                then = whenEmpty;
            }
        }
        changed.run();
        if (then != null) {
            then.run();
        }
    }

    private boolean pauseOne() {
        Screen front = front();
        for (Screen screen : alive) {
            if (screen != front && screen.state == Screen.State.RESUMED) {
                screen.state = Screen.State.PAUSED;
                if (screen.outside) {
                    return true;
                }
                // Either on its way out, or left behind because the user went to another one.
                send(new PauseActivityItem(screen.token, screen.closing, !screen.closing, true, false));
                return true;
            }
        }
        return false;
    }

    private boolean showFront() {
        Screen front = front();
        if (front == null) {
            return false;
        }
        if (front.outside) {
            front.state = Screen.State.RESUMED;
            return false;
        }
        List<ClientTransactionItem> items = new ArrayList<>();
        if (front.state == Screen.State.NOT_LAUNCHED) {
            items.add(launch(front));
        } else {
            ClientTransactionItem changed = reconfigure(front);
            if (changed != null) {
                items.add(changed);
            }
            if (changed == null && front.state == Screen.State.RESUMED && front.results.isEmpty()
                    && front.intents.isEmpty()) {
                return false;
            }
            if (!front.results.isEmpty()) {
                items.add(new ActivityResultItem(front.token, new ArrayList<>(front.results)));
            }
            if (!front.intents.isEmpty()) {
                items.add(new NewIntentItem(front.token, new ArrayList<>(front.intents), true));
            }
        }
        front.results.clear();
        front.intents.clear();
        front.state = Screen.State.RESUMED;
        items.add(new ResumeActivityItem(front.token, true, false));
        items.add(new TopResumedActivityChangeItem(front.token, true));
        send(items.toArray(new ClientTransactionItem[0]));
        return true;
    }

    private ClientTransactionItem launch(Screen screen) {
        screen.given = configuration;
        return new LaunchActivityItem(screen.token, screen.intent, screen.ident, screen.info,
                configuration, new Configuration(), 0, app.name(), null,
                ActivityManager.PROCESS_STATE_TOP, screen.saved, screen.kept, new ArrayList<>(screen.results),
                new ArrayList<>(screen.intents), null, true, null, new Binder(), null, new Binder(),
                false, null, new Binder(), new ActivityWindowInfo(), Display.DEFAULT_DISPLAY);
    }

    /** What brings a screen to the current configuration, or null when it has it. */
    private ClientTransactionItem reconfigure(Screen screen) {
        Configuration had = screen.given;
        if (had == configuration) {
            return null;
        }
        screen.given = configuration;
        // As a phone counts it: where the window is does not show in what an activity may ask about.
        int changed = had.diffPublicOnly(configuration);
        if (screen.sizes != null) {
            changed = SizeConfigurationBuckets.filterDiff(changed, had, configuration, screen.sizes);
        }
        if ((changed & ~screen.info.getRealConfigChanged()) != 0) {
            return new ActivityRelaunchItem(screen.token, null, null, changed,
                    new MergedConfiguration(configuration, new Configuration()), false,
                    new ActivityWindowInfo(), Display.DEFAULT_DISPLAY);
        }
        return new ActivityConfigurationChangeItem(screen.token, new Configuration(),
                new ActivityWindowInfo(), Display.DEFAULT_DISPLAY);
    }

    /** A screen stops when those over it hide it; one that is see-through leaves it paused. */
    private boolean stopOne() {
        Screen front = front();
        boolean hidden = front == null;
        List<Screen> order = new ArrayList<>();
        tasks.forEach(task -> order.addAll(task.screens()));
        for (Screen screen : topFirst(order)) {
            if (screen != front && hidden && !screen.outside && screen.state == Screen.State.PAUSED) {
                screen.state = Screen.State.STOPPED;
                screen.saving = true;
                send(new StopActivityItem(screen.token));
                return true;
            }
            hidden = hidden || !seeThrough(screen);
        }
        return false;
    }

    private boolean seeThrough(Screen screen) {
        if (screen.outside) {
            return true;
        }
        boolean made = screen.state != Screen.State.NOT_LAUNCHED;
        Activity activity = made ? thread.getActivity(screen.token) : null;
        if (activity == null) {
            return false;
        }
        TypedArray style = activity.getWindow().getWindowStyle();
        return ActivityInfo.isTranslucentOrFloating(style);
    }

    private boolean destroyOne() {
        if (closing.isEmpty()) {
            return false;
        }
        Screen screen = closing.remove(0);
        alive.remove(screen);
        if (screen.outside || screen.state == Screen.State.NOT_LAUNCHED) {
            return true;
        }
        send(new DestroyActivityItem(screen.token, true));
        return true;
    }

    private void send(ClientTransactionItem... items) {
        ClientTransaction transaction = new ClientTransaction(thread.getApplicationThread());
        for (ClientTransactionItem item : items) {
            transaction.addTransactionItem(item);
        }
        Log.d(TAG, "screens: " + transaction.getTransactionItems().stream()
                .map(item -> item.getClass().getSimpleName())
                .toList());
        // The app's own end of the call: it cannot be lost on the way.
        if (transaction.schedule() != null) {
            throw new IllegalStateException("the app took no transaction");
        }
    }
}
