package org.kitedroid.media;

import android.media.MediaCodecInfo;
import android.media.MediaCodecInfo.CodecCapabilities;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * MediaCodecList's native methods: the codecs this computer has, the chip's first (docs/media.md). Android's
 * own Java asks these and builds its list from them.
 */
public final class CodecList {
    private static final List<MediaCodecInfo> ALL = new ArrayList<>();
    private static boolean begun;

    private CodecList() {}

    /**
     * Builds the list once, before anything asks. The first description of a codec makes Android set up its
     * own list, which comes back here while ours is being built.
     */
    static synchronized void ensure() {
        if (begun) {
            return;
        }
        begun = true;
        for (String mime : CodecFacts.VIDEO) {
            if (CodecFacts.chip().contains(mime)) {
                CodecFacts.add(ALL, mime, true);
            }
        }
        for (String mime : CodecFacts.VIDEO) {
            CodecFacts.add(ALL, mime, false);
        }
        for (String mime : CodecFacts.AUDIO) {
            CodecFacts.add(ALL, mime, false);
        }
        for (String mime : CodecFacts.VIDEO) {
            if (CodecFacts.chipEncode().contains(mime)) {
                CodecFacts.addEncoder(ALL, mime, true);
            }
        }
        for (String mime : CodecFacts.VIDEO) {
            if (CodecFacts.encoders().contains(mime) && !CodecFacts.chipEncode().contains(mime)) {
                CodecFacts.addEncoder(ALL, mime, false);
            }
        }
        for (String mime : CodecFacts.AUDIO) {
            if (CodecFacts.encoders().contains(mime)) {
                CodecFacts.addEncoder(ALL, mime, false);
            }
        }
    }

    private static MediaCodecInfo at(int index) {
        ensure();
        return index >= 0 && index < ALL.size() ? ALL.get(index) : null;
    }

    // ---- Android's native methods ----

    public static void native_init(Object list) {
        ensure();
    }

    public static int native_getCodecCount(Object list) {
        ensure();
        return ALL.size();
    }

    public static String getCodecName(Object list, int index) {
        MediaCodecInfo info = at(index);
        return info == null ? null : info.getName();
    }

    public static String getCanonicalName(Object list, int index) {
        MediaCodecInfo info = at(index);
        return info == null ? null : info.getCanonicalName();
    }

    public static int getSecurityModel(Object list, int index) {
        return 0;
    }

    public static int getAttributes(Object list, int index) {
        MediaCodecInfo info = at(index);
        if (info == null) {
            return 0;
        }
        return (info.isEncoder() ? 1 : 0) | (info.isHardwareAccelerated() ? 2 | 8 : 4);
    }

    public static String[] getSupportedTypes(Object list, int index) {
        MediaCodecInfo info = at(index);
        if (info == null) {
            return new String[0];
        }
        String mime = CodecFacts.MIMES.get(info.getName());
        return mime == null ? new String[0] : new String[] {mime};
    }

    public static CodecCapabilities getCodecCapabilities(Object list, int index, String type) {
        MediaCodecInfo info = at(index);
        if (info == null) {
            return null;
        }
        try {
            return info.getCapabilitiesForType(type);
        } catch (IllegalArgumentException error) {
            return null;
        }
    }

    public static Map<String, Object> native_getGlobalSettings(Object list) {
        return new HashMap<>();
    }

    public static int findCodecByName(Object list, String name) {
        ensure();
        for (int i = 0; i < ALL.size(); i++) {
            if (ALL.get(i).getName().equals(name)) {
                return i;
            }
        }
        return -1;
    }
}
