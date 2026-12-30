package org.kitedroid.start;

/** The file is not a package that can be started. The message is one line, fit to show as it is. */
public final class BadPackage extends Exception {
    private static final long serialVersionUID = 1;

    BadPackage(String why) {
        super(why);
    }

    BadPackage(String why, Throwable cause) {
        super(why, cause);
    }
}
