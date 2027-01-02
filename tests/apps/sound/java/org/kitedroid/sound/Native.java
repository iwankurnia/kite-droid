package org.kitedroid.sound;

/** The app's native side (tests/apps/sound/native/soundtest.c): a tone through AAudio and OpenSL ES. */
final class Native {
    private Native() {}

    static native int aaudioTone(int rate, int hz, int seconds);

    static native int openslTone(int rate, int hz, int seconds);

    /** Fills the samples from the microphone through AAudio; the frames it got. */
    static native int aaudioRecord(short[] into);
}
