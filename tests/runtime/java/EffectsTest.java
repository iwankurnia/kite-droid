package org.kitedroid.media;

import android.media.SoundPool;
import android.media.audiofx.DynamicsProcessing;
import android.media.audiofx.Equalizer;
import android.os.Handler;
import android.os.HandlerThread;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Effects are accepted and remember whether they are on (T31). AudioEffect and SoundPool load a library of
 * their own as they are first used, which puts Android's methods back over ours unless the class was made
 * ready before (T192).
 */
public final class EffectsTest {
    static {
        Media.install();
    }

    public void testAnEffectIsAcceptedAndRemembersWhetherItIsOn() {
        DynamicsProcessing dynamics = new DynamicsProcessing(0);
        assert !dynamics.getEnabled();
        dynamics.setEnabled(true);
        assert dynamics.getEnabled();
        dynamics.release();
        Equalizer equaliser = new Equalizer(0, 0);
        equaliser.setEnabled(true);
        assert equaliser.getEnabled();
        equaliser.release();
    }

    public void testASoundPoolSaysWhenASoundIsLoaded() throws Exception {
        String films = System.getenv("KD_FILMS");
        String sound = (films != null ? films : "/src/build/films") + "/sound.wav";
        // The listener is called on the thread that set it, so that thread has to be one with a loop.
        HandlerThread thread = new HandlerThread("pool");
        thread.start();
        CountDownLatch loaded = new CountDownLatch(1);
        int[] status = {-1};
        SoundPool pool = new SoundPool.Builder().build();
        new Handler(thread.getLooper()).post(() -> {
            pool.setOnLoadCompleteListener((from, id, result) -> {
                status[0] = result;
                loaded.countDown();
            });
            pool.load(sound, 1);
        });
        boolean came = loaded.await(5, TimeUnit.SECONDS);
        pool.release();
        thread.quit();
        assert came && status[0] == 0 : came + " " + status[0];
    }
}
