package org.kitedroid.camera;

import android.util.Size;
import java.nio.ByteBuffer;

/** The two layouts that the first camera interface gives pictures in. */
final class OldPixels {
    private OldPixels() {}

    private static int aligned(int width) {
        return (width + 15) / 16 * 16;
    }

    /** @param apart YV12, whose three planes are apart; otherwise NV21 */
    static int bytes(Size size, boolean apart) {
        int line = aligned(size.getWidth());
        return apart
                ? line * size.getHeight() + aligned(line / 2) * size.getHeight()
                : size.getWidth() * size.getHeight() * 3 / 2;
    }

    /** From NV12, blue before red and no room at the lines' ends. */
    static void arrange(ByteBuffer from, Size size, boolean apart, byte[] into) {
        int width = size.getWidth();
        int height = size.getHeight();
        int line = apart ? aligned(width) : width;
        for (int row = 0; row < height; row++) {
            from.position(row * width);
            from.get(into, row * line, width);
        }
        byte[] colours = new byte[width];
        int half = aligned(line / 2);
        int red = line * height;
        int blue = red + half * height / 2;
        for (int row = 0; row < height / 2; row++) {
            from.position((height + row) * width);
            from.get(colours);
            for (int i = 0; i < width; i += 2) {
                if (apart) {
                    into[red + row * half + i / 2] = colours[i + 1];
                    into[blue + row * half + i / 2] = colours[i];
                } else {
                    into[red + row * width + i] = colours[i + 1];
                    into[red + row * width + i + 1] = colours[i];
                }
            }
        }
    }
}
