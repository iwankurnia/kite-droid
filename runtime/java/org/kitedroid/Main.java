package org.kitedroid;

import android.app.ActivityThread;
import android.os.Build;
import android.os.ServiceManager;

/** The first class of ours that runs inside Android's runtime. */
public final class Main {
    private Main() {}

    /**
     * Says that Android's hidden classes are there. Nothing here asks a system service for anything:
     * until there are stand-ins, nobody would answer.
     */
    public static void main(String[] args) {
        System.out.println("kite-droid on Android " + Build.VERSION.RELEASE + ": "
                + ActivityThread.class.getSimpleName() + " and " + ServiceManager.class.getSimpleName()
                + (ActivityThread.currentActivityThread() == null ? " are there" : ", an app is bound"));
    }
}
