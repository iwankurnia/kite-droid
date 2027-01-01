package org.kitedroid.screens;

import android.content.Intent;
import java.util.List;
import java.util.function.BiConsumer;

/** What answers the intents that on a phone another app takes: the desktop's side, so far only files. */
public interface Elsewhere {
    /**
     * The intent to hand out, or null where the app's own screens are to be looked through.
     *
     * @param asked as the app gave it, which may be a chooser around what it wants
     */
    Intent handedOut(Intent asked, String ownPackage);

    /**
     * Hands an intent that none of the app's screens answers to the desktop: a link, a file, or something
     * shared. False where it is not one that goes out.
     */
    boolean takes(Intent asked, String ownPackage);

    /** Asks; `answered` runs later on the main thread, once, with an {@code Activity.RESULT_*} and data. */
    void ask(Intent intent, BiConsumer<Integer, Intent> answered);

    /** Whether the person can be asked for something that would give one of {@code permissions}. */
    boolean asksFor(List<String> permissions);

    /**
     * Has the person asked. {@code answered} runs later on the main thread, once, with what is allowed and
     * what was refused once, by the desktop's words ({@code Grants.toldBy}).
     */
    void permit(List<String> permissions, BiConsumer<List<String>, List<String>> answered);
}
