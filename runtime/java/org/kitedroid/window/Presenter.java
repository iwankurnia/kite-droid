package org.kitedroid.window;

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
    private static final int FENCES_AT_MOST = 16;
    /** A buffer is at most these many, so that the files and names stay few. */
    private static final int BUFFERS_A_LAYER = 8;
    /** A picture that has not been painted after this long is in a window that nobody sees. */
    private static final long UNSEEN_MILLIS = 500;

    private final Link link;
    private final WindowSession windows;
    private final ScreenStack screens;
    private final Handler main = Handler.createAsync(Looper.getMainLooper());
    /** By layer's number, the buffers the desktop knows with their sizes. */
    private final Map<Long, Map<Long, Long>> announced = new HashMap<>();
    private final Runnable present = this::present;
    private final Runnable unseen = () -> seen(false);
    private final long[] about = new long[18];
    private long sequence;
    /** A present is out and its frame has not come. */
    private boolean expecting;
    private boolean hidden;

    private Presenter(Link link, WindowSession windows, ScreenStack screens) {
        this.link = link;
        this.windows = windows;
        this.screens = screens;
    }

    /** From now on the windows are shown through this link. */
    public static void join(Link link, WindowSession windows, ScreenStack screens) {
        Presenter presenter = new Presenter(link, windows, screens);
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

    void present() {
        JSONArray layers = new JSONArray();
        Set<Long> there = new HashSet<>();
        List<Integer> fences = new ArrayList<>();
        for (WindowSession.Shown window : windows.placed()) {
            ViewRootImpl root = Focus.root(window.window());
            long layer = root == null ? 0 : Layers.layer(root);
            if (layer == 0 || !Layers.describe(layer, about)) {
                continue;
            }
            if (about[17] >= 0) {
                fences.add((int) about[17]);
            }
            JSONObject placed = place(root, window);
            if (placed != null) {
                there.add(about[0]);
                layers.put(placed);
            }
        }
        forget(there);
        sendPresent(layers, fences);
        if (!expecting && !hidden) {
            main.postDelayed(unseen, UNSEEN_MILLIS);
        }
        expecting = true;
    }

    /** Announces the buffer if it is new and says where it goes; null if the desktop could not show it. */
    private JSONObject place(ViewRootImpl root, WindowSession.Shown window) {
        long layer = about[0];
        long buffer = about[1];
        int width = (int) about[2];
        int height = (int) about[3];
        ParcelFileDescriptor file = ParcelFileDescriptor.adoptFd((int) about[16]);
        try (file) {
            if (!FORMATS.contains(about[4])) {
                Log.w("kite-droid", "a window in a format the desktop does not take: " + about[4]);
                return null;
            }
            Map<Long, Long> known = announced.computeIfAbsent(layer, any -> new HashMap<>());
            long size = (long) width << 32 | height;
            if (!known.containsKey(buffer)) {
                dropOthers(layer, known, size);
                announce(file.getFileDescriptor());
                known.put(buffer, size);
            }
            Rect room = ATTRIBUTES.get(root).surfaceInsets;
            int dim = (window.flags() & WindowManager.LayoutParams.FLAG_DIM_BEHIND) != 0
                    ? Math.round(255 * window.dim())
                    : 0;
            return new JSONObject()
                    .put("layer", layer)
                    .put("buf", buffer)
                    .put("x", window.frame().left - room.left)
                    .put("y", window.frame().top - room.top)
                    .put("w", width)
                    .put("h", height)
                    .put("dim", dim);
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

    /** With the fences of the pictures that the chip may still be drawing. */
    private void sendPresent(JSONArray layers, List<Integer> fences) {
        List<ParcelFileDescriptor> held = fences.stream().map(ParcelFileDescriptor::adoptFd).toList();
        FileDescriptor[] files = held.stream()
                .limit(FENCES_AT_MOST)
                .map(ParcelFileDescriptor::getFileDescriptor)
                .toArray(FileDescriptor[]::new);
        link.send(Message.event("present")
                .with("layers", layers)
                .with("seq", ++sequence)
                .with("fences", files.length)
                .carrying(files));
        for (ParcelFileDescriptor file : held) {
            try {
                file.close();
            } catch (IOException error) {
                throw new IllegalStateException("cannot close a fence", error);
            }
        }
    }

    private void painted() {
        expecting = false;
        main.removeCallbacks(unseen);
        if (hidden) {
            seen(true);
        }
        FrameClock.frame();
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
    }

    /** The buffer may be drawn into again. Its layer may be gone by now. */
    private void released(JSONObject event) {
        long layer = event.optLong("layer");
        // Every window, not only those shown: a hidden one gets its older buffers back too.
        for (ViewRootImpl root : ROOTS.get(WindowManagerGlobal.getInstance())) {
            long at = Layers.layer(root);
            if (at != 0 && Layers.number(at) == layer) {
                Layers.released(at, event.optLong("buf"));
                return;
            }
        }
    }

    private void configured(JSONObject event) {
        screens.resize(event.optInt("w"), event.optInt("h"), event.optInt("density"));
        windows.active(event.optBoolean("focused"));
    }
}
