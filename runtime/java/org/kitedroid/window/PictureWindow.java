package org.kitedroid.window;

import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.ViewRootImpl;
import android.view.WindowManager;
import android.view.WindowManagerGlobal;
import java.util.ArrayList;
import java.util.function.Consumer;
import org.kitedroid.Hidden;

/**
 * The app's windows as a picture, for a process that has nowhere to show them. Android's own view roots have
 * drawn each into its layer, with the graphics chip or without; here the last pictures are laid over each
 * other, as the desktop does it.
 */
public final class PictureWindow {
    /** How long the app runs before the picture: for what it loads, and for its fades. */
    private static final long SETTLE_MILLIS = 1000;

    private static final Hidden.Field<WindowManagerGlobal, ArrayList<View>> VIEWS =
            Hidden.field(WindowManagerGlobal.class, "mViews");
    private static final Hidden.Field<WindowManagerGlobal, ArrayList<WindowManager.LayoutParams>> PARAMS =
            Hidden.field(WindowManagerGlobal.class, "mParams");
    private static final Hidden.Field<WindowManagerGlobal, ArrayList<ViewRootImpl>> ROOTS =
            Hidden.field(WindowManagerGlobal.class, "mRoots");
    private static final Hidden.Field<ViewRootImpl, WindowManager.LayoutParams> ATTRIBUTES =
            Hidden.field(ViewRootImpl.class, "mWindowAttributes");

    private final Bitmap picture;
    private final Canvas canvas;
    private final Consumer<Bitmap> done;
    private final Handler main = new Handler(Looper.getMainLooper());

    private PictureWindow(Configuration screen, Consumer<Bitmap> done) {
        Rect size = screen.windowConfiguration.getBounds();
        picture = Bitmap.createBitmap(size.width(), size.height(), Bitmap.Config.ARGB_8888);
        picture.setDensity(screen.densityDpi);
        canvas = new Canvas(picture);
        this.done = done;
    }

    /**
     * On the main thread: lets the app run for a second, and hands on what the screen shows then. Every frame
     * of it is drawn, because a fade begins when it is first drawn and moves on only as it is drawn again
     * (T15).
     */
    public static void take(Configuration screen, Consumer<Bitmap> done) {
        PictureWindow taken = new PictureWindow(screen, done);
        taken.main.postDelayed(taken::finish, SETTLE_MILLIS);
    }

    private void finish() {
        draw();
        done.accept(picture);
    }

    /** Every window that is shown, the lowest first, each where it was placed. */
    private void draw() {
        canvas.drawColor(Color.BLACK);
        WindowManagerGlobal windows = WindowManagerGlobal.getInstance();
        ArrayList<View> views = VIEWS.get(windows);
        ArrayList<WindowManager.LayoutParams> params = PARAMS.get(windows);
        ArrayList<ViewRootImpl> roots = ROOTS.get(windows);
        int[] at = new int[2];
        for (int i = 0; i < views.size(); i++) {
            View view = views.get(i);
            Bitmap drawn = Layers.picture(roots.get(i));
            if (view.getVisibility() != View.VISIBLE || drawn == null) {
                continue;
            }
            WindowManager.LayoutParams window = params.get(i);
            if ((window.flags & WindowManager.LayoutParams.FLAG_DIM_BEHIND) != 0) {
                canvas.drawColor(Color.argb((int) (255 * window.dimAmount), 0, 0, 0));
            }
            view.getLocationOnScreen(at);
            // A window that throws a shadow draws into a larger layer, with room for it all round. Only the
            // view root's own attributes say how much; those the app gave say none.
            Rect room = ATTRIBUTES.get(roots.get(i)).surfaceInsets;
            drawn.setDensity(Bitmap.DENSITY_NONE);
            canvas.drawBitmap(drawn, at[0] - room.left, at[1] - room.top, null);
        }
    }
}
