package org.kitedroid.surfaces;

import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.Surface;
import android.view.SurfaceHolder;

/** A thread that draws into a surface as fast as it is let: a colour, and a bar that moves across it. */
final class Drawing implements SurfaceHolder.Callback {
    /** Draws one picture; `step` counts them. */
    interface Painter {
        void paint(Surface surface, int step);
    }

    private final Painter painter;
    private Thread thread;

    Drawing(Painter painter) {
        this.painter = painter;
    }

    static Painter colours(int colour, int bar) {
        return (surface, step) -> {
            Canvas canvas = surface.lockCanvas(null);
            paint(canvas, colour, bar, step);
            surface.unlockCanvasAndPost(canvas);
        };
    }

    /** The bar is an eighth of the width, and goes across in 120 pictures. */
    static void paint(Canvas canvas, int colour, int bar, int step) {
        canvas.drawColor(colour, android.graphics.PorterDuff.Mode.SRC);
        Paint paint = new Paint();
        paint.setColor(bar);
        float left = canvas.getWidth() * (step % 120) / 120f * 7 / 8;
        canvas.drawRect(left, 0, left + canvas.getWidth() / 8f, canvas.getHeight(), paint);
    }

    void start(Surface surface) {
        thread = new Thread(() -> {
            for (int step = 0; !Thread.interrupted(); step++) {
                painter.paint(surface, step);
            }
        });
        thread.start();
    }

    void stop() {
        thread.interrupt();
        try {
            // As every such app does it: the main thread waits for the one that draws.
            thread.join();
        } catch (InterruptedException error) {
            throw new IllegalStateException(error);
        }
    }

    @Override
    public void surfaceCreated(SurfaceHolder holder) {
        start(holder.getSurface());
    }

    @Override
    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {}

    @Override
    public void surfaceDestroyed(SurfaceHolder holder) {
        stop();
    }
}
