package org.kitedroid.player;

import android.app.Activity;
import android.media.MediaPlayer;
import android.os.Bundle;
import android.util.Log;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import java.io.File;

/**
 * Plays the made-up film with MediaPlayer into a SurfaceView, as an app does: the length and size after
 * prepare, then the picture and the sound until the end (M5.4, docs/media.md). The film is in the app's own
 * folder; the test copies it in. An extra "film" in the intent names another one.
 */
public class MainActivity extends Activity {
    private static final String TAG = "player";
    private static final File FILMS = new File("/data/user/0/org.kitedroid.player/films");

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        String name = getIntent() != null && getIntent().getStringExtra("film") != null
                ? getIntent().getStringExtra("film") : "flash.mp4";
        System.setProperty("kd.player.tell", "1");
        SurfaceView view = new SurfaceView(this);
        setContentView(view);
        view.getHolder().addCallback(new SurfaceHolder.Callback() {
            @Override
            public void surfaceCreated(SurfaceHolder holder) {
                new Thread(() -> play(holder.getSurface(), name), "player").start();
            }

            @Override
            public void surfaceChanged(SurfaceHolder holder, int format, int w, int h) {}

            @Override
            public void surfaceDestroyed(SurfaceHolder holder) {}
        });
    }

    private void play(Surface surface, String name) {
        try {
            MediaPlayer p = new MediaPlayer();
            p.setDataSource(new File(FILMS, name).getPath());
            p.setSurface(surface);
            boolean[] over = {false};
            p.setOnCompletionListener(m -> {
                over[0] = true;
                Log.i(TAG, "complete");
            });
            p.setOnErrorListener((m, what, extra) -> {
                Log.i(TAG, "error " + what + " " + extra);
                return true;
            });
            p.prepare();
            Log.i(TAG, "prepared " + p.getDuration() + " " + p.getVideoWidth() + "x" + p.getVideoHeight());
            p.start();
            Log.i(TAG, "started");
            long end = System.nanoTime() + 15000000000L;
            while (p.isPlaying() && System.nanoTime() < end) {
                Thread.sleep(10);
            }
            Log.i(TAG, "ended at " + p.getCurrentPosition());
            long wait = System.nanoTime() + 2000000000L;
            while (!over[0] && System.nanoTime() < wait) {
                Thread.sleep(10);
            }
            p.release();
            Log.i(TAG, "done");
        } catch (Throwable error) {
            Log.i(TAG, "failed: " + error, error);
            Log.i(TAG, "done");
        }
    }
}
