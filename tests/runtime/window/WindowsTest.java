package org.kitedroid.window;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.view.View;
import android.view.ViewGroup;
import android.widget.PopupWindow;
import android.widget.Spinner;
import android.widget.TextView;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Hidden;
import org.kitedroid.screens.Driven;

/**
 * The windows of the test app's white screen: where Android puts them, which has the focus, and what the
 * picture shows. With KD_TEST_PICTURES set, the pictures are kept in that folder, to be looked at.
 */
public final class WindowsTest extends Driven {
    private static final Hidden.Field<PopupWindow, View> POPUP_ROOT =
            Hidden.field(PopupWindow.class, "mDecorView");

    public static void main(String[] args) throws Exception {
        drive(WindowsTest.class, args[0]);
    }

    public void testADialogInTheMiddleOfADarkenedScreen() {
        Activity screen = white();
        View below = screen.getWindow().getDecorView();
        on(() -> equal(true, below.hasWindowFocus()));
        AlertDialog[] dialog = new AlertDialog[1];
        on(() -> dialog[0] = call(screen, "dialog"));
        View shown = dialog[0].getWindow().getDecorView();
        Rect at = place(shown);
        assert Math.abs(at.centerX() - 300) <= 1 && Math.abs(at.centerY() - 500) <= 1 : at;
        assert at.width() > 200 && at.width() <= 600 && at.height() > 100 && at.height() < 600 : at;
        on(() -> {
            equal(false, below.hasWindowFocus());
            equal(true, shown.hasWindowFocus());
        });
        Bitmap picture = picture(screen, "dialog");
        // White, darkened by what the theme says, beside the dialog; and not on it.
        int dark = Math.round(255 * (1 - dialog[0].getWindow().getAttributes().dimAmount));
        near(Color.rgb(dark, dark, dark), picture.getPixel(300, 900));
        near(Color.rgb(dark, dark, dark), picture.getPixel(300, 250));
        // The card itself is in the middle too, not only the window around it.
        equal(edge(picture, 1), 600 - 1 - edge(picture, -1));
        assert Color.red(picture.getPixel(at.centerX(), at.bottom - 40)) > dark + 40 : "a dark dialog";
        on(dialog[0]::dismiss);
        on(() -> equal(true, below.hasWindowFocus()));
        near(Color.WHITE, picture(screen, "dialog-gone").getPixel(300, 900));
    }

    public void testTheOptionsMenuOpensAtTheTopRight() {
        Activity screen = white();
        on(screen::openOptionsMenu);
        View menu = window("First entry");
        Rect at = place(menu);
        assert at.right > 540 && at.right <= 600 && at.top < 150 && at.left > 150 : at;
        on(() -> equal(true, menu.hasWindowFocus()));
        picture(screen, "menu");
        on(screen::closeOptionsMenu);
        on(() -> equal(true, screen.hasWindowFocus()));
    }

    public void testWithoutAnActionBarTheMenuOpensAtTheBottom() {
        Activity first = opened();
        on(() -> first.startActivity(named("Windows").putExtra("noBar", true)));
        Activity screen = screen("Windows");
        on(screen::openOptionsMenu);
        Rect at = place(window("First entry"));
        assert at.bottom == 1000 && Math.abs(at.centerX() - 300) <= 1 && at.top > 700 : at;
        picture(screen, "menu-bottom");
        on(screen::closeOptionsMenu);
    }

    public void testASpinnersChoicesOpenAtTheSpinner() {
        Activity screen = white();
        Spinner spinner = spinner(screen);
        on(() -> spinner.performClick());
        View choices = window("Third choice");
        Rect at = place(choices);
        Rect from = place(spinner);
        assert Rect.intersects(at, new Rect(from.left, from.top, from.right, from.bottom + 20)) : at;
        assert Math.abs(at.centerX() - from.centerX()) < 40 && at.height() > 100 : at + " at " + from;
        picture(screen, "spinner");
    }

    public void testAPopUpTakesTheFocusOnlyIfItMay() {
        Activity screen = white();
        PopupWindow[] popup = new PopupWindow[1];
        Rect from = place(spinner(screen));
        for (boolean may : new boolean[] {false, true}) {
            on(() -> popup[0] = call(screen, "popup", may));
            View root = POPUP_ROOT.get(popup[0]);
            Rect wanted = new Rect(0, 0, 200, 100);
            wanted.offset(from.left + 10, from.bottom + 20);
            equal(wanted, place(root));
            on(() -> {
                equal(may, root.hasWindowFocus());
                equal(!may, screen.hasWindowFocus());
            });
            near(Color.YELLOW, picture(screen, "popup").getPixel(from.left + 200, from.bottom + 110));
            on(popup[0]::dismiss);
        }
        on(() -> equal(true, screen.hasWindowFocus()));
    }

    public void testANewSizeMovesTheDialogToo() {
        Activity screen = white();
        AlertDialog[] dialog = new AlertDialog[1];
        on(() -> dialog[0] = call(screen, "dialog"));
        try {
            screens.resize(1000, 700, 160);
            on(() -> {});
            equal(new Rect(0, 0, 1000, 700), place(screen.getWindow().getDecorView()));
            Rect at = place(dialog[0].getWindow().getDecorView());
            assert Math.abs(at.centerX() - 500) <= 1 && Math.abs(at.centerY() - 350) <= 1 : at;
            on(() -> {
                equal(160, dialog[0].getContext().getResources().getConfiguration().densityDpi);
                equal(1000, screen.getDisplay().getMode().getPhysicalWidth());
            });
        } finally {
            screens.resize(600, 1000, 200);
            on(() -> {});
        }
        equal(new Rect(0, 0, 600, 1000), place(screen.getWindow().getDecorView()));
        on(dialog[0]::dismiss);
    }

    public void testTheFocusGoesWithTheScreens() {
        Activity screen = white();
        on(() -> screen.startActivity(named("Second")));
        Activity second = screen("Second");
        on(() -> {
            equal(true, second.hasWindowFocus());
            equal(false, screen.hasWindowFocus());
        });
        on(second::finish);
        on(() -> equal(true, screen.hasWindowFocus()));
    }

    private static Activity white() {
        Activity first = opened();
        on(() -> first.startActivity(named("Windows")));
        return screen("Windows");
    }

    private static Spinner spinner(Activity screen) {
        try {
            return (Spinner) screen.getClass().getField("spinner").get(screen);
        } catch (ReflectiveOperationException error) {
            throw new IllegalStateException(error);
        }
    }

    @SuppressWarnings("unchecked")
    private static <T> T call(Activity screen, String name, Object... words) {
        try {
            Class<?>[] types = words.length == 0 ? new Class<?>[0] : new Class<?>[] {boolean.class};
            return (T) screen.getClass().getMethod(name, types).invoke(screen, words);
        } catch (ReflectiveOperationException error) {
            throw new IllegalStateException(error);
        }
    }

    /** The window that has this text in it. */
    private static View window(String text) {
        View[] found = new View[1];
        List<String> seen = new ArrayList<>();
        on(() -> {
            for (View root : android.view.WindowManagerGlobal.getInstance().getWindowViews()) {
                List<String> texts = new ArrayList<>();
                collect(root, texts);
                seen.addAll(texts);
                if (texts.contains(text)) {
                    found[0] = root;
                }
            }
        });
        assert found[0] != null : "no \"" + text + "\" in " + seen;
        return found[0];
    }

    private static void collect(View view, List<String> texts) {
        if (view instanceof TextView words) {
            texts.add(words.getText().toString());
        }
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                collect(group.getChildAt(i), texts);
            }
        }
    }

    private static Rect place(View view) {
        Rect place = new Rect();
        on(() -> {
            int[] at = new int[2];
            view.getLocationOnScreen(at);
            place.set(at[0], at[1], at[0] + view.getWidth(), at[1] + view.getHeight());
        });
        return place;
    }

    private static Bitmap picture(Activity screen, String name) {
        Bitmap[] drawn = new Bitmap[1];
        CountDownLatch done = new CountDownLatch(1);
        on(() -> PictureWindow.take(screen.getResources().getConfiguration(), picture -> {
            drawn[0] = picture;
            done.countDown();
        }));
        try {
            assert done.await(10, TimeUnit.SECONDS) : "no picture";
        } catch (InterruptedException error) {
            throw new IllegalStateException(error);
        }
        String folder = System.getenv("KD_TEST_PICTURES");
        if (folder != null) {
            try (OutputStream out = new FileOutputStream(folder + "/" + name + ".png")) {
                drawn[0].compress(Bitmap.CompressFormat.PNG, 100, out);
            } catch (IOException error) {
                throw new IllegalStateException(error);
            }
        }
        return drawn[0];
    }

    /** Where the white card begins in the middle row, seen from the left (1) or from the right (-1). */
    private static int edge(Bitmap picture, int step) {
        int x = step > 0 ? 0 : picture.getWidth() - 1;
        while (picture.getPixel(x, picture.getHeight() / 2) != Color.WHITE) {
            x += step;
        }
        return x;
    }

    private static void near(int wanted, int seen) {
        int apart = Math.abs(Color.red(wanted) - Color.red(seen))
                + Math.abs(Color.green(wanted) - Color.green(seen))
                + Math.abs(Color.blue(wanted) - Color.blue(seen));
        assert apart <= 6 : "expected " + Integer.toHexString(wanted) + ", got " + Integer.toHexString(seen);
    }
}
