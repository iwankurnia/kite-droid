package org.kitedroid.camera;

import android.util.Size;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Collectors;
import java.util.stream.IntStream;

/** What the first camera interface can be told, and what it says it can do: words, as Android has them. */
final class OldParameters {
    static final String PREVIEW = "preview-size";
    static final String PICTURE = "picture-size";
    private static final String FORMAT = "preview-format";
    private static final String PLANES_APART = "yuv420p";
    private static final String VALUES = "-values";
    /** These name one of their values. */
    private static final List<String> CHOICES = List.of(PREVIEW, PICTURE, "focus-mode", FORMAT);
    private static final int ZOOM_STEP = 10;
    private static final int ZOOM_STEPS = (int) ((Framing.MOST_ZOOM - 1) * 100 / ZOOM_STEP);

    private Map<String, String> words = new TreeMap<>();

    OldParameters(Eye eye) {
        List<Size> sizes = eye.sizes();
        String all = sizes.stream().map(OldParameters::word).collect(Collectors.joining(","));
        String usual = word(eye.nearest(640, 480));
        String large = word(eye.nearest(1280, 720));
        String rate = Integer.toString(Facts.rate(eye));
        put(PREVIEW, usual, all);
        put(PICTURE, large, all);
        put("video-size", large, all);
        words.put("preferred-preview-size-for-video", large);
        put(FORMAT, "yuv420sp", "yuv420sp," + PLANES_APART);
        words.put("video-frame-format", "yuv420sp");
        put("picture-format", "jpeg", "jpeg");
        put("preview-frame-rate", rate, rate);
        put("preview-fps-range", rate + "000," + rate + "000", "(" + rate + "000," + rate + "000)");
        words.put("jpeg-quality", "92");
        words.put("jpeg-thumbnail-width", "0");
        words.put("jpeg-thumbnail-height", "0");
        words.put("jpeg-thumbnail-quality", "80");
        words.put("jpeg-thumbnail-size-values", "0x0");
        put("focus-mode", "fixed", "fixed");
        words.put("focus-distances", "Infinity,Infinity,Infinity");
        // A usual webcam's, as in Facts.
        words.put("focal-length", "2.6");
        words.put("horizontal-view-angle", "69.4");
        words.put("vertical-view-angle", "42.6");
        for (String none : List.of("exposure-compensation", "max-exposure-compensation",
                "min-exposure-compensation", "exposure-compensation-step", "max-num-detected-faces-hw",
                "max-num-detected-faces-sw", "max-num-focus-areas", "max-num-metering-areas", "zoom")) {
            words.put(none, "0");
        }
        for (String automatic : List.of("whitebalance", "scene-mode", "antibanding")) {
            put(automatic, "auto", "auto");
        }
        put("effect", "none", "none");
        for (String not : List.of("auto-exposure-lock-supported", "auto-whitebalance-lock-supported",
                "smooth-zoom-supported", "video-snapshot-supported", "video-stabilization-supported")) {
            words.put(not, "false");
        }
        words.put("zoom-supported", "true");
        words.put("max-zoom", Integer.toString(ZOOM_STEPS));
        words.put("zoom-ratios", IntStream.rangeClosed(0, ZOOM_STEPS)
                .mapToObj(step -> Integer.toString(100 + step * ZOOM_STEP)).collect(Collectors.joining(",")));
    }

    private void put(String name, String value, String values) {
        words.put(name, value);
        words.put(name + VALUES, values);
    }

    private static String word(Size size) {
        return size.getWidth() + "x" + size.getHeight();
    }

    synchronized void set(String given) {
        Map<String, String> wanted = new TreeMap<>();
        for (String pair : given.split(";")) {
            int at = pair.indexOf('=');
            if (at > 0) {
                wanted.put(pair.substring(0, at), pair.substring(at + 1));
            }
        }
        for (String name : CHOICES) {
            if (!List.of(words.get(name + VALUES).split(",")).contains(wanted.get(name))) {
                throw new RuntimeException("setParameters failed: " + name + "=" + wanted.get(name));
            }
        }
        words = wanted;
    }

    synchronized Size size(String name) {
        return Size.parseSize(words.get(name));
    }

    synchronized boolean planesApart() {
        return PLANES_APART.equals(words.get(FORMAT));
    }

    float zoom() {
        return 1 + Math.max(0, Math.min(ZOOM_STEPS, number("zoom", 0))) * ZOOM_STEP / 100f;
    }

    int quality() {
        return number("jpeg-quality", 92);
    }

    /** Of the photo, clockwise. */
    int turn() {
        return Math.floorMod(number("rotation", 0), 360) / 90 * 90;
    }

    private synchronized int number(String name, int otherwise) {
        try {
            return Integer.parseInt(words.getOrDefault(name, ""));
        } catch (NumberFormatException error) {
            // Left out, or not a number: as a camera that does not know the word.
            return otherwise;
        }
    }

    @Override
    public synchronized String toString() {
        return words.entrySet().stream()
                .map(word -> word.getKey() + "=" + word.getValue()).collect(Collectors.joining(";"));
    }
}
