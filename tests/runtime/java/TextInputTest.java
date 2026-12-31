package org.kitedroid.window;

import android.text.InputType;

/** What the desktop's input method hears of a field. */
public final class TextInputTest {
    public void testACursorScrolledFarAwayStaysWithinWhatTheDesktopTakes() {
        same(-16384, TextInput.near(-60000));
        same(16384, TextInput.near(60000));
        same(-9, TextInput.near(-9));
    }

    public void testEveryKindOfPasswordIsOne() {
        for (int variation : new int[] {InputType.TYPE_TEXT_VARIATION_PASSWORD,
                InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD, InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD}) {
            same("password", TextInput.kind(InputType.TYPE_CLASS_TEXT | variation));
        }
        same("pin", TextInput.kind(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_VARIATION_PASSWORD));
    }

    private static void same(Object wanted, Object found) {
        if (!wanted.equals(found)) {
            throw new AssertionError("wanted " + wanted + ", found " + found);
        }
    }
}
