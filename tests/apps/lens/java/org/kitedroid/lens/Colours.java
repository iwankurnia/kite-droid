package org.kitedroid.lens;

import android.graphics.Bitmap;
import android.graphics.Color;

/** The colours in the middle of eight fields beside each other, as words: "235,235,235 200,200,20 ...". */
final class Colours {
    interface At {
        int colour(int x, int y);
    }

    private Colours() {}

    static String of(int width, int height, At at) {
        StringBuilder all = new StringBuilder();
        for (int i = 0; i < 8; i++) {
            int colour = at.colour((2 * i + 1) * width / 16, height / 2);
            all.append(i == 0 ? "" : " ").append(Color.red(colour)).append(',').append(Color.green(colour))
                    .append(',').append(Color.blue(colour));
        }
        return all.toString();
    }

    static String of(Bitmap picture) {
        return picture.getWidth() + "x" + picture.getHeight() + " "
                + of(picture.getWidth(), picture.getHeight(), picture::getPixel);
    }

    /** From full-range BT.601, which Android's cameras give. */
    static int rgb(int y, int u, int v) {
        float blue = (u & 0xff) - 128;
        float red = (v & 0xff) - 128;
        float light = y & 0xff;
        return Color.rgb(one(light + 1.402f * red), one(light - 0.344f * blue - 0.714f * red),
                one(light + 1.772f * blue));
    }

    private static int one(float value) {
        return Math.max(0, Math.min(255, Math.round(value)));
    }
}
