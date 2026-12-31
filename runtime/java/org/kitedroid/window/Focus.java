package org.kitedroid.window;

import android.os.Handler;
import android.os.Looper;
import android.view.IWindow;
import android.view.ViewRootImpl;
import java.lang.ref.WeakReference;
import java.util.function.Supplier;
import org.kitedroid.Hidden;

/**
 * Which window has the keyboard, and telling the windows so. On a phone the input system tells them, which is
 * not here; the view root's own method, which that ends in, does the same.
 */
final class Focus {
    private static final Hidden.Field<Object, WeakReference<ViewRootImpl>> ROOT =
            Hidden.field(Hidden.type("android.view.ViewRootImpl$W"), "mViewAncestor");

    private final Supplier<IWindow> wanted;
    private boolean due;
    /** Main thread. */
    private IWindow has;

    /** @param wanted the window that should have it now, or null */
    Focus(Supplier<IWindow> wanted) {
        this.wanted = wanted;
    }

    /**
     * Something changed that may move it. It moves once the main thread is through with what it has, so that
     * a dialog that closes for another one gives the focus on and not back in between.
     */
    synchronized void look() {
        if (!due) {
            due = true;
            new Handler(Looper.getMainLooper()).post(this::move);
        }
    }

    private void move() {
        synchronized (this) {
            due = false;
        }
        IWindow next = wanted.get();
        if (next == has) {
            return;
        }
        IWindow last = has;
        has = next;
        tell(last, false);
        tell(next, true);
    }

    /** The view root behind a window of this process, or null once it has gone. */
    static ViewRootImpl root(IWindow window) {
        return ROOT.get(window).get();
    }

    private static void tell(IWindow window, boolean focused) {
        ViewRootImpl root = window == null ? null : root(window);
        if (root != null) {
            root.windowFocusChanged(focused);
        }
    }
}
