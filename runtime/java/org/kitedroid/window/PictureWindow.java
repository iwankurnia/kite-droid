package org.kitedroid.window;

import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Choreographer;
import android.view.View;
import android.view.WindowManager;
import android.view.WindowManagerGlobal;
import java.util.ArrayList;
import java.util.function.Consumer;
import org.kitedroid.Hidden;

/**
 * The app's windows as a picture, for a process that has nowhere to show them (M2 shows them). Android's own
 * view roots have attached, measured and laid them out; here they are drawn into a bitmap, in software, so
 * no graphics chip is needed. What the chip alone can draw, such as the shadows under things, is left out.
 */
public final class PictureWindow {
    /** How long the frame clock runs before the picture: for what the app loads, and for its fades. */
    private static final long SETTLE_MILLIS = 1000;

    private static final Hidden.Field<WindowManagerGlobal, ArrayList<View>> VIEWS =
            Hidden.field(WindowManagerGlobal.class, "mViews");
    private static final Hidden.Field<WindowManagerGlobal, ArrayList<WindowManager.LayoutParams>> PARAMS =
            Hidden.field(WindowManagerGlobal.class, "mParams");
    private static final Hidden.Field<View, Object> ATTACHED = Hidden.field(View.class, "mAttachInfo");
    private static final Hidden.Field<Object, Long> DRAWING_TIME =
            Hidden.field(Hidden.type("android.view.View$AttachInfo"), "mDrawingTime");

    private final Bitmap picture;
    private final Canvas canvas;
    private final Consumer<Bitmap> done;
    private final long end = SystemClock.uptimeMillis() + SETTLE_MILLIS;
    private final Handler main = new Handler(Looper.getMainLooper());

    private PictureWindow(Configuration screen, Consumer<Bitmap> done) {
        Rect size = screen.windowConfiguration.getBounds();
        picture = Bitmap.createBitmap(size.width(), size.height(), Bitmap.Config.ARGB_8888);
        picture.setDensity(screen.densityDpi);
        canvas = new Canvas(picture);
        this.done = done;
    }

    /**
     * On the main thread: runs the frame clock for a second, draws the windows at every frame, and hands on
     * what the screen shows at the end. Every frame, because a fade begins when it is first drawn and moves
     * on only as it is drawn again (T15).
     */
    public static void take(Configuration screen, Consumer<Bitmap> done) {
        new PictureWindow(screen, done).nextFrame();
    }

    private void nextFrame() {
        // Drawn after the frame's own work, so that what it asked to be laid out again has been.
        Choreographer.getInstance().postFrameCallback(time -> main.post(this::frame));
    }

    private void frame() {
        draw();
        if (SystemClock.uptimeMillis() < end) {
            nextFrame();
        } else {
            done.accept(picture);
        }
    }

    /** Every window that is shown, the lowest first, each where it was placed. */
    private void draw() {
        canvas.drawColor(Color.BLACK);
        WindowManagerGlobal windows = WindowManagerGlobal.getInstance();
        ArrayList<View> views = VIEWS.get(windows);
        ArrayList<WindowManager.LayoutParams> params = PARAMS.get(windows);
        int[] at = new int[2];
        for (int i = 0; i < views.size(); i++) {
            View view = views.get(i);
            Object attached = ATTACHED.get(view);
            if (view.getVisibility() != View.VISIBLE || attached == null) {
                continue;
            }
            WindowManager.LayoutParams window = params.get(i);
            if ((window.flags & WindowManager.LayoutParams.FLAG_DIM_BEHIND) != 0) {
                canvas.drawColor(Color.argb((int) (255 * window.dimAmount), 0, 0, 0));
            }
            DRAWING_TIME.set(attached, SystemClock.uptimeMillis());
            view.getLocationOnScreen(at);
            int before = canvas.save();
            canvas.translate(at[0], at[1]);
            view.draw(canvas);
            canvas.restoreToCount(before);
        }
    }
}
