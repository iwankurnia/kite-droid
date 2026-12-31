package org.kitedroid.window;

import android.graphics.BLASTBufferQueue;
import android.graphics.Bitmap;
import android.graphics.HardwareRenderer;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.view.DisplayEventReceiver;
import android.view.Surface;
import android.view.ViewRootImpl;
import java.io.FileDescriptor;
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

    /** The read end of the pipe that the native side writes its news into. */
    private static FileDescriptor news;

    private Layers() {}

    /**
     * Puts ours in place. Before the first window.
     *
     * @return whether a graphics chip can draw; otherwise the processor does
     */
    public static boolean install() {
        System.load(LIBRARY);
        int writing;
        try {
            FileDescriptor[] pipe = Os.pipe2(OsConstants.O_CLOEXEC | OsConstants.O_NONBLOCK);
            news = pipe[0];
            writing = (int) Hidden.method(FileDescriptor.class, "getInt$").call(pipe[1]);
        } catch (ErrnoException error) {
            throw new IllegalStateException("cannot make a pipe for the windows' news", error);
        }
        int error = replace(BLASTBufferQueue.class, Surface.class, HardwareRenderer.class,
                DisplayEventReceiver.class, writing);
        if (error != 0) {
            throw new IllegalStateException("Android's window queue did not take our methods: " + error);
        }
        // T17: the render thread would ask SurfaceFlinger for its frames. Told that it cannot reach the
        // system, it uses a timer, which runs only while an animation of its own wants the next frame. The
        // Java side is not told: it would leave out what it knows of the screen.
        OWN_CLOCK.call(null, true);
        return hasChip();
    }

    static FileDescriptor news() {
        return news;
    }

    /** The window's layer, or 0. On the main thread. */
    static long layer(ViewRootImpl root) {
        BLASTBufferQueue queue = QUEUE.get(root);
        return queue == null ? 0 : queue.mNativeObject;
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

    private static native int replace(Class<BLASTBufferQueue> queue, Class<Surface> surface,
            Class<HardwareRenderer> renderer, Class<DisplayEventReceiver> receiver, int wake);

    /** What {@code present} is to say of the layer's last picture. See layers.c. */
    static native boolean describe(long layer, long present, long[] into);

    /** From now on whoever draws into it waits until the desktop has been sent each picture. */
    static native void pace(long layer);

    /** Whether nobody sees the windows, so that whoever draws at that pace is to be slow. */
    static native void unseen(boolean now);

    /** The desktop's word that it has finished with a buffer; both by their numbers. */
    static native void released(long number, long buffer, long present);

    /** One fence that passes when both have; it closes the two. */
    static native int merge(int fence, int other);

    private static native boolean hasChip();

    private static native long size(long layer);

    private static native boolean read(long layer, ByteBuffer into);
}
