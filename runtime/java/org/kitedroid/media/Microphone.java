package org.kitedroid.media;

import java.io.IOException;
import java.nio.ByteBuffer;

/**
 * One recording on the app's sound connection: frames out of memory that the desktop's side writes
 * (docs/sound.md). Until the person allows the microphone, and while the app may not hear it, they are
 * silence; the app cannot tell.
 */
final class Microphone implements AutoCloseable {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_audio.so";
    // The desktop's side records ahead this far: an app that reads later loses what is newest.
    private static final int AHEAD_MS = 500;

    static {
        System.load(LIBRARY);
    }

    private long stream;

    private Microphone(long stream) {
        this.stream = stream;
    }

    /** Null if there is no sound here. `format` is Android's encoding; `talk` is for calls. */
    static Microphone open(int rate, int channels, int format, int frames, boolean talk) {
        int room = Math.min(Math.max(frames, rate * AHEAD_MS / 1000), 1 << 19);
        try {
            long made = nativeOpen(Media.connection(), rate, channels, format, room, talk);
            return made == 0 ? null : new Microphone(made);
        } catch (IOException error) {
            return null;
        }
    }

    synchronized void start() {
        nativeRun(stream, true);
    }

    synchronized void stop() {
        nativeRun(stream, false);
    }

    /** Frames read into the direct buffer from its start, or -1. With `wait`, all that was asked for. */
    int read(ByteBuffer into, int frames, boolean wait) {
        // Not locked over the wait: stop() from another thread ends it.
        return nativeRead(stream, into, frames, wait);
    }

    @Override
    public synchronized void close() {
        long was = stream;
        stream = 0;
        nativeClose(was);
    }

    private static native long nativeOpen(int connection, int rate, int channels, int format, int frames,
            boolean talk);

    private static native int nativeRead(long stream, ByteBuffer into, int frames, boolean wait);

    private static native void nativeRun(long stream, boolean run);

    private static native void nativeClose(long stream);
}
