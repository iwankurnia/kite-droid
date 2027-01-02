package org.kitedroid.arm;

import android.app.Application;
import android.util.Log;

import java.util.concurrent.CountDownLatch;

/** Goes both ways between Java and ARM64 code, on Java's thread and on one that the ARM64 code starts. */
public class ArmApp extends Application {
    private static final CountDownLatch HEARD = new CountDownLatch(1);

    static {
        System.loadLibrary("arm");
    }

    @Override
    public void onCreate() {
        super.onCreate();
        say("processor " + machine());
        say("sum " + sum(new int[] {1, 2, 3, 4, 5}));
        say("mixed " + mixed(1, 2.5f, 3L, 4.25, (short) 5, 6.5f, (byte) 7, 8.0, 9L, 10.5, 11, 12.5f));
        say("through Java " + throughJava(20));
        try {
            refuse();
        } catch (IllegalStateException expected) {
            say("caught " + expected.getMessage());
        }
        callFromAThread();
        try {
            HEARD.await();
        } catch (InterruptedException stopped) {
            Thread.currentThread().interrupt();
        }
        say("done");
    }

    /** ARM64 code calls this. */
    static int twice(int number) {
        return number * 2;
    }

    /** ARM64 code calls this from a thread that Java has not seen before. */
    static void heard(String words) {
        say("heard " + words + " on " + Thread.currentThread().getName());
        HEARD.countDown();
    }

    private static void say(String what) {
        Log.w("arm", what);
    }

    private static native String machine();

    private static native int sum(int[] numbers);

    /** More arguments than there are registers, of every size. */
    private static native double mixed(
            int a, float b, long c, double d, short e, float f,
            byte g, double h, long i, double j, int k, float l);

    private static native int throughJava(int number);

    private static native void refuse();

    private static native void callFromAThread();
}
