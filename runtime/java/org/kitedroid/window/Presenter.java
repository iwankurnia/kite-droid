package org.kitedroid.window;

import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.util.Log;
import android.view.Display;
import android.view.View;
import android.view.ViewRootImpl;
import android.view.WindowManager;
import android.view.WindowManagerGlobal;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;
import org.kitedroid.screens.ScreenStack;

/**
 * Tells the desktop's side which layers there are: after each new picture or change of the windows, once. It
 * also takes what the desktop says of its own window. All on the main thread.
 */
public final class Presenter {
    /** DRM's four bytes a pixel that the desktop takes: AR24, XR24, AB24 and XB24. */
    private static final Set<Long> FORMATS = Set.of(0x34325241L, 0x34325258L, 0x34324241L, 0x34324258L);
    private static final Hidden.Field<ViewRootImpl, WindowManager.LayoutParams> ATTRIBUTES =
            Hidden.field(ViewRootImpl.class, "mWindowAttributes");
    private static final Hidden.Field<WindowManagerGlobal, ArrayList<ViewRootImpl>> ROOTS =
            Hidden.field(WindowManagerGlobal.class, "mRoots");
    private static final Hidden.Type ATTACH_INFO = Hidden.type("android.view.View$AttachInfo");
    private static final Hidden.Field<ViewRootImpl, Object> ATTACHED =
            Hidden.field(ViewRootImpl.class, "mAttachInfo");
    private static final Hidden.Field<Object, Integer> DISPLAY_STATE =
            Hidden.field(ATTACH_INFO, "mDisplayState");
    private static final Hidden.Field<ViewRootImpl, Object> TAKEN =
            Hidden.field(ViewRootImpl.class, "mSurfaceHolder");
    /** What the desktop takes (host/kitedroid/messages.py): a longer side, and more layers, end the link. */
    private static final int SIDE_AT_MOST = 8192;
    private static final int LAYERS_AT_MOST = 64;
    /** A format's twin whose fourth byte means nothing. */
    private static final Map<Long, Long> OPAQUE = Map.of(0x34325241L, 0x34325258L, 0x34324241L, 0x34324258L);
    /** A buffer is at most these many, so that the files and names stay few. */
    private static final int BUFFERS_A_LAYER = 8;
    /** A picture that has not been painted after this long is in a window that nobody sees. */
    private static final long UNSEEN_MILLIS = 500;

    private final Link link;
    private final WindowSession windows;
    private final ScreenStack screens;
    private boolean focused = true;
    private final Handler main = Handler.createAsync(Looper.getMainLooper());
    /** By layer's number, the buffers the desktop knows with their sizes. */
    private final Map<Long, Map<Long, Long>> announced = new HashMap<>();
    private final Runnable present = this::present;
    private final Runnable unseen = () -> seen(false);
    private final long[] about = new long[20];
    private final InnerSurfaces inside = new InnerSurfaces();
    private long sequence;
    /** A present is out and its frame has not come. */
    private boolean expecting;
    private boolean hidden;
    private int described;
    /** A view's own surface has a picture that waits for its turn. */
    private boolean waiting;

    private Presenter(Link link, WindowSession windows, ScreenStack screens) {
        this.link = link;
        this.windows = windows;
        this.screens = screens;
    }

    /** From now on the windows are shown through this link. */
    public static void join(Link link, WindowSession windows, ScreenStack screens) {
        Presenter presenter = new Presenter(link, windows, screens);
        screens.whenDescribed((title, colour) -> {
            Message message = Message.event("title").with("text", line(title));
            link.send(colour == 0 ? message : message.with("colour", colour & 0xffffff));
        });
        screens.whenAway(() -> link.send(Message.event("background")));
        link.on("frame", event -> presenter.painted());
        link.on("released", presenter::released);
        link.on("configure", presenter::configured);
        windows.whenChanged(() -> {
            presenter.main.removeCallbacks(presenter.present);
            presenter.main.post(presenter.present);
        });
        FrameClock.presentWith(presenter);
    }

    /** An app wants a frame: unless one is on its way, the same picture is shown again to get one. */
    void askForFrame() {
        if (!expecting) {
            present();
        }
    }

    /**
     * Something that draws at its own pace has a new picture. It is sent once the last present was painted:
     * drawing more than is painted would only cost battery.
     */
    void presentInTurn() {
        waiting = true;
        if (!expecting) {
            present();
        }
    }

    void present() {
        waiting = false;
        sequence++;
        described = 0;
        List<JSONObject> layers = new ArrayList<>();
        Set<Long> there = new HashSet<>();
        // One fence, which passes when all of them have.
        int fence = -1;
        for (WindowSession.Shown window : windows.placed()) {
            ViewRootImpl root = Focus.root(window.window());
            for (Layer layer : root == null ? List.<Layer>of() : layers(root, window)) {
                if (layer.fence >= 0) {
                    fence = fence < 0 ? layer.fence : Layers.merge(fence, layer.fence);
                }
                there.add(layer.number);
                layers.add(layer.placed);
            }
        }
        forget(there);
        sendPresent(new JSONArray(layers), fence);
        if (!expecting && !hidden) {
            main.postDelayed(unseen, UNSEEN_MILLIS);
        }
        expecting = true;
    }

    /** Fills {@link #about}; false if the layer has no picture yet, or the desktop takes no more of them. */
    private boolean ask(long queue) {
        if (described == LAYERS_AT_MOST) {
            Log.w("kite-droid", "more layers than the desktop takes");
            return false;
        }
        if (!Layers.describe(queue, sequence, about)) {
            return false;
        }
        described++;
        return true;
    }

    /** One layer of a present, which is known to the desktop by now. Whoever has it closes the fence. */
    private record Layer(long number, JSONObject placed, int fence) {}

    /** A window with the surfaces inside it, the lowest first: all of the same moment. */
    private List<Layer> layers(ViewRootImpl root, WindowSession.Shown window) {
        long queue = Layers.layer(root);
        boolean taken = TAKEN.get(root) != null;
        if (queue != 0 && taken) {
            Layers.pace(queue);
        }
        if (queue == 0 || !ask(queue)) {
            return List.of();
        }
        long number = about[0];
        long picture = about[18];
        Rect room = ATTRIBUTES.get(root).surfaceInsets;
        Rect frame = window.frame();
        Rect place = new Rect(0, 0, (int) about[2], (int) about[3]);
        if (taken) {
            // A native activity may draw in another size, and it is stretched as on a phone.
            place.set(0, 0, frame.width() + room.left + room.right, frame.height() + room.top + room.bottom);
        }
        place.offset(frame.left - room.left, frame.top - room.top);
        boolean opaque = taken && !PixelFormat.formatHasAlpha(ATTRIBUTES.get(root).format);
        Layer own = describe(place, null, opaque);
        List<Layer> all = new ArrayList<>();
        boolean backed = false;
        int above = 0;
        for (InnerSurfaces.Inner inner : inside.of(root, number, picture)) {
            backed |= inner.under() && inner.opaque();
            Rect at = moved(inner.place(), place);
            Rect seen = moved(inner.seen(), place);
            // One that was scrolled away has a clip whose sides have passed each other.
            boolean any = !seen.isEmpty() && seen.intersect(frame);
            if (!any || !ask(inner.layer())) {
                continue;
            }
            Layer layer = describe(at, seen, inner.opaque());
            if (layer != null) {
                all.add(inner.under() ? above++ : all.size(), layer);
            }
        }
        if (own != null) {
            all.add(above, own);
        }
        if (!all.isEmpty()) {
            dim(all.get(0).placed, window, frame, backed);
        }
        return all;
    }

    private static Rect moved(Rect rect, Rect by) {
        Rect moved = new Rect(rect);
        moved.offset(by.left, by.top);
        return moved;
    }

    /** What the desktop cannot show: its files are closed, and the buffer goes back to the app. */
    private Layer refuse() {
        try {
            ParcelFileDescriptor.adoptFd((int) about[16]).close();
            if (about[17] >= 0) {
                ParcelFileDescriptor.adoptFd((int) about[17]).close();
            }
        } catch (IOException error) {
            throw new IllegalStateException("cannot close a picture's files", error);
        }
        if (about[19] != 0) {
            Layers.released(about[0], about[1], sequence);
        }
        return null;
    }

    /**
     * How dark it is behind a window. Behind a hole for an opaque surface it is black, as on a phone: its
     * first picture may not be there yet. A window that is smaller than the screen would darken what is
     * beside it with that, so there it is left as it is.
     */
    private void dim(JSONObject lowest, WindowSession.Shown window, Rect frame, boolean backed) {
        float dim = (window.flags() & WindowManager.LayoutParams.FLAG_DIM_BEHIND) != 0 ? window.dim() : 0;
        if (backed && frame.contains(screens.configuration().windowConfiguration.getBounds())) {
            dim = 1;
        }
        try {
            lowest.put("dim", Math.round(255 * dim));
        } catch (JSONException error) {
            throw new IllegalStateException("cannot describe a window", error);
        }
    }

    /**
     * Announces the buffer that {@link #about} tells of if it is new, and says where it goes.
     *
     * @param seen what is not cut off, or null for all of it
     * @param opaque its fourth byte means nothing, whatever the format says
     * @return null if the desktop could not show it
     */
    private Layer describe(Rect place, Rect seen, boolean opaque) {
        long layer = about[0];
        long buffer = about[1];
        long size = about[2] << 32 | about[3];
        if (opaque) {
            about[4] = OPAQUE.getOrDefault(about[4], about[4]);
        }
        int longest = Math.max(Math.max(place.width(), place.height()), (int) Math.max(about[2], about[3]));
        int farthest = Math.max(Math.abs(place.left), Math.abs(place.top));
        if (!FORMATS.contains(about[4]) || longest > SIDE_AT_MOST || farthest > SIDE_AT_MOST) {
            Log.w("kite-droid", "a picture that the desktop does not take: format " + about[4] + ", "
                    + about[2] + " x " + about[3] + " at " + place);
            return refuse();
        }
        ParcelFileDescriptor file = ParcelFileDescriptor.adoptFd((int) about[16]);
        try (file) {
            Map<Long, Long> known = announced.computeIfAbsent(layer, any -> new HashMap<>());
            if (!known.containsKey(buffer)) {
                dropOthers(layer, known, size);
                announce(file.getFileDescriptor());
                known.put(buffer, size);
            }
            JSONObject placed = new JSONObject()
                    .put("layer", layer)
                    .put("buf", buffer)
                    .put("x", place.left)
                    .put("y", place.top)
                    .put("w", place.width())
                    .put("h", place.height())
                    .put("dim", 0);
            if (seen != null && !seen.contains(place)) {
                placed.put("crop", new JSONArray(
                        List.of(seen.left, seen.top, seen.width(), seen.height())));
            }
            return new Layer(layer, placed, (int) about[17]);
        } catch (IOException | JSONException error) {
            throw new IllegalStateException("cannot describe a window's picture", error);
        }
    }

    private void announce(FileDescriptor file) throws JSONException {
        Message message = Message.event(about[6] != 0 ? "shm" : "buffer")
                .with("layer", about[0])
                .with("buf", about[1])
                .with("w", about[2])
                .with("h", about[3])
                .with("fourcc", about[4]);
        int planes = (int) about[7];
        if (about[6] != 0) {
            link.send(message.with("stride", about[9]).carrying(file));
            return;
        }
        JSONArray described = new JSONArray();
        FileDescriptor[] files = new FileDescriptor[planes];
        for (int i = 0; i < planes; i++) {
            described.put(new JSONObject().put("offset", about[8 + 2 * i]).put("stride", about[9 + 2 * i]));
            files[i] = file;
        }
        link.send(message.with("modifier", unsigned(about[5])).with("planes", described).carrying(files));
    }

    /** A modifier is 64 bits without a sign. */
    private static Object unsigned(long value) {
        return value >= 0 ? value : new java.math.BigInteger(Long.toUnsignedString(value));
    }

    /** After a new size the old buffers are never drawn into again. */
    private void dropOthers(long layer, Map<Long, Long> known, long size) {
        List<Long> old = new ArrayList<>();
        known.forEach((buffer, was) -> {
            if (was != size) {
                old.add(buffer);
            }
        });
        if (known.size() - old.size() >= BUFFERS_A_LAYER) {
            old.addAll(known.keySet());
        }
        old.forEach(buffer -> {
            unbuffer(layer, buffer);
            known.remove(buffer);
        });
    }

    private void forget(Set<Long> there) {
        announced.entrySet().removeIf(entry -> {
            if (there.contains(entry.getKey())) {
                return false;
            }
            entry.getValue().keySet().forEach(buffer -> unbuffer(entry.getKey(), buffer));
            return true;
        });
    }

    private void unbuffer(long layer, long buffer) {
        link.send(Message.event("unbuffer").with("layer", layer).with("buf", buffer));
    }

    /** With the fence of the pictures that the chip may still be drawing, or -1. */
    private void sendPresent(JSONArray layers, int fence) {
        Message message = Message.event("present")
                .with("layers", layers)
                .with("seq", sequence)
                .with("fences", fence < 0 ? 0 : 1);
        if (fence < 0) {
            link.send(message);
            return;
        }
        ParcelFileDescriptor held = ParcelFileDescriptor.adoptFd(fence);
        try (held) {
            link.send(message.carrying(held.getFileDescriptor()));
        } catch (IOException error) {
            throw new IllegalStateException("cannot close a fence", error);
        }
    }

    private void painted() {
        expecting = false;
        main.removeCallbacks(unseen);
        if (hidden) {
            seen(true);
        }
        FrameClock.frame();
        if (waiting && !expecting) {
            present();
        }
    }

    /**
     * The desktop paints no window that is covered or on another workspace. A view root that waited for that
     * frame would hold back every ordinary message of the main thread with it, so frames go on, slowly, and
     * Android is told that the display is off: it then draws nothing (T98).
     */
    private void seen(boolean now) {
        hidden = !now;
        for (ViewRootImpl root : ROOTS.get(WindowManagerGlobal.getInstance())) {
            DISPLAY_STATE.set(ATTACHED.get(root), now ? Display.STATE_ON : Display.STATE_OFF);
            View view = root.getView();
            if (now && view != null) {
                view.invalidate();
            }
        }
        FrameClock.unseen(hidden);
        Layers.unseen(hidden);
    }

    /** The buffer may be drawn into again. Its layer may be hidden, or gone, by now. */
    private void released(JSONObject event) {
        Layers.released(event.optLong("layer"), event.optLong("buf"), event.optLong("seq"));
    }

    /** As the desktop takes a title: one line, and not a long one (host/kitedroid/messages.py). */
    private static String line(String title) {
        String line = title.replaceAll("\\p{C}+|\\s+", " ").trim();
        int points = Math.min(128, line.codePointCount(0, line.length()));
        return line.substring(0, line.offsetByCodePoints(0, points));
    }

    private void configured(JSONObject event) {
        screens.resize(event.optInt("w"), event.optInt("h"), event.optInt("density"),
                event.optBoolean("dark"), (float) event.optDouble("font", 1));
        boolean now = event.optBoolean("focused");
        if (now && !focused) {
            screens.comeBack();
        }
        focused = now;
        windows.active(now);
    }
}
