package org.kitedroid.nativecalls;

/**
 * Replaces Android's native methods with ours (docs/redirect.md). The table is made at build time by
 * tools/native_calls.py from Android's real classes and our classes; this hands one Android class to it.
 */
public final class Replace {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_redirect.so";

    static {
        System.load(LIBRARY);
    }

    private Replace() {}

    /**
     * Replaces every native method of {@code target} with the function the build-time table has for it.
     * Before the app's own code runs, while there is one thread.
     */
    public static void install(Class<?> target) {
        int error = replace(target);
        if (error != 0) {
            throw new IllegalStateException(
                    "cannot replace the native methods of " + target.getName() + ": " + error);
        }
    }

    /** Android's camera settings no longer look for a phone's camera service. At the same moment. */
    public static void cameraService() {
        if (cameraTags() != 0) {
            throw new IllegalStateException("cannot replace the look for the makers' camera settings");
        }
    }

    private static native int cameraTags();

    private static native int replace(Class<?> target);
}
