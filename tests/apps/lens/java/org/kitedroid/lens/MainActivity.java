package org.kitedroid.lens;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.ViewGroup.LayoutParams;
import android.widget.FrameLayout;
import java.io.IOException;
import java.nio.file.Files;

/** Shows what the camera films and does what its plan says. Lines begin "lens". */
public class MainActivity extends Activity implements SurfaceHolder.Callback {
    /** What the picture is drawn in, whatever the window's size. */
    static final int WIDTH = 1280;
    static final int HEIGHT = 720;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        SurfaceView view = new SurfaceView(this);
        view.getHolder().setFixedSize(WIDTH, HEIGHT);
        view.getHolder().addCallback(this);
        FrameLayout page = new FrameLayout(this);
        page.addView(view, new FrameLayout.LayoutParams(LayoutParams.MATCH_PARENT,
                LayoutParams.MATCH_PARENT));
        setContentView(page);
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        try {
            String plan = Files.readString(getDataDir().toPath().resolve("plan")).strip();
            if (plan.startsWith("old")) {
                new OldWay(this, holder).start(plan);
            } else {
                new NewWay(this, holder.getSurface()).start(plan);
            }
        } catch (IOException | RuntimeException | android.hardware.camera2.CameraAccessException error) {
            say("failed: " + error);
            Log.e("lens", "trace", error);
        }
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {}

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {}

    static void say(String words) {
        Log.i("lens", "lens " + words);
    }
}
