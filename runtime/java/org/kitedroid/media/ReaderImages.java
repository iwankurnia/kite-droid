package org.kitedroid.media;

import android.hardware.HardwareBuffer;
import android.media.Image;
import java.lang.reflect.Array;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.LongBuffer;
import org.kitedroid.Hidden;

/** The native methods of ImageReader's pictures, whose class is private: each is an Object here. */
public final class ReaderImages {
    private static final Hidden.Type IMAGE = Hidden.type("android.media.ImageReader$SurfaceImage");
    private static final Hidden.Type PLANE =
            Hidden.type("android.media.ImageReader$SurfaceImage$SurfacePlane");
    private static final Hidden.Field<Object, Long> NATIVE = Hidden.field(IMAGE, "mNativeBuffer");
    private static final Hidden.Field<Object, Long> TIME = Hidden.field(IMAGE, "mTimestamp");
    private static final Hidden.Field<Object, Object> PLANES = Hidden.field(IMAGE, "mPlanes");
    private static final Hidden.Constructor<Object> NEW_PLANE =
            Hidden.constructor(PLANE, IMAGE.get(), int.class, int.class, ByteBuffer.class);

    private static final int NO_FENCE = -1;

    private ReaderImages() {}

    /**
     * What the image needs, all at once. Android makes the planes when they are first asked for, by a native
     * method whose result has a private class: ours cannot have its shape.
     */
    static void fill(Image image, LongBuffer words, int planes) {
        NATIVE.set(image, words.get(0));
        TIME.set(image, words.get(1));
        if (planes == 0) {
            return;
        }
        Object all = Array.newInstance(PLANE.get(), planes);
        for (int i = 0; i < planes; i++) {
            int at = 2 + 4 * i;
            ByteBuffer bytes = words.get(at) == 0
                    ? ByteBuffer.allocateDirect(0)
                    : ImageReaders.nativeView(words.get(at), words.get(at + 1));
            Array.set(all, i, NEW_PLANE.call(image, (int) words.get(at + 2), (int) words.get(at + 3),
                    bytes.order(ByteOrder.nativeOrder())));
        }
        PLANES.set(image, all);
    }

    /** The native picture, which the image no longer has. */
    static long take(Image image) {
        long held = NATIVE.get(image);
        NATIVE.set(image, 0L);
        return held;
    }

    public static int nativeGetWidth(Object self) {
        return ImageReaders.nativeWidth(NATIVE.get(self));
    }

    public static int nativeGetHeight(Object self) {
        return ImageReaders.nativeHeight(NATIVE.get(self));
    }

    public static int nativeGetFormat(Object self, int readers) {
        return readers;
    }

    public static int nativeGetFenceFd(Object self) {
        return NO_FENCE;
    }

    public static HardwareBuffer nativeGetHardwareBuffer(Object self) {
        return ImageReaders.nativeBuffer(NATIVE.get(self));
    }
}
