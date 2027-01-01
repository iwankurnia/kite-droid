package org.kitedroid.media;

import android.view.Surface;
import java.nio.ByteBuffer;

/**
 * One encoder of ours: the desktop's libkd_media.so through runtime/native/encode.c (docs/media.md, M5.6).
 * Sound is Opus or AAC; pictures are H.264 or HEVC on the graphics chip, from a surface without a copy.
 */
final class Encoder {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_encode.so";

    /** The most one encoded packet can be: Android's encoders hand out buffers this big. */
    static final int MAX_PACKET = 2 * 1024 * 1024;

    static {
        System.load(LIBRARY);
    }

    long handle;
    final int width;
    final int height;
    private Surface surface;

    private Encoder(long handle, int width, int height) {
        this.handle = handle;
        this.width = width;
        this.height = height;
    }

    static Encoder openAudio(String mime, int rate, int channels, long bitrate) {
        long[] opts = {rate, channels, bitrate, 0, 0, 0, 0};
        return open(mime, opts, 0, 0);
    }

    static Encoder openVideo(String mime, int width, int height, long bitrate, int fps, boolean chip,
            int gop, int profile) {
        long[] opts = {width, height, bitrate, fps, chip ? 1 : 0, gop, profile};
        return open(mime, opts, width, height);
    }

    private static Encoder open(String mime, long[] opts, int width, int height) {
        long h = nativeOpen(mime, opts);
        if (h == 0) {
            throw new IllegalStateException("no encoder for " + mime + ": " + nativeProblem());
        }
        return new Encoder(h, width, height);
    }

    boolean isOpen() {
        return handle != 0;
    }

    int start() {
        return nativeStart(handle);
    }

    int send(ByteBuffer data, int offset, int size, long pts, boolean end) {
        return nativeSend(handle, data, offset, size, pts, end ? 1 : 0);
    }

    int send(ByteBuffer data, int size, long pts, boolean end) {
        return nativeSend(handle, data, 0, size, pts, end ? 1 : 0);
    }

    int end() {
        return nativeSend(handle, null, 0, 0, 0, 1);
    }

    int get(ByteBuffer info, int index, int room) {
        return nativeGet(handle, info, index, room);
    }

    byte[] extra() {
        ByteBuffer out = ByteBuffer.allocateDirect(4096);
        int n = nativeExtra(handle, out);
        if (n <= 0) {
            return new byte[0];
        }
        byte[] bytes = new byte[Math.min(n, 4096)];
        out.position(0);
        out.get(bytes);
        return bytes;
    }

    Surface inputSurface() {
        if (surface == null) {
            surface = nativeInputSurface(handle, width, height);
        }
        return surface;
    }

    ByteBuffer input(int index, int size) {
        return nativeInput(handle, index, size);
    }

    ByteBuffer output(int index, int size) {
        return nativeOutput(handle, index, size);
    }

    void close() {
        if (handle != 0) {
            nativeClose(handle);
            handle = 0;
        }
        surface = null;
    }

    static int chip(String mime) {
        return nativeChip(mime);
    }

    static String[] encoders() {
        ByteBuffer out = ByteBuffer.allocateDirect(256);
        int n = nativeEncoders(out);
        if (n <= 0) {
            return new String[0];
        }
        byte[] bytes = new byte[Math.min(n, 256)];
        out.position(0);
        out.get(bytes);
        return new String(bytes).trim().split("\\s+");
    }

    static native long nativeOpen(String mime, long[] opts);

    static native void nativeClose(long h);

    static native int nativeStart(long h);

    static native int nativeSend(long h, ByteBuffer data, int offset, int size, long pts, int end);

    static native int nativeGet(long h, ByteBuffer info, int index, int room);

    static native int nativeExtra(long h, ByteBuffer out);

    static native Surface nativeInputSurface(long h, int width, int height);

    static native ByteBuffer nativeInput(long h, int index, int size);

    static native ByteBuffer nativeOutput(long h, int index, int size);

    static native int nativeChip(String mime);

    static native int nativeEncoders(ByteBuffer out);

    static native String nativeProblem();
}
