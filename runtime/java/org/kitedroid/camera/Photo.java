package org.kitedroid.camera;

import android.graphics.Bitmap;
import java.io.ByteArrayOutputStream;
import java.nio.ByteBuffer;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

/** One photo on its way to a JPEG file: copied at once, compressed while the camera goes on. */
final class Photo {
    /** Two at a time wait at most, for each is its pixels' size; the camera's thread then does it itself. */
    private static final ThreadPoolExecutor WORKER = new ThreadPoolExecutor(1, 1, 5, TimeUnit.SECONDS,
            new LinkedBlockingQueue<>(2), work -> new Thread(work, "photo"),
            new ThreadPoolExecutor.CallerRunsPolicy());

    static {
        WORKER.allowCoreThreadTimeOut(true);
    }

    private final int width;
    private final int height;
    private final ByteBuffer pixels;

    private Photo(int width, int height) {
        this.width = width;
        this.height = height;
        pixels = ByteBuffer.allocateDirect(width * height * 4);
    }

    /**
     * Copies it. {@code turn} is clockwise, and the file's pixels are turned: then every program shows it
     * upright, also those that do not read what the file says about it. Null if it could not be copied.
     */
    static Photo of(Picture picture, Framing framing, int width, int height, int turn) {
        boolean lying = Math.floorMod(turn, 180) != 0;
        Photo photo = lying ? new Photo(height, width) : new Photo(width, height);
        Framing part = framing.fitted(picture.width(), picture.height(), width, height).turned(turn, false);
        int problem = Pictures.nativeCopy(
                picture.handle(), part.words(), photo.pixels, photo.width, photo.height, 1);
        return problem == 0 ? photo : null;
    }

    static void later(Runnable work) {
        WORKER.execute(work);
    }

    byte[] file(int quality) {
        Bitmap bitmap = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        bitmap.copyPixelsFromBuffer(pixels);
        ByteArrayOutputStream file = new ByteArrayOutputStream(width * height / 4);
        bitmap.compress(Bitmap.CompressFormat.JPEG, Math.max(1, Math.min(100, quality)), file);
        bitmap.recycle();
        return file.toByteArray();
    }
}
