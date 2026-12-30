package org.kitedroid.start;

/** The package could be read, but its app did not get through its start. */
public final class StartFailed extends Exception {
    private static final long serialVersionUID = 1;

    StartFailed(String stage, Throwable cause) {
        super("the app stopped at the stage '" + stage + "': " + innermost(cause), cause);
    }

    /** Android wraps what went wrong in several others; the first one says it. */
    private static String innermost(Throwable error) {
        Throwable first = error;
        while (first.getCause() != null) {
            first = first.getCause();
        }
        return first.toString().replaceAll("\\s+", " ");
    }
}
