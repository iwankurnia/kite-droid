package org.kitedroid.start;

import java.io.PrintWriter;
import java.io.StringWriter;

/**
 * What is said of an error that nothing caught, before the app ends. The desktop's side reads it from what
 * the box printed, after the mark, and believes nothing in it. Native crashes: runtime/native/crash.c.
 */
public final class Crash {
    public static final String MARK = "KD-CRASH ";
    /** The exit code of an app that an uncaught error ended. */
    public static final int CRASHED = 8;
    /** The desktop's side keeps no more of what was printed. */
    private static final int AT_MOST = 8000;

    private Crash() {}

    public static void install() {
        Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
            try {
                StringWriter words = new StringWriter();
                error.printStackTrace(new PrintWriter(words));
                String trace = words.toString();
                System.err.println("\n" + MARK + "java\nthread " + thread.getName() + "\n"
                        + trace.substring(0, Math.min(trace.length(), AT_MOST)));
                System.err.flush();
            } finally {
                // Also when there is no memory left to say anything.
                Runtime.getRuntime().halt(CRASHED);
            }
        });
    }
}
