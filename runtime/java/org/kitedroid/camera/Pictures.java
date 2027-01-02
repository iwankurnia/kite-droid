package org.kitedroid.camera;

import android.view.Surface;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.LongBuffer;

/** runtime/native/camera.c: the desktop's side of a camera, and the surfaces that pictures go to. */
final class Pictures {
    /** What to ask of the desktop's side (bridge/view_shared.h). */
    static final int OPEN = 2;
    static final int CLOSE = 3;

    /** What it tells. */
    static final int TOLD_CAMERA = 1;
    static final int TOLD_LIST = 2;
    static final int TOLD_OPEN = 3;
    static final int TOLD_PICTURE = 4;
    static final int TOLD_CLOSED = 5;

    /** What a surface is given. */
    static final int RGB = 1;
    static final int YUV = 2;
    static final int BYTES = 3;

    /** The words of {@link #nativeNext}: ten, then up to 32 sizes of three. */
    static final int WORDS = 106;
    static final int FIRST_MODE = 10;

    static final boolean FOUND;

    static {
        System.load(System.getenv("KD_NATIVE") + "/libkd_camera.so");
        FOUND = nativeFind() == 0;
    }

    private Pictures() {}

    static LongBuffer words() {
        return ByteBuffer.allocateDirect(WORDS * Long.BYTES).order(ByteOrder.nativeOrder()).asLongBuffer();
    }

    private static native int nativeFind();

    /** Takes the file over. */
    static native long nativeConnect(int file);

    static native void nativeClose(long connection);

    /** From any thread. 0, or an errno. */
    static native int nativeAsk(
            long connection, int what, int stream, int camera, int width, int height, int rate);

    /** 1: `into` was filled; 0: nothing waits; -1: the other side has gone. */
    static native int nativeNext(long connection, LongBuffer into);

    static native void nativeFree(long picture);

    /** How many pictures the chip (1) or the processor (0) drew. */
    static native long nativeDrawn(long connection, int chip);

    /** The picture's part `how` into memory: NV12 (0) or RGBA (1). */
    static native int nativeCopy(
            long picture, java.nio.IntBuffer how, ByteBuffer into, int width, int height, int kind);

    static native long nativeTarget(Surface surface, int kind, int width, int height);

    static native int nativeUsage(long target);

    static native int nativeShow(long target, long picture, java.nio.IntBuffer how, long ns);

    static native int nativeBytes(long target, byte[] bytes, int count, int room, long ns);

    static native void nativeLeave(long target);
}
