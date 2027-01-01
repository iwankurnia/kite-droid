package org.kitedroid.media;

import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.ByteBuffer;
import org.kitedroid.Hidden;

/**
 * MediaMuxer's native methods: the desktop's libkd_media.so through runtime/native/encode.c (docs/media.md,
 * M5.6). FFmpeg's muxers write MP4, WebM, 3GPP and OGG.
 */
public final class Muxer {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_encode.so";

    static {
        System.load(LIBRARY);
    }

    private static final Hidden.Method<FileDescriptor, Integer> FD_INT = Hidden.method(
            FileDescriptor.class, "getInt$");

    private Muxer() {}

    private static byte[] bytes(Object value) {
        if (!(value instanceof ByteBuffer b)) {
            return null;
        }
        ByteBuffer d = b.duplicate();
        byte[] out = new byte[d.remaining()];
        d.get(out);
        return out;
    }

    private static int num(Object value, int fallback) {
        return value instanceof Number n ? n.intValue() : fallback;
    }

    // ---- Android's native methods ----

    public static long nativeSetup(Object self, FileDescriptor fd, int format) throws IOException {
        int raw = FD_INT.call(fd);
        long h = nativeMuxOpen(raw, format);
        if (h == 0) {
            throw new IOException("no muxer: " + nativeMuxProblem());
        }
        return h;
    }

    public static void nativeRelease(Object self, long h) {
        if (h != 0) {
            nativeMuxClose(h);
        }
    }

    public static void nativeStart(Object self, long h) {
        if (nativeMuxStart(h) != 0) {
            throw new IllegalStateException("the muxer would not start: " + nativeMuxProblem());
        }
    }

    public static void nativeStop(Object self, long h) {
        if (nativeMuxStop(h) != 0) {
            throw new IllegalStateException("the muxer would not stop: " + nativeMuxProblem());
        }
    }

    public static int nativeAddTrack(Object self, long h, String[] keys, Object[] values) {
        String mime = null;
        int width = 0;
        int height = 0;
        int rate = 0;
        int channels = 0;
        long bitrate = 0;
        byte[] csd0 = null;
        byte[] csd1 = null;
        for (int i = 0; i < keys.length; i++) {
            switch (keys[i]) {
                case "mime" -> mime = values[i] instanceof String s ? s : null;
                case "width" -> width = num(values[i], 0);
                case "height" -> height = num(values[i], 0);
                case "sample-rate" -> rate = num(values[i], 0);
                case "channel-count" -> channels = num(values[i], 0);
                case "bit-rate" -> bitrate = values[i] instanceof Number n ? n.longValue() : 0;
                case "csd-0" -> csd0 = bytes(values[i]);
                case "csd-1" -> csd1 = bytes(values[i]);
                default -> {}
            }
        }
        if (mime == null) {
            throw new IllegalArgumentException("the track has no mime type");
        }
        int extraSize = (csd0 == null ? 0 : csd0.length) + (csd1 == null ? 0 : csd1.length);
        byte[] extra = new byte[extraSize];
        int at = 0;
        if (csd0 != null) {
            System.arraycopy(csd0, 0, extra, at, csd0.length);
            at += csd0.length;
        }
        if (csd1 != null) {
            System.arraycopy(csd1, 0, extra, at, csd1.length);
        }
        boolean video = mime.startsWith("video/");
        long[] opts = {video ? width : rate, video ? height : channels, 0, bitrate};
        int t = nativeMuxTrack(h, mime, opts, extra, extraSize);
        if (t < 0) {
            throw new IllegalArgumentException("no track: " + nativeMuxProblem());
        }
        return t;
    }

    public static void nativeSetOrientationHint(Object self, long h, int degrees) {
        nativeMuxRotate(h, degrees);
    }

    public static void nativeSetLocation(Object self, long h, int latitude, int longitude) {}

    public static void nativeWriteSampleData(Object self, long h, int track, ByteBuffer data, int offset,
            int size, long pts, int flags) {
        if (data == null || !data.isDirect()) {
            throw new IllegalArgumentException("the buffer is not direct");
        }
        if (nativeMuxWrite(h, track, data, offset, size, pts, flags) != 0) {
            throw new IllegalStateException("the muxer would not write: " + nativeMuxProblem());
        }
    }

    // ---- our own native side (runtime/native/encode.c) ----

    static native long nativeMuxOpen(int fd, int format);

    static native void nativeMuxClose(long h);

    static native int nativeMuxTrack(long h, String mime, long[] opts, byte[] extra, int extraSize);

    static native void nativeMuxRotate(long h, int degrees);

    static native int nativeMuxStart(long h);

    static native int nativeMuxWrite(long h, int track, ByteBuffer data, int offset, int size, long pts,
            int flags);

    static native int nativeMuxStop(long h);

    static native String nativeMuxProblem();
}
