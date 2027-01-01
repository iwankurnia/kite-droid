package org.kitedroid.window;

import android.content.ClipData;
import android.content.ClipDescription;
import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.view.DragEvent;
import android.view.View;
import android.view.ViewRootImpl;
import java.util.ArrayList;
import java.util.List;
import org.json.JSONObject;
import org.kitedroid.Hidden;
import org.kitedroid.files.Clips;
import org.kitedroid.link.Link;

/**
 * Drag and drop as Android's own events in the app's windows. The drag itself is the desktop's: it tells
 * where the pointer is, and hands over what was dragged at the drop alone.
 */
public final class Dragging {
    private static final Hidden.Method<ViewRootImpl, Void> DISPATCH =
            Hidden.method(ViewRootImpl.class, "dispatchDragEvent", DragEvent.class);
    /*
     * The factory that takes everything differs between the jar we compile against and the image (T135), so
     * an empty event is made and filled: these names are in both.
     */
    private static final Hidden.Method<DragEvent, DragEvent> EMPTY =
            Hidden.method(DragEvent.class, "obtain");
    private static final Hidden.Field<DragEvent, Integer> ACTION =
            Hidden.field(DragEvent.class, "mAction");
    private static final Hidden.Field<DragEvent, Float> X = Hidden.field(DragEvent.class, "mX");
    private static final Hidden.Field<DragEvent, Float> Y = Hidden.field(DragEvent.class, "mY");
    private static final Hidden.Field<DragEvent, ClipDescription> DESCRIPTION =
            Hidden.field(DragEvent.class, "mClipDescription");
    private static final Hidden.Field<DragEvent, ClipData> DATA =
            Hidden.field(DragEvent.class, "mClipData");
    private static final Hidden.Field<DragEvent, Boolean> RESULT =
            Hidden.field(DragEvent.class, "mDragResult");

    private final WindowSession windows;
    private volatile Clips clips;
    /** What the app drags itself, while it does. */
    private volatile ClipData own;
    /* Main thread. */
    private ClipDescription started;
    private boolean droppedInside;
    private boolean taken;

    Dragging(WindowSession windows) {
        this.windows = windows;
    }

    public void join(Link link, Clips joined) {
        clips = joined;
        link.on("drag", this::event);
    }

    /** `View.startDragAndDrop`. Null where no drag began. */
    public IBinder start(int flags, ClipData data) {
        Clips joined = clips;
        if (joined == null || data == null) {
            return null;
        }
        own = data;
        if (!joined.drag(data, (flags & View.DRAG_FLAG_GLOBAL) != 0)) {
            own = null;
            return null;
        }
        return new Binder();
    }

    /** Whether a view took what was dropped. */
    public void dropped(boolean consumed) {
        taken = consumed;
    }

    private void event(JSONObject about) {
        float x = (float) about.optDouble("x");
        float y = (float) about.optDouble("y");
        boolean mine = about.optBoolean("mine") && own != null;
        switch (about.optString("step")) {
            case "enter", "move" -> {
                begin(about, mine);
                toTarget(DragEvent.ACTION_DRAG_LOCATION, x, y, null);
            }
            case "leave" -> {
                if (own == null) {
                    end(false);
                } else {
                    each(DragEvent.ACTION_DRAG_EXITED);
                }
            }
            case "drop" -> {
                begin(about, mine);
                ClipData data = mine ? own : clips.received(about);
                droppedInside = true;
                toTarget(DragEvent.ACTION_DROP, x, y, data);
                if (!mine) {
                    // The app's answer to the drop comes first: both go through the main thread's queue.
                    new Handler(Looper.getMainLooper()).post(() -> end(taken));
                }
            }
            case "ended" -> {
                boolean result = droppedInside ? taken : about.optBoolean("dropped");
                own = null;
                end(result);
            }
            default -> { }
        }
    }

    private void begin(JSONObject about, boolean mine) {
        if (started != null) {
            return;
        }
        started = mine ? own.getDescription() : Clips.described(Clips.types(about), false);
        droppedInside = false;
        taken = false;
        each(DragEvent.ACTION_DRAG_STARTED);
    }

    private void end(boolean result) {
        if (started == null) {
            return;
        }
        for (WindowSession.Shown window : windows.placed()) {
            send(window, DragEvent.ACTION_DRAG_ENDED, 0, 0, null, null, result);
        }
        started = null;
    }

    private void each(int action) {
        for (WindowSession.Shown window : windows.placed()) {
            send(window, action, 0, 0, started, null, false);
        }
    }

    private void toTarget(int action, float x, float y, ClipData data) {
        List<WindowSession.Shown> order = new ArrayList<>(windows.placed());
        for (int i = order.size() - 1; i >= 0; i--) {
            WindowSession.Shown window = order.get(i);
            if (window.frame().contains((int) x, (int) y)) {
                send(window, action, x - window.frame().left, y - window.frame().top, started, data, false);
                return;
            }
        }
    }

    private static void send(WindowSession.Shown window, int action, float x, float y,
            ClipDescription description, ClipData data, boolean result) {
        ViewRootImpl root = Focus.root(window.window());
        if (root != null) {
            DragEvent event = EMPTY.call(null);
            ACTION.set(event, action);
            X.set(event, x);
            Y.set(event, y);
            DESCRIPTION.set(event, description);
            DATA.set(event, data);
            RESULT.set(event, result);
            DISPATCH.call(root, event);
        }
    }
}
