package org.kitedroid.window;

import android.graphics.Rect;
import android.view.Gravity;
import android.view.WindowManager.LayoutParams;
import android.window.ClientWindowFrames;

/** Where windows go on a screen of 600 x 1000: a table, as a phone without bars has it. */
public final class PlacementTest {
    private static final int FULL = LayoutParams.MATCH_PARENT;
    private static final int WRAP = LayoutParams.WRAP_CONTENT;
    private static final int IN_SCREEN = LayoutParams.FLAG_LAYOUT_IN_SCREEN;
    private static final int NO_LIMITS = LayoutParams.FLAG_LAYOUT_NO_LIMITS;
    private static final int START = Gravity.TOP | Gravity.LEFT;
    private static final Rect SCREEN = new Rect(0, 0, 600, 1000);
    /** A dialog, for what hangs on it. */
    private static final Rect DIALOG = new Rect(50, 300, 550, 700);

    public void testAScreenOfTheApps() {
        int type = LayoutParams.TYPE_BASE_APPLICATION;
        goes(new Rect(0, 0, 600, 1000), window(type, FULL, FULL, Gravity.NO_GRAVITY, 0), null, 600, 1000);
        // Whatever it measured, it fills the screen.
        goes(new Rect(0, 0, 600, 1000), window(type, FULL, FULL, Gravity.NO_GRAVITY, 0), null, 20, 20);
    }

    public void testADialogLiesInTheMiddle() {
        LayoutParams asked = window(LayoutParams.TYPE_APPLICATION, WRAP, WRAP, Gravity.CENTER, 0);
        goes(new Rect(100, 350, 500, 650), asked, null, 400, 300);
        asked.y = 50;
        goes(new Rect(100, 400, 500, 700), asked, null, 400, 300);
        // One that has not been measured is asked how large it would be with all the room there is.
        goes(new Rect(0, 0, 600, 1000), asked, null, Placement.NOT_MEASURED, Placement.NOT_MEASURED);
    }

    public void testAtTheBottomWithAMargin() {
        int gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
        LayoutParams asked = window(LayoutParams.TYPE_APPLICATION, WRAP, WRAP, gravity, 0);
        asked.verticalMargin = 0.1f;
        goes(new Rect(200, 800, 400, 900), asked, null, 200, 100);
    }

    public void testADropDownNearTheEdgeIsMovedInside() {
        LayoutParams asked = at(500, 950, IN_SCREEN);
        goes(new Rect(400, 900, 600, 1000), asked, SCREEN, 200, 100);
        asked = at(-30, -40, IN_SCREEN);
        goes(new Rect(0, 0, 200, 100), asked, SCREEN, 200, 100);
    }

    public void testWithoutLimitsItMayLeaveTheScreen() {
        goes(new Rect(500, 950, 700, 1050), at(500, 950, IN_SCREEN | NO_LIMITS), SCREEN, 200, 100);
        goes(new Rect(-30, -40, 170, 60), at(-30, -40, IN_SCREEN | NO_LIMITS), SCREEN, 200, 100);
    }

    public void testAWindowInAnotherCountsFromThatOne() {
        goes(new Rect(60, 320, 260, 420), at(10, 20, 0), DIALOG, 200, 100);
        // Unless it asks to be placed on the screen.
        goes(new Rect(10, 20, 210, 120), at(10, 20, IN_SCREEN), DIALOG, 200, 100);
        LayoutParams whole = window(LayoutParams.TYPE_APPLICATION_PANEL, FULL, FULL, START, 0);
        goes(DIALOG, whole, DIALOG, 10, 10);
    }

    private static LayoutParams at(int x, int y, int flags) {
        LayoutParams asked = window(LayoutParams.TYPE_APPLICATION_PANEL, WRAP, WRAP, START, flags);
        asked.x = x;
        asked.y = y;
        return asked;
    }

    private static LayoutParams window(int type, int width, int height, int gravity, int flags) {
        LayoutParams asked = new LayoutParams(width, height, type, flags, 0);
        asked.gravity = gravity;
        return asked;
    }

    private static void goes(Rect wanted, LayoutParams asked, Rect parent, int width, int height) {
        ClientWindowFrames frames = new ClientWindowFrames();
        Placement.place(asked, SCREEN, parent, width, height, frames);
        assert wanted.equals(frames.frame) : "expected " + wanted + ", got " + frames;
    }
}
