package org.kitedroid.media;

import android.media.Image;
import android.media.ImageReader;
import android.view.Surface;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.LongBuffer;
import org.kitedroid.Hidden;

/**
 * ImageReader's native methods, on the NDK's image reader (runtime/native/image_reader.c). ImageReader holds
 * its own lock in each of them but {@code nativeClassInit}. Its pictures' own are in {@link ReaderImages}.
 */
public final class ImageReaders {
    private static final int MOST_PLANES = 3;
    private static final int WORDS = 2 + 4 * MOST_PLANES;
    private static final int SUCCESS = 0;
    /** The other bits of HardwareBuffer.USAGE_CPU_READ_OFTEN say so too. */
    private static final long READ_BY_PROCESSOR = 0xf;

    private static final Hidden.Field<ImageReader, Long> CONTEXT =
            Hidden.field(ImageReader.class, "mNativeContext");
    private static final Hidden.Field<ImageReader, Integer> PLANES =
            Hidden.field(ImageReader.class, "mNumPlanes");
    private static final Hidden.Field<ImageReader, Long> USAGE = Hidden.field(ImageReader.class, "mUsage");
    private static final Hidden.Method<ImageReader, Void> POST =
            Hidden.method(ImageReader.class, "postEventFromNative", Object.class);

    static {
        System.load(System.getenv("KD_NATIVE") + "/libkd_image_reader.so");
        if (nativeFind() != 0) {
            throw new IllegalStateException("Android's library lacks a part of its image reader");
        }
    }

    private ImageReaders() {}

    public static void nativeInit(Object self, Object weak, int width, int height, int most, long usage,
            int format, int colours) {
        long reader = nativeOpen(weak, width, height, most, usage, format, colours);
        if (reader == 0) {
            throw new IllegalArgumentException("no image reader of " + width + " x " + height + ", format "
                    + format + ", " + most + " images");
        }
        CONTEXT.set((ImageReader) self, reader);
    }

    public static void nativeClose(Object self) {
        ImageReader reader = (ImageReader) self;
        long handle = CONTEXT.get(reader);
        if (handle != 0) {
            CONTEXT.set(reader, 0L);
            nativeShut(handle);
        }
    }

    public static Surface nativeGetSurface(Object self) {
        return nativeSurface(handle((ImageReader) self));
    }

    public static void nativeReleaseImage(Object self, Image image) {
        long picture = ReaderImages.take(image);
        if (picture != 0) {
            nativeRelease(CONTEXT.get((ImageReader) self), picture);
        }
    }

    public static int nativeImageSetup(Object self, Image image) {
        ImageReader reader = (ImageReader) self;
        int planes = (USAGE.get(reader) & READ_BY_PROCESSOR) == 0
                ? 0
                : Math.min(PLANES.get(reader), MOST_PLANES);
        LongBuffer words =
                ByteBuffer.allocateDirect(WORDS * Long.BYTES).order(ByteOrder.nativeOrder()).asLongBuffer();
        int got = nativeAcquire(handle(reader), planes, words);
        if (got == SUCCESS) {
            ReaderImages.fill(image, words, planes);
        }
        return got;
    }

    /** From the reader's own thread: a picture has come. */
    static void arrived(Object weak) {
        POST.call(null, weak);
    }

    private static long handle(ImageReader reader) {
        long handle = CONTEXT.get(reader);
        if (handle == 0) {
            throw new IllegalStateException("the image reader is closed");
        }
        return handle;
    }

    private static native int nativeFind();

    private static native long nativeOpen(
            Object weak, int width, int height, int most, long usage, int format, int colours);

    private static native void nativeShut(long reader);

    private static native Surface nativeSurface(long reader);

    private static native int nativeAcquire(long reader, int planes, LongBuffer into);

    static native int nativeWidth(long image);

    static native int nativeHeight(long image);

    static native ByteBuffer nativeView(long address, long size);

    private static native void nativeRelease(long reader, long image);

    static native android.hardware.HardwareBuffer nativeBuffer(long image);
}
