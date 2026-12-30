package org.kitedroid.services;

import android.content.res.Resources;
import android.content.res.XmlResourceParser;
import java.io.IOException;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Function;
import org.xmlpull.v1.XmlPullParser;
import org.xmlpull.v1.XmlPullParserException;

/**
 * The permissions Android itself declares, read from the manifest of its own resource package: the same list
 * a phone goes by. Read when first asked, and once.
 */
final class PlatformPermissions implements Function<String, Integer> {
    private static final String ANDROID = "http://schemas.android.com/apk/res/android";

    private Map<String, Integer> levels;

    @Override
    public synchronized Integer apply(String permission) {
        if (levels == null) {
            levels = read();
        }
        return levels.get(permission);
    }

    private static Map<String, Integer> read() {
        Map<String, Integer> found = new HashMap<>();
        // The system's assets hold Android's package alone: no app can add to this.
        try (XmlResourceParser manifest =
                Resources.getSystem().getAssets().openXmlResourceParser("AndroidManifest.xml")) {
            for (int event = manifest.next(); event != XmlPullParser.END_DOCUMENT; event = manifest.next()) {
                if (event != XmlPullParser.START_TAG) {
                    continue;
                }
                // Android declares its permissions before its application.
                if (manifest.getName().equals("application")) {
                    break;
                }
                if (manifest.getName().equals("permission")) {
                    found.put(manifest.getAttributeValue(ANDROID, "name"),
                            manifest.getAttributeIntValue(ANDROID, "protectionLevel", 0));
                }
            }
        } catch (IOException | XmlPullParserException error) {
            throw new IllegalStateException("cannot read the list of Android's permissions", error);
        }
        if (found.isEmpty()) {
            throw new IllegalStateException("Android's manifest declares no permission: wrong file?");
        }
        return found;
    }
}
