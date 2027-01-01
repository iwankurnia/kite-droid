package org.kitedroid.media;

import android.media.MediaCodecInfo;
import android.media.MediaCodecInfo.CodecCapabilities;
import android.media.MediaCodecInfo.CodecProfileLevel;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.kitedroid.Hidden;

/**
 * What this computer can decode, told the way Android tells it: the codecs, their profiles and what the
 * graphics chip really does (docs/media.md).
 */
final class CodecFacts {
    static final String[] VIDEO = {
        "video/avc",
        "video/hevc",
        "video/x-vnd.on2.vp9",
        "video/av01",
        "video/x-vnd.on2.vp8",
        "video/mp4v-es",
        "video/3gpp"
    };
    static final String[] AUDIO = {
        "audio/mp4a-latm",
        "audio/mpeg",
        "audio/vorbis",
        "audio/opus",
        "audio/flac",
        "audio/3gpp",
        "audio/amr-wb",
        "audio/ac3",
        "audio/eac3",
        "audio/raw",
        "audio/g711-alaw",
        "audio/g711-mlaw"
    };

    /** The mime of each codec name, and its info. */
    static final Map<String, String> MIMES = new HashMap<>();

    static final Map<String, MediaCodecInfo> INFOS = new HashMap<>();

    private static Set<String> chip;
    private static Set<String> encoders;
    private static Set<String> chipEncode;

    private static final Hidden.Type LEGACY =
            Hidden.type("android.media.MediaCodecInfo$CodecCapabilities$CodecCapsLegacyImpl");
    private static final Hidden.Type INTF =
            Hidden.type("android.media.MediaCodecInfo$CodecCapabilities$CodecCapsIntf");
    private static final Hidden.Constructor<Object> LEGACY_NEW = Hidden.constructor(
            LEGACY,
            CodecProfileLevel[].class,
            int[].class,
            boolean.class,
            Map.class,
            Map.class);
    private static final Hidden.Constructor<CodecCapabilities> CAPS_NEW = capsConstructor();

    private static Hidden.Constructor<CodecCapabilities> capsConstructor() {
        Class<?> intf = INTF.get();
        return Hidden.constructor(CodecCapabilities.class, intf);
    }
    private static final Hidden.Constructor<MediaCodecInfo> INFO_NEW = Hidden.constructor(
            MediaCodecInfo.class, String.class, String.class, int.class, CodecCapabilities[].class);

    private CodecFacts() {}

    /** The video codecs the graphics chip can decode, asked once. */
    static synchronized Set<String> chip() {
        if (chip != null) {
            return chip;
        }
        chip = new HashSet<>();
        for (String mime : VIDEO) {
            if (Codec.nativeChip(mime) == 1) {
                chip.add(mime);
            }
        }
        return chip;
    }

    /** The mimes we can encode, asked once (M5.6). */
    static synchronized Set<String> encoders() {
        if (encoders != null) {
            return encoders;
        }
        encoders = new HashSet<>();
        for (String mime : Encoder.encoders()) {
            encoders.add(mime);
        }
        return encoders;
    }

    /** The video codecs the graphics chip can encode, asked once (M5.6). */
    static synchronized Set<String> chipEncode() {
        if (chipEncode != null) {
            return chipEncode;
        }
        chipEncode = new HashSet<>();
        for (String mime : VIDEO) {
            if (Encoder.chip(mime) == 1) {
                chipEncode.add(mime);
            }
        }
        return chipEncode;
    }

    /** The name Android gives a codec of ours: the chip's or the processor's. */
    static String name(String mime, boolean hw) {
        return (hw ? "c2.kite.chip." : "c2.android.") + base(mime) + ".decoder";
    }

    /** The name Android gives an encoder of ours. */
    static String encoderName(String mime, boolean hw) {
        return (hw ? "c2.kite.chip." : "c2.android.") + base(mime) + ".encoder";
    }

    /** Each mime a name of its own, Android's: "3gpp" is a kind of film and a kind of sound. */
    private static String base(String mime) {
        switch (mime) {
            case "audio/mp4a-latm":
                return "aac";
            case "audio/mpeg":
                return "mp3";
            case "audio/3gpp":
                return "amrnb";
            case "audio/amr-wb":
                return "amrwb";
            case "video/3gpp":
                return "h263";
            case "video/mp4v-es":
                return "mpeg4";
            case "video/av01":
                return "av1";
            default:
                return mime.substring(mime.indexOf('/') + 1).replace("x-vnd.on2.", "");
        }
    }

    /** What a codec of this mime can do: profiles, levels, sizes, rates. */
    static CodecCapabilities caps(String mime, boolean hw) {
        boolean v = mime.startsWith("video");
        int[] pl;
        switch (mime) {
            case "video/avc":
                pl = new int[] {1, 0x10000, 2, 0x10000, 8, 0x10000, 0x10000, 0x10000, 0x80000, 0x10000};
                break;
            case "video/hevc":
                pl = new int[] {1, 0x100000, 2, 0x100000, 4, 0x100000};
                break;
            case "video/x-vnd.on2.vp9":
                pl = new int[] {1, 0x800, 4, 0x800};
                break;
            case "video/av01":
                pl = new int[] {1, 0x8000, 2, 0x8000};
                break;
            case "video/x-vnd.on2.vp8":
                pl = new int[] {1, 8};
                break;
            case "video/mp4v-es":
                pl = new int[] {1, 0x80, 0x8000, 0x80};
                break;
            case "video/3gpp":
                pl = new int[] {1, 0x40};
                break;
            case "audio/mp4a-latm":
                pl = new int[] {2, 0, 5, 0, 29, 0, 39, 0};
                break;
            default:
                pl = new int[0];
                break;
        }
        CodecProfileLevel[] levels = new CodecProfileLevel[pl.length / 2];
        for (int i = 0; i < levels.length; i++) {
            CodecProfileLevel x = new CodecProfileLevel();
            x.profile = pl[2 * i];
            x.level = pl[2 * i + 1];
            levels[i] = x;
        }
        Map<String, Object> d = new HashMap<>();
        Map<String, Object> n = new HashMap<>();
        d.put("mime", mime);
        if (v) {
            n.put("size-range", hw ? "64x64-4096x4096" : "2x2-2048x2048");
            n.put("alignment", "2x2");
            n.put("block-size", "16x16");
            n.put("block-count-range", "1-65536");
            n.put("blocks-per-second-range", hw ? "1-3932160" : "1-489600");
            n.put("bitrate-range", "1-160000000");
            n.put("frame-rate-range", "0-960");
            n.put("feature-adaptive-playback", 0);
        } else {
            n.put("max-channel-count", "8");
            n.put("sample-rate-ranges", "8000-96000");
            n.put("bitrate-range", "6000-960000");
        }
        n.put("max-concurrent-instances", "16");
        Object impl = LEGACY_NEW.call(
                levels, v ? new int[] {0x7F420888, 21, 0x7F000789} : new int[0], false, d, n);
        return CAPS_NEW.call(impl);
    }

    /** Adds one codec to the list, and remembers its name. */
    static void add(List<MediaCodecInfo> all, String mime, boolean hw) {
        CodecCapabilities[] caps = {caps(mime, hw)};
        String n = name(mime, hw);
        MediaCodecInfo info = INFO_NEW.call(n, n, hw ? 2 | 8 : 4, caps);
        all.add(info);
        MIMES.put(n, mime);
        INFOS.put(n, info);
    }

    /** Adds one encoder to the list, and remembers its name. */
    static void addEncoder(List<MediaCodecInfo> all, String mime, boolean hw) {
        CodecCapabilities[] caps = {caps(mime, hw)};
        String n = encoderName(mime, hw);
        MediaCodecInfo info = INFO_NEW.call(n, n, 1 | (hw ? 2 | 8 : 4), caps);
        all.add(info);
        MIMES.put(n, mime);
        INFOS.put(n, info);
    }
}
