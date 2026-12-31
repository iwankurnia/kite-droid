package org.kitedroid.services;

import android.os.IBinder;
import android.text.InputType;
import android.view.inputmethod.EditorInfo;
import com.android.internal.inputmethod.IInputMethodClient;
import com.android.internal.inputmethod.IRemoteInputConnection;
import com.android.internal.view.IInputMethodManager;
import org.kitedroid.window.WindowSession;

/**
 * There is no on-screen keyboard here: that is the desktop's. What this service hears is only which field
 * takes text, and the desktop is told that (docs/PROTOCOL.md).
 */
final class InputMethodHandler extends Handler {
    private final WindowSession windows;

    InputMethodHandler(WindowSession windows) {
        super(IInputMethodManager.class);
        this.windows = windows;
    }

    /** A window has the focus, or a field in it: without a field that edits, there is no connection. */
    void startInputOrWindowGainedFocus(int reason, IInputMethodClient client, IBinder window, int flags,
            int softInputMode, int windowFlags, EditorInfo editor, IRemoteInputConnection connection) {
        if (editor != null) {
            windows.typing(connection == null ? InputType.TYPE_NULL : editor.inputType);
        }
    }
}
