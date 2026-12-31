package org.kitedroid.window;

import android.os.Handler;
import android.os.Looper;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;
import org.kitedroid.screens.ScreenStack;

/** What the desktop's side says of the app's life: it closes, and whether it still answers. */
public final class Life {
    private Life() {}

    public static void join(Link link, ScreenStack screens) {
        link.on("close", event -> screens.leave());
        // An ordinary handler: the answer waits behind what the input before it set going. Twice, because a
        // click is itself posted by the touch that makes it.
        Handler main = new Handler(Looper.getMainLooper());
        link.on("ping", event -> {
            long number = event.optLong("n");
            main.post(() -> main.post(() -> link.send(Message.event("pong").with("n", number))));
        });
    }
}
