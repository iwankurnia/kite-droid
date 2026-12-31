package org.kitedroid.surfaces;

import android.animation.ObjectAnimator;
import android.app.Activity;
import android.app.NativeActivity;
import android.content.Intent;
import android.graphics.Color;
import android.graphics.PixelFormat;
import android.graphics.SurfaceTexture;
import android.opengl.GLES20;
import android.opengl.GLSurfaceView;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.Surface;
import android.view.SurfaceView;
import android.view.TextureView;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import javax.microedition.khronos.egl.EGLConfig;
import javax.microedition.khronos.opengles.GL10;

/**
 * One pane for each way to draw by oneself. Each logs where it is, and the test looks for its colour there.
 */
public final class MainActivity extends Activity {
    private static final int BACKGROUND = Color.rgb(0, 96, 96);
    private static final int FRAME = Color.rgb(0, 128, 255);

    static {
        System.loadLibrary("surfaces");
    }

    /** Yellow, with a red bar, in 64 x 64 pixels of 16 bits (native/surfaces.c). */
    static native void drawNatively(Surface surface, int step);

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        LinearLayout rows = new LinearLayout(this);
        rows.setOrientation(LinearLayout.VERTICAL);
        rows.setBackgroundColor(BACKGROUND);
        rows.setPadding(dp(4), dp(4), dp(4), dp(4));
        rows.addView(row(canvas(), chip()), share(1));
        rows.addView(row(texture(), natively()), share(1));
        rows.addView(scrolling(), share(1));
        setContentView(rows);
        tell(rows, "all");
    }

    private int dp(int size) {
        return Math.round(size * getResources().getDisplayMetrics().density);
    }

    private static LinearLayout.LayoutParams share(float weight) {
        return new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, weight);
    }

    private LinearLayout row(View... panes) {
        LinearLayout row = new LinearLayout(this);
        for (View pane : panes) {
            LinearLayout.LayoutParams place =
                    new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 1);
            place.setMargins(dp(4), dp(4), dp(4), dp(4));
            row.addView(pane, place);
        }
        return row;
    }

    /** Where it is in the window, whenever that changes. */
    private static void tell(View view, String name) {
        view.addOnLayoutChangeListener((v, l, t, r, b, ol, ot, or, ob) -> view.post(() -> {
            int[] at = new int[2];
            view.getLocationInWindow(at);
            Log.i("surfaces", "pane " + name + ": " + at[0] + " " + at[1] + " " + view.getWidth() + " "
                    + view.getHeight());
        }));
    }

    private View canvas() {
        SurfaceView view = new SurfaceView(this);
        view.getHolder().addCallback(
                new Drawing(Drawing.colours(Color.rgb(224, 32, 32), Color.rgb(96, 0, 0))));
        tell(view, "canvas");
        // An ordinary view over it. It opens the native screen.
        View over = new View(this);
        over.setBackgroundColor(Color.rgb(80, 80, 80));
        over.setOnClickListener(any -> startActivity(new Intent(this, NativeActivity.class)));
        tell(over, "over");
        FrameLayout both = new FrameLayout(this);
        both.addView(view);
        both.addView(over, new FrameLayout.LayoutParams(dp(24), dp(24), Gravity.CENTER));
        return both;
    }

    private View chip() {
        GLSurfaceView view = new GLSurfaceView(this);
        view.setEGLContextClientVersion(2);
        view.setRenderer(new GLSurfaceView.Renderer() {
            private int width;
            private int height;
            private int step;

            @Override
            public void onSurfaceCreated(GL10 unused, EGLConfig config) {}

            @Override
            public void onSurfaceChanged(GL10 unused, int width, int height) {
                this.width = width;
                this.height = height;
            }

            @Override
            public void onDrawFrame(GL10 unused) {
                GLES20.glDisable(GLES20.GL_SCISSOR_TEST);
                GLES20.glClearColor(32 / 255f, 192 / 255f, 32 / 255f, 1);
                GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT);
                GLES20.glEnable(GLES20.GL_SCISSOR_TEST);
                // The lower half only: a picture that is upside down is seen.
                GLES20.glScissor(width * 7 / 8 * (step++ % 120) / 120, 0, width / 8, height / 2);
                GLES20.glClearColor(0, 96 / 255f, 0, 1);
                GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT);
                if (step % 60 == 0) {
                    Log.i("surfaces", "chip has drawn " + step);
                }
            }
        });
        tell(view, "chip");
        return view;
    }

    private View texture() {
        TextureView view = new TextureView(this);
        Drawing drawing = new Drawing(Drawing.colours(Color.rgb(32, 64, 224), Color.rgb(0, 0, 96)));
        view.setSurfaceTextureListener(new TextureView.SurfaceTextureListener() {
            @Override
            public void onSurfaceTextureAvailable(SurfaceTexture texture, int width, int height) {
                drawing.start(new Surface(texture));
            }

            @Override
            public void onSurfaceTextureSizeChanged(SurfaceTexture texture, int width, int height) {}

            @Override
            public boolean onSurfaceTextureDestroyed(SurfaceTexture texture) {
                drawing.stop();
                return true;
            }

            @Override
            public void onSurfaceTextureUpdated(SurfaceTexture texture) {}
        });
        tell(view, "texture");
        return view;
    }

    private View natively() {
        SurfaceView view = new SurfaceView(this);
        view.getHolder().addCallback(new Drawing(MainActivity::drawNatively));
        tell(view, "native");
        return view;
    }

    /** Two framed surfaces that never stand still, one under the window and one over it. */
    @SuppressWarnings("deprecation") // Every app there is orders its surface so.
    private View scrolling() {
        SurfaceView under = new SurfaceView(this);
        under.getHolder().addCallback(
                new Drawing(Drawing.colours(Color.rgb(192, 32, 192), Color.rgb(96, 0, 96))));
        SurfaceView over = new SurfaceView(this);
        over.setZOrderOnTop(true);
        over.getHolder().setFormat(PixelFormat.TRANSLUCENT);
        // The bar moves over nothing: what is behind is seen beside it.
        over.getHolder().addCallback(
                new Drawing(Drawing.colours(Color.TRANSPARENT, Color.rgb(240, 128, 64))));
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        for (View view : new View[] {under, over}) {
            FrameLayout frame = new FrameLayout(this);
            frame.setBackgroundColor(FRAME);
            frame.setPadding(dp(8), dp(8), dp(8), dp(8));
            FrameLayout behind = new FrameLayout(this);
            behind.setBackgroundColor(Color.rgb(160, 160, 160));
            behind.addView(view);
            frame.addView(behind);
            LinearLayout.LayoutParams place =
                    new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(80));
            place.setMargins(0, dp(60), 0, dp(60));
            content.addView(frame, place);
        }
        ScrollView scroll = new ScrollView(this);
        scroll.setVerticalScrollBarEnabled(false);
        scroll.addView(content);
        ObjectAnimator move = ObjectAnimator.ofInt(scroll, "scrollY", 0, dp(200));
        move.setDuration(1500);
        move.setRepeatCount(ObjectAnimator.INFINITE);
        move.setRepeatMode(ObjectAnimator.REVERSE);
        move.start();
        tell(scroll, "scrolling");
        return scroll;
    }
}
