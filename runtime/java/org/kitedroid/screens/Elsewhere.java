package org.kitedroid.screens;

import android.content.Intent;
import java.util.function.BiConsumer;

/** What answers the intents that on a phone another app takes: the desktop's side, so far only files. */
public interface Elsewhere {
    /**
     * The intent to hand out, or null where the app's own screens are to be looked through.
     *
     * @param asked as the app gave it, which may be a chooser around what it wants
     */
    Intent handedOut(Intent asked, String ownPackage);

    /** Asks; `answered` runs later on the main thread, once, with an {@code Activity.RESULT_*} and data. */
    void ask(Intent intent, BiConsumer<Integer, Intent> answered);
}
