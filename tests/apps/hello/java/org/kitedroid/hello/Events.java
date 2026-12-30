package org.kitedroid.hello;

import android.app.Activity;
import java.util.ArrayList;
import java.util.List;

/** What the screens were told, in order, and which of them there are. Touched on the main thread alone. */
public final class Events {
    public static final List<String> SAID = new ArrayList<>();
    public static final List<Activity> LIVE = new ArrayList<>();

    private Events() {}
}
