package org.kitedroid.camera;

import android.util.Size;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

/**
 * One of the computer's cameras, as the desktop's side describes it.
 *
 * @param id Android's name for it, which it keeps for as long as it is there
 * @param number the desktop's
 * @param facing {@code CameraCharacteristics.LENS_FACING_*}
 * @param modes what it films in, the largest first
 */
record Eye(String id, int number, int facing, List<Mode> modes) {
    /** The sizes that apps look for. Smaller ones than the camera's own are made from it. */
    private static final int[][] USUAL = {
        {1920, 1080}, {1280, 960}, {1280, 720}, {960, 540}, {800, 600}, {640, 480}, {640, 360}, {352, 288},
        {320, 240}, {176, 144},
    };

    /** @param rate the most pictures a second */
    record Mode(int width, int height, int rate) {
        boolean holds(int wide, int high) {
            return width >= wide && height >= high;
        }

        long area() {
            return (long) width * height;
        }
    }

    Eye {
        modes = modes.stream().sorted(Comparator.comparingLong(Mode::area).reversed()).toList();
    }

    Mode largest() {
        return modes.get(0);
    }

    /**
     * What to film in for pictures of this size: the smallest that is as large and fast, or the next best.
     */
    Mode forSize(int width, int height, int rate) {
        Mode found = null;
        for (Mode mode : modes) {
            if (!mode.holds(width, height)) {
                continue;
            }
            // From the largest down: each is smaller than what was found.
            if (found == null || mode.rate() >= Math.min(rate, found.rate())) {
                found = mode;
            }
        }
        return found == null ? largest() : found;
    }

    /** The sizes offered to apps, the largest first. */
    List<Size> sizes() {
        List<Size> all = new ArrayList<>();
        for (Mode mode : modes) {
            add(all, new Size(mode.width(), mode.height()));
        }
        for (int[] usual : USUAL) {
            if (modes.stream().anyMatch(mode -> mode.holds(usual[0], usual[1]))) {
                add(all, new Size(usual[0], usual[1]));
            }
        }
        all.sort(Comparator.comparingLong((Size size) -> (long) size.getWidth() * size.getHeight())
                .reversed());
        return all;
    }

    private static void add(List<Size> all, Size size) {
        // An odd size has no whole number of colour samples.
        if (size.getWidth() % 2 == 0 && size.getHeight() % 2 == 0 && !all.contains(size)) {
            all.add(size);
        }
    }

    /** The most pictures a second at this size. */
    int rate(int width, int height) {
        return modes.stream().filter(mode -> mode.holds(width, height)).mapToInt(Mode::rate).max().orElse(30);
    }

    /** The size offered that differs least, as Android rounds the size of a window. */
    Size nearest(int width, int height) {
        List<Size> offered = sizes();
        Size wanted = new Size(width, height);
        if (offered.contains(wanted)) {
            return wanted;
        }
        return offered.stream()
                .filter(size -> size.getWidth() <= 1920)
                .min(Comparator.comparingLong(size -> Math.abs((long) size.getWidth() - width)
                        + Math.abs((long) size.getHeight() - height)))
                .orElse(offered.get(0));
    }
}
