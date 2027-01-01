package org.kitedroid.window;

import android.content.res.Configuration;
import android.graphics.Rect;
import android.os.IBinder;
import android.os.RemoteException;
import android.view.Display;
import android.view.IWindow;
import android.view.InputChannel;
import android.view.View;
import android.view.WindowManager;
import android.view.WindowRelayoutResult;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.function.IntConsumer;
import java.util.function.Supplier;
import org.kitedroid.screens.ScreenStack;

/**
 * The window service's side of the process: which windows there are, where each goes, which lies over which
 * and which has the focus. Android's own view roots do the rest. Calls come from any thread.
 */
public final class WindowSession {
    /** Null before the app is bound, and then it has no windows. */
    private final Supplier<ScreenStack> screens;
    /** In the order they came. */
    private final List<AppWindow> windows = new ArrayList<>();
    private final Focus focus = new Focus(this::focused);
    private final Dragging dragging = new Dragging(this);
    /** Whether the desktop's window has the keyboard. */
    private boolean active = true;
    private Runnable changed = () -> {};
    private IntConsumer typing = type -> {};
    private IntConsumer pointing = type -> {};

    /** A window that is to be seen, as the desktop's side needs to know it. */
    record Shown(IWindow window, Rect frame, int flags, float dim) {}

    public WindowSession(Supplier<ScreenStack> screens) {
        this.screens = screens;
    }

    /**
     * A new window. It is not shown before it is laid out.
     *
     * @param result where it goes, filled in
     * @return the app's end of the way that touches and keys take, or null if it wants none
     */
    public synchronized InputChannel add(IWindow window, WindowManager.LayoutParams asked,
            WindowRelayoutResult result) {
        InputChannel[] ends = {null, null};
        if ((asked.inputFeatures & WindowManager.LayoutParams.INPUT_FEATURE_NO_INPUT_CHANNEL) == 0) {
            ends = InputChannel.openInputChannelPair(String.valueOf(asked.getTitle()));
        }
        AppWindow parent = isInsideAnother(asked) ? find(asked.token) : null;
        AppWindow added = new AppWindow(window, parent, asked, ends[0]);
        windows.add(added);
        place(added, result);
        return ends[1];
    }

    /** @param asked null when nothing in the description changed */
    public synchronized void layOut(IWindow window, WindowManager.LayoutParams asked, int width, int height,
            int visibility, WindowRelayoutResult result) {
        AppWindow known = find(window.asBinder());
        if (known == null) {
            return;
        }
        if (asked != null) {
            known.asked.copyFrom(asked);
        }
        known.width = width;
        known.height = height;
        known.shown = visibility == View.VISIBLE;
        place(known, result);
        focus.look();
        changed.run();
    }

    public synchronized void remove(IBinder window) {
        AppWindow gone = find(window);
        if (gone == null) {
            return;
        }
        windows.remove(gone);
        if (gone.input != null) {
            gone.input.dispose();
        }
        focus.look();
        changed.run();
    }

    /** A field of the app's takes text, of this {@code InputType}; 0 when none does. From any thread. */
    public synchronized void typing(int inputType) {
        typing.accept(inputType);
    }

    /** The mouse is to look like this, by {@code PointerIcon}'s number. From any thread. */
    public synchronized void pointing(int type) {
        pointing.accept(type);
    }

    /** Who hears of the two. They must not call back. */
    synchronized void whenTyping(IntConsumer then) {
        typing = then;
    }

    synchronized void whenPointing(IntConsumer then) {
        pointing = then;
    }

    /** The desktop's window is used again after the app had left it. */
    void comeBack() {
        ScreenStack stack = screens.get();
        if (stack != null) {
            stack.comeBack();
        }
    }

    /** The screens changed: another is in front, or they have a new size. On the main thread. */
    public void screensChanged() {
        List<Runnable> resized = new ArrayList<>();
        synchronized (this) {
            for (AppWindow window : windows) {
                // A hidden one asks again before it is shown.
                if (isShown(window) && !configuration(window).equals(window.placedFor)) {
                    WindowRelayoutResult result = new WindowRelayoutResult();
                    place(window, result);
                    resized.add(() -> resize(window.window, result));
                }
            }
        }
        resized.forEach(Runnable::run);
        focus.look();
        changed.run();
    }

    /** The windows that are to be seen, the lowest first. */
    synchronized List<AppWindow> shown() {
        List<AppWindow> roots = new ArrayList<>(windows);
        roots.removeIf(window -> window.parent != null);
        // Sorting leaves those of one screen in the order they came, except that an activity's own window
        // lies under its dialogs, also one that was added before it.
        roots.sort(Comparator.<AppWindow>comparingInt(this::level)
                .thenComparingInt(window ->
                        window.asked.type == WindowManager.LayoutParams.TYPE_BASE_APPLICATION ? 0 : 1));
        List<AppWindow> order = new ArrayList<>();
        roots.forEach(root -> addWithChildren(root, order));
        order.removeIf(window -> !isShown(window));
        return order;
    }

    /** Called on any thread, after windows came, went or moved. It must not call back. */
    synchronized void whenChanged(Runnable then) {
        changed = then;
    }

    synchronized void active(boolean now) {
        active = now;
        focus.look();
    }

    /** The lowest first, with copies of what may change. */
    synchronized List<Shown> placed() {
        return shown().stream()
                .map(window -> new Shown(window.window, new Rect(window.frame), window.asked.flags,
                        window.asked.dimAmount))
                .toList();
    }

    public Dragging dragging() {
        return dragging;
    }

    synchronized IWindow focused() {
        if (!active) {
            return null;
        }
        List<AppWindow> order = shown();
        for (int i = order.size() - 1; i >= 0; i--) {
            AppWindow window = order.get(i);
            if (window.takesKeys()) {
                // What lies under the front screen gets nothing, even while that one has no window yet.
                return level(window) >= screens.get().frontLevel() ? window.window : null;
            }
        }
        return null;
    }

    /** Where the window that has the keyboard lies; empty at the corner if none does. */
    synchronized Rect frameOfFocused() {
        IWindow window = focused();
        AppWindow found = window == null ? null : find(window.asBinder());
        return found == null ? new Rect() : new Rect(found.frame);
    }

    private static void resize(IWindow window, WindowRelayoutResult result) {
        try {
            window.resized(result, false, true, Display.DEFAULT_DISPLAY, false, false);
        } catch (RemoteException error) {
            throw new IllegalStateException("a window of this process did not take its new size", error);
        }
    }

    private void addWithChildren(AppWindow window, List<AppWindow> order) {
        List<AppWindow> children = new ArrayList<>(windows);
        children.removeIf(child -> child.parent != window);
        children.sort(Comparator.comparingInt(AppWindow::layer));
        children.stream().filter(child -> child.layer() < 0).forEach(one -> addWithChildren(one, order));
        order.add(window);
        children.stream().filter(child -> child.layer() >= 0).forEach(one -> addWithChildren(one, order));
    }

    /** By its screen; what belongs to none, such as a toast, lies over them all. */
    private int level(AppWindow window) {
        return screens.get().level(window.token());
    }

    private boolean isShown(AppWindow window) {
        return window.shown && (window.parent == null || isShown(window.parent))
                && level(window) != ScreenStack.HIDDEN;
    }

    private Configuration configuration(AppWindow window) {
        return screens.get().configuration(window.token());
    }

    private void place(AppWindow window, WindowRelayoutResult result) {
        Configuration now = configuration(window);
        Rect screen = now.windowConfiguration.getBounds();
        Rect parent = window.parent == null ? null : window.parent.frame;
        Placement.place(window.asked, screen, parent, window.width, window.height, result.frames);
        result.insetsState.setDisplayFrame(screen);
        result.mergedConfiguration.setConfiguration(now, new Configuration());
        window.frame.set(result.frames.frame);
        window.placedFor = now;
    }

    private AppWindow find(IBinder token) {
        return windows.stream()
                .filter(window -> window.window.asBinder() == token)
                .findFirst()
                .orElse(null);
    }

    private static boolean isInsideAnother(WindowManager.LayoutParams asked) {
        return asked.type >= WindowManager.LayoutParams.FIRST_SUB_WINDOW
                && asked.type <= WindowManager.LayoutParams.LAST_SUB_WINDOW;
    }
}
