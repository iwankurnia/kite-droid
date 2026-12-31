package org.kitedroid.window;

import android.graphics.BLASTBufferQueue;
import android.graphics.Bitmap;
import android.graphics.HardwareRenderer;
import android.view.ViewRootImpl;
import java.nio.ByteBuffer;
import org.kitedroid.Hidden;

/**
 * What the windows draw into, in place of Android's queues to SurfaceFlinger. The native side is
 * runtime/native/layers.c.
 */
public final class Layers {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_graphics.so";
    private static final Hidden.Field<ViewRootImpl, BLASTBufferQueue> QUEUE =
            Hidden.field(ViewRootImpl.class, "mBlastBufferQueue");

    private static final Hidden.Method<HardwareRenderer, Void> OWN_CLOCK =
            Hidden.method(HardwareRenderer.class, "nSetIsolatedProcess", boolean.class);

    private Layers() {}

    /**
     * Puts ours in place. Before the first window.
     *
     * @return whether a graphics chip can draw; otherwise the processor does
     */
    public static boolean install() {
        System.load(LIBRARY);
        int error = replace(BLASTBufferQueue.class, HardwareRenderer.class);
        if (error != 0) {
            throw new IllegalStateException("Android's window queue did not take our methods: " + error);
        }
        // T17: the render thread would ask SurfaceFlinger for its frames. Told that it cannot reach the
        // system, it uses a timer, which runs only while an animation of its own wants the next frame. The
        // Java side is not told: it would leave out what it knows of the screen.
        OWN_CLOCK.call(null, true);
        return hasChip();
    }

    /** What the window last drew, or null if it has not drawn. On the main thread. */
    static Bitmap picture(ViewRootImpl root) {
        BLASTBufferQueue queue = QUEUE.get(root);
        long size = queue == null ? 0 : size(queue.mNativeObject);
        if (size == 0) {
            return null;
        }
        int width = (int) (size >> 32);
        int height = (int) size;
        ByteBuffer pixels = ByteBuffer.allocateDirect(4 * width * height);
        if (!read(queue.mNativeObject, pixels)) {
            return null;
        }
        Bitmap picture = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        picture.copyPixelsFromBuffer(pixels);
        return picture;
    }

    private static native int replace(Class<BLASTBufferQueue> queue, Class<HardwareRenderer> renderer);

    private static native boolean hasChip();

    private static native long size(long layer);

    private static native boolean read(long layer, ByteBuffer into);
}
