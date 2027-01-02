package org.kitedroid.start;

import android.content.pm.FeatureInfo;
import android.content.pm.PackageManager;
import android.util.ArrayMap;
import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * What this "phone" says it has: only what is true of the computer (docs/SERVICES.md, "Features to claim").
 * Never telephony, NFC, a fingerprint reader, Play services or a hardware key store.
 */
public final class Features {
    private Features() {}

    /** Said by the helper, which looks at the computer (host/kitedroid/door/camera.py), by commas. */
    private static List<String> cameras(String said) {
        List<String> names = new ArrayList<>();
        for (String one : said == null ? new String[0] : said.split(",")) {
            switch (one) {
                case "front" -> names.add(PackageManager.FEATURE_CAMERA_FRONT);
                case "external" -> names.add(PackageManager.FEATURE_CAMERA_EXTERNAL);
                default -> { }
            }
        }
        if (!names.isEmpty()) {
            names.add(PackageManager.FEATURE_CAMERA_ANY);
        }
        return names;
    }

    /** The web view's package, in the box where there is one (host/kitedroid/box.py). */
    public static final String WEB_VIEW = "/product/app/webview/webview.apk";

    /**
     * The list, by name.
     *
     * @param wireless whether the computer has Wi-Fi; one without is on a cable.
     */
    public static ArrayMap<String, FeatureInfo> here(boolean wireless) {
        List<String> names = new ArrayList<>(List.of(
                // A mouse is one. A touch screen is claimed when the desktop can say there is one.
                PackageManager.FEATURE_FAKETOUCH,
                PackageManager.FEATURE_SCREEN_PORTRAIT,
                PackageManager.FEATURE_SCREEN_LANDSCAPE,
                PackageManager.FEATURE_RAM_NORMAL,
                wireless ? PackageManager.FEATURE_WIFI : PackageManager.FEATURE_ETHERNET,
                // A computer without one records silence.
                PackageManager.FEATURE_MICROPHONE));
        names.addAll(cameras(System.getenv("KD_CAMERA")));
        if (new File(WEB_VIEW).isFile()) {
            names.add(PackageManager.FEATURE_WEBVIEW);
        }
        ArrayMap<String, FeatureInfo> features = new ArrayMap<>();
        for (String name : names) {
            FeatureInfo feature = new FeatureInfo();
            feature.name = name;
            features.put(name, feature);
        }
        return features;
    }
}
