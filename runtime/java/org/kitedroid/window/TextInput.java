package org.kitedroid.window;

import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.text.Layout;
import android.view.View;
import android.view.ViewRootImpl;
import android.view.ViewTreeObserver;
import android.widget.TextView;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/**
 * Tells the desktop's input method when a field takes text, of which kind, and where its cursor is. What is
 * typed comes back as events ({@link InputEvents}); none of it is written anywhere. All on the main thread.
 */
final class TextInput {
    /** The desktop ends the link for a place farther away (host/kitedroid/messages.py). */
    private static final int FARTHEST = 16384;

    private final Link link;
    private final WindowSession windows;
    private final Handler main = new Handler(Looper.getMainLooper());
    /** Looks where the cursor is each time the field's window draws, so only when something changes. */
    private final ViewTreeObserver.OnPreDrawListener follow = () -> {
        tell();
        return true;
    };
    private int inputType;
    private View root;
    private String told = "";

    private TextInput(Link link, WindowSession windows) {
        this.link = link;
        this.windows = windows;
    }

    static void join(Link link, WindowSession windows) {
        TextInput input = new TextInput(link, windows);
        windows.whenTyping(type -> input.main.post(() -> input.typing(type)));
    }

    private void typing(int type) {
        inputType = type;
        watch(false);
        if (type == InputType.TYPE_NULL) {
            if (!told.isEmpty()) {
                told = "";
                link.send(Message.event("text-input").with("on", false));
            }
            return;
        }
        watch(true);
        tell();
    }

    private void watch(boolean on) {
        if (root != null && root.getViewTreeObserver().isAlive()) {
            root.getViewTreeObserver().removeOnPreDrawListener(follow);
        }
        root = null;
        var window = on ? windows.focused() : null;
        ViewRootImpl shown = window == null ? null : Focus.root(window);
        if (shown != null && shown.getView() != null) {
            root = shown.getView();
            root.getViewTreeObserver().addOnPreDrawListener(follow);
        }
    }

    private void tell() {
        View field = root == null ? null : root.findFocus();
        if (field == null) {
            return;
        }
        Rect frame = windows.frameOfFocused();
        Rect cursor = cursor(field);
        int[] at = new int[2];
        field.getLocationInWindow(at);
        int x = near(frame.left + at[0] + cursor.left);
        int y = near(frame.top + at[1] + cursor.top);
        String kind = kind(inputType);
        String now = x + " " + y + " " + cursor.height() + " " + kind;
        if (!now.equals(told)) {
            told = now;
            link.send(Message.event("text-input").with("on", true).with("x", x).with("y", y)
                    .with("h", Math.min(8192, Math.max(1, cursor.height()))).with("kind", kind));
        }
    }

    /** In a long text the cursor may be scrolled any number of pixels out of sight. */
    static int near(int place) {
        return Math.max(-FARTHEST, Math.min(FARTHEST, place));
    }

    /** In the field's own pixels: the text cursor, or the whole field where it shows no text of Android's. */
    private static Rect cursor(View field) {
        if (field instanceof TextView text && text.getLayout() != null) {
            Layout layout = text.getLayout();
            int at = Math.max(0, text.getSelectionEnd());
            int line = layout.getLineForOffset(at);
            int left = (int) layout.getPrimaryHorizontal(at) + text.getTotalPaddingLeft() - text.getScrollX();
            int top = layout.getLineTop(line) + text.getTotalPaddingTop() - text.getScrollY();
            return new Rect(left, top, left + 1, top + layout.getLineBottom(line) - layout.getLineTop(line));
        }
        return new Rect(0, 0, 1, field.getHeight());
    }

    /** As the desktop names the kinds of field (host/kitedroid/messages.py). */
    static String kind(int inputType) {
        int variation = inputType & InputType.TYPE_MASK_VARIATION;
        return switch (inputType & InputType.TYPE_MASK_CLASS) {
            case InputType.TYPE_CLASS_NUMBER ->
                    variation == InputType.TYPE_NUMBER_VARIATION_PASSWORD ? "pin" : "number";
            case InputType.TYPE_CLASS_PHONE -> "phone";
            case InputType.TYPE_CLASS_DATETIME -> "number";
            default -> switch (variation) {
                case InputType.TYPE_TEXT_VARIATION_PASSWORD, InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD,
                        InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD -> "password";
                case InputType.TYPE_TEXT_VARIATION_URI -> "uri";
                case InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS,
                        InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS -> "email";
                default -> "text";
            };
        };
    }
}
