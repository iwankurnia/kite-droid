package org.kitedroid.services;

import android.hardware.input.IInputManager;
import android.os.IBinder;
import android.view.PointerIcon;
import org.kitedroid.window.WindowSession;
import android.os.Parcel;
import android.view.InputDevice;
import android.view.KeyCharacterMap;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import org.kitedroid.Hidden;

/**
 * One keyboard: the virtual one that every Android has, number -1, with Android's own full layout. Without a
 * full layout Backspace, Delete and the arrows do nothing.
 */
final class InputHandler extends Handler {
    private static final int ID = KeyCharacterMap.VIRTUAL_KEYBOARD;

    private static final Hidden.Field<KeyCharacterMap, Long> POINTER =
            Hidden.field(KeyCharacterMap.class, "mPtr");
    private static final Hidden.Method<KeyCharacterMap, KeyCharacterMap> LAID_OVER = Hidden.method(
            KeyCharacterMap.class, "nativeObtainMapWithOverlay", long.class, String.class, String.class);

    /** Made at the first question: it reads a file, and an app may never ask. */
    private InputDevice keyboard;

    private final WindowSession windows;

    InputHandler(WindowSession windows) {
        super(IInputManager.class);
        this.windows = windows;
    }

    /** A view asks for another shape of the mouse's pointer, which is the desktop's to draw. */
    boolean setPointerIcon(PointerIcon icon, int display, int device, int pointer, IBinder window) {
        if (windows != null && icon != null) {
            windows.pointing(icon.getType());
        }
        return true;
    }

    int[] getInputDeviceIds() {
        return new int[] {ID};
    }

    synchronized InputDevice getInputDevice(int id) {
        if (id != ID) {
            return null;
        }
        if (keyboard == null) {
            keyboard = new InputDevice.Builder()
                    .setId(ID)
                    .setName("kite-droid keyboard")
                    .setDescriptor("kite-droid")
                    .setSources(InputDevice.SOURCE_KEYBOARD)
                    .setKeyboardType(InputDevice.KEYBOARD_TYPE_ALPHABETIC)
                    .setKeyCharacterMap(layout())
                    .build();
        }
        return keyboard;
    }

    /**
     * Android's own full layout. Only the input system, which is not here, can load a layout as a keyboard's
     * base: what there is instead takes a map and lays a text over it. So the map is an empty full keyboard,
     * read from a parcel in the form android_view_KeyCharacterMap.cpp writes, and the text is Android's
     * layout, called an overlay.
     */
    private static KeyCharacterMap layout() {
        Path file = Path.of(System.getenv("ANDROID_ROOT"), "usr/keychars/Virtual.kcm");
        String text;
        try {
            text = Files.readString(file);
        } catch (IOException error) {
            throw new UncheckedIOException("cannot read the keyboard layout " + file, error);
        }
        KeyCharacterMap empty = emptyFullKeyboard(file.toString());
        String overlay = text.replaceFirst("(?m)^type FULL$", "type OVERLAY");
        KeyCharacterMap full = LAID_OVER.call(null, POINTER.get(empty), file.toString(), overlay);
        if (full == null) {
            throw new IllegalStateException("Android did not take the keyboard layout " + file);
        }
        return full;
    }

    /** Named after the file, which Android reads again if another layout is ever laid over the map. */
    private static KeyCharacterMap emptyFullKeyboard(String file) {
        Parcel parcel = Parcel.obtain();
        try {
            parcel.writeInt(ID);
            parcel.writeBoolean(true);  // there is a map
            parcel.writeString8(file);
            parcel.writeInt(KeyCharacterMap.FULL);
            parcel.writeBoolean(false);  // nothing is laid over it
            // No keys, no remapped keys, no scan codes, no usage codes.
            for (int i = 0; i < 4; i++) {
                parcel.writeInt(0);
            }
            parcel.setDataPosition(0);
            return KeyCharacterMap.CREATOR.createFromParcel(parcel);
        } finally {
            parcel.recycle();
        }
    }
}
