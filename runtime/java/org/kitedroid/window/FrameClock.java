package org.kitedroid.window;

import android.os.Handler;
import android.os.Looper;
import android.os.MessageQueue;
import android.os.SystemClock;
import android.system.ErrnoException;
import android.system.Os;
import android.view.Choreographer;
import android.view.DisplayEventReceiver;
import java.io.FileDescriptor;
import java.io.InterruptedIOException;
import org.kitedroid.Hidden;

/**
 * Choreographer's frames. On a phone SurfaceFlinger gives them; here the desktop's side does, with a
 * {@code frame} event after each picture it has painted, so that a window nobody sees gets none and nothing
 * runs while nothing changes. With no desktop to ask, a timer gives them. All on the main thread.
 */
public final class FrameClock {
    private static final long TIMER_MILLIS = 10;
    /** For a window nobody sees: nothing is drawn, so this only lets the main thread's messages through. */
    private static final long UNSEEN_MILLIS = 100;
    /** One that goes on animating out of sight for this long is woken once a second only: the battery. */
    private static final long LONG_UNSEEN_AFTER_MILLIS = 60_000;
    private static final long LONG_UNSEEN_MILLIS = 1000;

    private static final Hidden.Field<Choreographer, DisplayEventReceiver> RECEIVER =
            Hidden.field(Choreographer.class, "mDisplayEventReceiver");
    private static final Hidden.Method<DisplayEventReceiver, Void> DISPATCH = Hidden.method(
            DisplayEventReceiver.class, "dispatchVsync", long.class, long.class, int.class);

    // Asynchronous, like a real frame: it must pass the barrier behind which a view root waits for it.
    private static Handler timer;
    private static final byte[] NEWS = new byte[64];

    /** Null without a desktop. */
    private static Presenter presenter;
    private static boolean wanted;
    private static boolean unseen;
    private static long unseenSince;
    private static final Runnable TIMED = FrameClock::dispatch;
    private static int frames;

    private FrameClock() {}

    /** After Layers.install, once there is a main looper. */
    public static void start() {
        timer = Handler.createAsync(Looper.getMainLooper());
        Looper.getMainLooper().getQueue().addOnFileDescriptorEventListener(Layers.news(),
                MessageQueue.OnFileDescriptorEventListener.EVENT_INPUT, (file, events) -> {
                    hear(file);
                    return MessageQueue.OnFileDescriptorEventListener.EVENT_INPUT;
                });
    }

    static void presentWith(Presenter desktop) {
        presenter = desktop;
    }

    /** While nobody sees the windows, a wanted frame comes from the timer. */
    static void unseen(boolean now) {
        if (now && !unseen) {
            unseenSince = SystemClock.uptimeMillis();
        }
        unseen = now;
        timer.removeCallbacks(TIMED);
        if (now && wanted) {
            timer.postDelayed(TIMED, unseenMillis());
        }
    }

    private static long unseenMillis() {
        return SystemClock.uptimeMillis() - unseenSince < LONG_UNSEEN_AFTER_MILLIS
                ? UNSEEN_MILLIS
                : LONG_UNSEEN_MILLIS;
    }

    /** The desktop has painted: the next picture may be drawn. */
    static void frame() {
        if (wanted) {
            dispatch();
        }
    }

    private static void hear(FileDescriptor news) {
        boolean picture = false;
        boolean inner = false;
        boolean vsync = false;
        try {
            int count = Os.read(news, NEWS, 0, NEWS.length);
            for (int i = 0; i < count; i++) {
                picture |= NEWS[i] == 'p';
                inner |= NEWS[i] == 'i';
                vsync |= NEWS[i] == 'v';
            }
        } catch (ErrnoException | InterruptedIOException error) {
            throw new IllegalStateException("cannot read the windows' news", error);
        }
        if (vsync && !wanted) {
            wanted = true;
            if (presenter == null || unseen) {
                timer.postDelayed(TIMED, unseen ? unseenMillis() : TIMER_MILLIS);
            }
        }
        if (presenter != null && picture) {
            presenter.present();
            return;
        }
        if (presenter != null && inner) {
            presenter.presentInTurn();
        }
        if (presenter != null && vsync) {
            presenter.askForFrame();
        }
    }

    private static void dispatch() {
        wanted = false;
        DISPATCH.call(RECEIVER.get(Choreographer.getInstance()), System.nanoTime(), 0L, ++frames);
    }
}
