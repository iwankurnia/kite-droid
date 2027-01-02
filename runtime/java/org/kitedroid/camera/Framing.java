package org.kitedroid.camera;

import android.graphics.Rect;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.IntBuffer;

/**
 * Which part of the camera's picture an output shows, as media/camera.c takes it: left, top, width and height
 * in millionths of the picture, then the turn clockwise and whether it is mirrored first.
 */
record Framing(double left, double top, double wide, double high, int turn, boolean mirrored) {
    private static final double WHOLE = 1_000_000;
    static final float MOST_ZOOM = 4;
    static final Framing ALL = new Framing(0, 0, 1, 1, 0, false);

    /** The middle, {@code zoom} times nearer. */
    static Framing zoomed(float zoom) {
        double part = 1 / Math.max(1, Math.min(MOST_ZOOM, zoom));
        return new Framing((1 - part) / 2, (1 - part) / 2, part, part, 0, false);
    }

    /** A part given in the camera's own pixels, of which there are as many as the picture is large. */
    static Framing of(Rect part, int width, int height) {
        // As far into the picture as the zoom goes, and never outside.
        double wide = within(part.width() / (double) width, 1 / MOST_ZOOM, 1);
        double high = within(part.height() / (double) height, 1 / MOST_ZOOM, 1);
        return new Framing(within(part.left / (double) width, 0, 1 - wide),
                within(part.top / (double) height, 0, 1 - high), wide, high, 0, false);
    }

    /** This part of that part. */
    Framing in(Framing outer) {
        return new Framing(outer.left + left * outer.wide, outer.top + top * outer.high,
                wide * outer.wide, high * outer.high, turn, mirrored);
    }

    /** Cut at two sides so that an output of this size shows nothing stretched. */
    Framing fitted(int fromWidth, int fromHeight, int width, int height) {
        double shape = wide * fromWidth / (high * fromHeight);
        double wanted = turn % 180 == 0 ? width / (double) height : height / (double) width;
        if (shape > wanted) {
            double less = wide * wanted / shape;
            return new Framing(left + (wide - less) / 2, top, less, high, turn, mirrored);
        }
        double less = high * shape / wanted;
        return new Framing(left, top + (high - less) / 2, wide, less, turn, mirrored);
    }

    Framing turned(int degrees, boolean mirror) {
        return new Framing(left, top, wide, high, Math.floorMod(degrees, 360), mirror);
    }

    IntBuffer words() {
        IntBuffer words = ByteBuffer.allocateDirect(6 * Integer.BYTES).order(ByteOrder.nativeOrder())
                .asIntBuffer();
        words.put(0, (int) (left * WHOLE)).put(1, (int) (top * WHOLE));
        words.put(2, (int) (wide * WHOLE)).put(3, (int) (high * WHOLE));
        words.put(4, turn).put(5, mirrored ? 1 : 0);
        return words;
    }

    private static double within(double value, double least, double most) {
        return Math.max(least, Math.min(most, value));
    }
}
