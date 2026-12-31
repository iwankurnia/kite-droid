package org.kitedroid.window;

import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.InputDevice;
import android.view.InputEvent;
import android.view.KeyCharacterMap;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.ViewRootImpl;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;

/**
 * What the person does to the desktop's window, as Android's own events in the app's windows: touch, wheel,
 * keys and text. All on the main thread.
 */
public final class InputEvents {
    private static final Hidden.Method<ViewRootImpl, Void> DISPATCH =
            Hidden.method(ViewRootImpl.class, "dispatchInputEvent", InputEvent.class);

    private final WindowSession windows;
    private final Handler main = new Handler(Looper.getMainLooper());
    /** Where the touch that is going on began; its events all go there. */
    private WindowSession.Shown touched;
    private long downAt;
    /** The right button is a long press, so its release says nothing. */
    private boolean held;
    private View typedInto;
    private InputConnection connection;

    private InputEvents(WindowSession windows) {
        this.windows = windows;
    }

    public static void join(Link link, WindowSession windows) {
        InputEvents input = new InputEvents(windows);
        TextInput.join(link, windows);
        Pointer.join(link, windows);
        link.on("touch", input::touch);
        link.on("scroll", input::scroll);
        link.on("key", input::key);
        link.on("back", event -> input.back());
        link.on("text", event -> input.text(event.optString("text"), true));
        link.on("compose", event -> input.text(event.optString("text"), false));
    }

    private void touch(JSONObject event) {
        int action = event.optInt("action");
        JSONArray points = event.optJSONArray("points");
        int changed = event.optInt("changed");
        if (points == null || points.length() == 0) {
            return;
        }
        if (action == MotionEvent.ACTION_HOVER_MOVE || action == MotionEvent.ACTION_HOVER_EXIT) {
            hover(action, points);
            return;
        }
        if (action == MotionEvent.ACTION_DOWN) {
            windows.comeBack();
        }
        boolean right = event.optInt("button") == 3;
        if (held && right) {
            // The press is let go by the timer.
            return;
        }
        if (action == MotionEvent.ACTION_DOWN) {
            JSONObject first = points.optJSONObject(0);
            downAt = SystemClock.uptimeMillis();
            touched = target((float) first.optDouble("x"), (float) first.optDouble("y"));
        }
        if (touched == null) {
            return;
        }
        send(touched, motion(action | changed << MotionEvent.ACTION_POINTER_INDEX_SHIFT, points,
                InputDevice.SOURCE_TOUCHSCREEN, MotionEvent.TOOL_TYPE_FINGER, 0, 0));
        if (action == MotionEvent.ACTION_DOWN && right) {
            held = true;
            WindowSession.Shown on = touched;
            main.postDelayed(() -> {
                held = false;
                send(on, motion(MotionEvent.ACTION_UP, points, InputDevice.SOURCE_TOUCHSCREEN,
                        MotionEvent.TOOL_TYPE_FINGER, 0, 0));
            }, ViewConfiguration.getLongPressTimeout() + 100);
        }
    }

    /** The mouse moving with no button down: what it is over lights up, and may change its shape. */
    private void hover(int action, JSONArray points) {
        JSONObject point = points.optJSONObject(0);
        WindowSession.Shown window = target((float) point.optDouble("x"), (float) point.optDouble("y"));
        if (window != null) {
            downAt = SystemClock.uptimeMillis();
            send(window, motion(action, points, InputDevice.SOURCE_MOUSE, MotionEvent.TOOL_TYPE_MOUSE, 0, 0));
        }
    }

    /**
     * The window a press at this place goes to, from the top: the one it is in, or a modal one, which takes
     * what is outside it too. Those that only watch hear that something happened outside them.
     */
    private WindowSession.Shown target(float x, float y) {
        List<WindowSession.Shown> order = new ArrayList<>(windows.placed());
        for (int i = order.size() - 1; i >= 0; i--) {
            WindowSession.Shown window = order.get(i);
            int flags = window.flags();
            if ((flags & WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE) != 0) {
                continue;
            }
            if (window.frame().contains((int) x, (int) y)) {
                return window;
            }
            if ((flags & (WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
                    | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE)) == 0) {
                return window;
            }
            if ((flags & WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH) != 0) {
                long now = SystemClock.uptimeMillis();
                MotionEvent outside = MotionEvent.obtain(now, now, MotionEvent.ACTION_OUTSIDE, x, y, 0);
                // Without a source it is not taken for a pointer's and never reaches the window's views.
                outside.setSource(InputDevice.SOURCE_TOUCHSCREEN);
                send(window, outside);
            }
        }
        return null;
    }

    private MotionEvent motion(int action, JSONArray points, int source, int tool, float across,
            float down) {
        int count = points.length();
        MotionEvent.PointerProperties[] who = new MotionEvent.PointerProperties[count];
        MotionEvent.PointerCoords[] where = new MotionEvent.PointerCoords[count];
        for (int i = 0; i < count; i++) {
            JSONObject point = points.optJSONObject(i);
            who[i] = new MotionEvent.PointerProperties();
            who[i].id = point.optInt("id");
            who[i].toolType = tool;
            where[i] = new MotionEvent.PointerCoords();
            where[i].x = (float) point.optDouble("x");
            where[i].y = (float) point.optDouble("y");
            where[i].pressure = (float) point.optDouble("pressure", 1);
            where[i].size = 1;
            where[i].setAxisValue(MotionEvent.AXIS_HSCROLL, across);
            where[i].setAxisValue(MotionEvent.AXIS_VSCROLL, down);
        }
        return MotionEvent.obtain(downAt, SystemClock.uptimeMillis(), action, count, who, where, 0, 0, 1, 1,
                KeyCharacterMap.VIRTUAL_KEYBOARD, 0, source, 0);
    }

    private void send(WindowSession.Shown window, MotionEvent event) {
        ViewRootImpl root = Focus.root(window.window());
        if (root != null) {
            event.offsetLocation(-window.frame().left, -window.frame().top);
            DISPATCH.call(root, event);
        }
    }

    private void scroll(JSONObject event) {
        float x = (float) event.optDouble("x");
        float y = (float) event.optDouble("y");
        WindowSession.Shown window = target(x, y);
        ViewRootImpl root = window == null ? null : Focus.root(window.window());
        if (root == null || root.getView() == null) {
            return;
        }
        float across = (float) event.optDouble("dx");
        float down = (float) event.optDouble("dy");
        if (event.optBoolean("smooth")) {
            // Android counts in notches, and says how many pixels one is.
            ViewConfiguration view = ViewConfiguration.get(root.getView().getContext());
            across /= view.getScaledHorizontalScrollFactor();
            down /= view.getScaledVerticalScrollFactor();
        }
        MotionEvent.PointerProperties who = new MotionEvent.PointerProperties();
        who.toolType = MotionEvent.TOOL_TYPE_MOUSE;
        MotionEvent.PointerCoords where = new MotionEvent.PointerCoords();
        where.x = x;
        where.y = y;
        where.setAxisValue(MotionEvent.AXIS_HSCROLL, across);
        // Up is positive to Android.
        where.setAxisValue(MotionEvent.AXIS_VSCROLL, -down);
        long now = SystemClock.uptimeMillis();
        send(window, MotionEvent.obtain(now, now, MotionEvent.ACTION_SCROLL, 1,
                new MotionEvent.PointerProperties[] {who}, new MotionEvent.PointerCoords[] {where},
                0, 0, 1, 1,
                KeyCharacterMap.VIRTUAL_KEYBOARD, 0, InputDevice.SOURCE_MOUSE, 0));
    }

    private ViewRootImpl focused() {
        var window = windows.focused();
        return window == null ? null : Focus.root(window);
    }

    private void key(JSONObject event) {
        int meta = event.optInt("meta");
        // Android wants to know which of the two keys: the left one.
        meta |= ((meta & KeyEvent.META_SHIFT_ON) != 0 ? KeyEvent.META_SHIFT_LEFT_ON : 0)
                | ((meta & KeyEvent.META_CTRL_ON) != 0 ? KeyEvent.META_CTRL_LEFT_ON : 0)
                | ((meta & KeyEvent.META_ALT_ON) != 0 ? KeyEvent.META_ALT_LEFT_ON : 0)
                | ((meta & KeyEvent.META_META_ON) != 0 ? KeyEvent.META_META_LEFT_ON : 0);
        press(event.optBoolean("down") ? KeyEvent.ACTION_DOWN : KeyEvent.ACTION_UP, event.optInt("code"),
                event.optBoolean("repeat") ? 1 : 0, meta);
    }

    private void back() {
        press(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_BACK, 0, 0);
        press(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_BACK, 0, 0);
    }

    private void press(int action, int code, int repeat, int meta) {
        ViewRootImpl root = focused();
        if (root != null) {
            long now = SystemClock.uptimeMillis();
            DISPATCH.call(root, new KeyEvent(now, now, action, code, repeat, meta,
                    KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0, InputDevice.SOURCE_KEYBOARD));
        }
    }

    /** Into the field that has the focus, through the way in that the field offers an input method. */
    private void text(String text, boolean finished) {
        ViewRootImpl root = focused();
        View field = root == null || root.getView() == null ? null : root.getView().findFocus();
        if (field != typedInto) {
            typedInto = field;
            connection = field == null ? null : field.onCreateInputConnection(new EditorInfo());
        }
        if (connection == null) {
            return;
        }
        if (finished) {
            connection.commitText(text, 1);
        } else if (text.isEmpty()) {
            // Given up, or about to be committed: the unfinished letters go, they do not stay.
            connection.setComposingText("", 1);
            connection.finishComposingText();
        } else {
            connection.setComposingText(text, 1);
        }
    }
}
