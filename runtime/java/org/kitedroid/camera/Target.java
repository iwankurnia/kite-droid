package org.kitedroid.camera;

import android.util.Log;
import android.util.Size;
import android.view.Surface;
import java.nio.IntBuffer;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Hidden;

/** A surface that pictures go to. One thread at a time draws into it. */
final class Target {
    private static final String TAG = "kite-droid";
    /** What nativeShow says while the app holds all its pictures: its own doing, and no fault. */
    private static final int NO_ROOM = -3;
    private static final Hidden.Type UTILS = Hidden.type("android.hardware.camera2.utils.SurfaceUtils");
    private static final Hidden.Method<Object, Integer> FORMAT =
            Hidden.method(UTILS, "getSurfaceFormat", Surface.class);
    private static final Hidden.Method<Object, Size> SIZE =
            Hidden.method(UTILS, "getSurfaceSize", Surface.class);
    /** HardwareBuffer.USAGE_CPU_READ_OFTEN and the other bits of its kind. */
    private static final int READ_BY_PROCESSOR = 0xf;
    private static final int READ_BY_ENCODER = 0x10000;

    private static final long PATIENCE_MS = 1000;

    private static final int PIXELS_YUV = 0x23;
    private static final int PIXELS_BLOB = 0x21;

    final int kind;
    final int width;
    final int height;
    /** Seen by the person at once, not kept: a mirror image, as they know themselves. */
    final boolean seen;
    private long handle;
    /** Photos that are still being compressed. */
    private int expected;
    private boolean complained;

    private Target(long handle, int kind, int width, int height) {
        this.handle = handle;
        this.kind = kind;
        this.width = width;
        this.height = height;
        int usage = Pictures.nativeUsage(handle);
        seen = kind == Pictures.RGB && (usage & (READ_BY_PROCESSOR | READ_BY_ENCODER)) == 0;
    }

    /** What pictures this surface takes from this camera. */
    static Size sizeFor(Surface surface, Eye eye) {
        Size own = SIZE.call(null, surface);
        int format = FORMAT.call(null, surface);
        // A window takes any size, and is rarely of one that a camera has. Readers must be given their own.
        return format == PIXELS_YUV || format == PIXELS_BLOB
                ? own
                : eye.nearest(own.getWidth(), own.getHeight());
    }

    /** The surface, or null where something else draws into it or it is gone. */
    static Target open(Surface surface, Size size) {
        int format = FORMAT.call(null, surface);
        int kind = format == PIXELS_BLOB ? Pictures.BYTES
                : format == PIXELS_YUV ? Pictures.YUV : Pictures.RGB;
        long handle = Pictures.nativeTarget(surface, kind, size.getWidth(), size.getHeight());
        return handle == 0 ? null : new Target(handle, kind, size.getWidth(), size.getHeight());
    }

    /** Draws the picture. False if the app still holds all the room there is, or has closed the surface. */
    synchronized boolean show(Picture picture, Framing framing, boolean mirror, int turn) {
        if (handle == 0) {
            return false;
        }
        Framing fitted = framing.turned(turn, mirror && seen)
                .fitted(picture.width(), picture.height(), width, height);
        int problem = Pictures.nativeShow(handle, picture.handle(), fitted.words(), picture.ns());
        if (problem != 0 && problem != NO_ROOM && !complained) {
            complained = true;
            Log.w(TAG, "a picture of " + picture.width() + "x" + picture.height() + " cannot be drawn into "
                    + width + "x" + height + " of kind " + kind + ": " + problem);
        }
        return problem == 0;
    }

    /** Draws all of the picture, with black where its shape is another than the surface's. */
    synchronized boolean showWhole(Picture picture) {
        if (handle == 0) {
            return false;
        }
        // Bit 1 of the last word: nothing cut, black around (media/camera.c).
        IntBuffer words = Framing.ALL.words();
        words.put(5, 2);
        return Pictures.nativeShow(handle, picture.handle(), words, picture.ns()) == 0;
    }

    /** A photo will follow: whoever closes the camera right after taking it still gets it. */
    synchronized void expect() {
        expected++;
    }

    /** A photo's file. */
    synchronized boolean give(byte[] file, long ns) {
        expected--;
        notifyAll();
        // The room a phone's camera asks for: a photo is never larger than its pixels were.
        int room = Math.max(width * height * 3 / 2, file.length + 8);
        return handle != 0 && Pictures.nativeBytes(handle, file, file.length, room, ns) == 0;
    }

    synchronized void leave() {
        long until = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(PATIENCE_MS);
        try {
            long left = PATIENCE_MS;
            while (expected > 0 && left > 0) {
                wait(left);
                left = TimeUnit.NANOSECONDS.toMillis(until - System.nanoTime());
            }
        } catch (InterruptedException error) {
            // Whoever closes is in a hurry: the photo is lost.
            Thread.currentThread().interrupt();
        }
        if (handle != 0) {
            Pictures.nativeLeave(handle);
            handle = 0;
        }
    }
}
