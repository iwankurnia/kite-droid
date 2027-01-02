package org.kitedroid.camera;

import android.media.CamcorderProfile;
import android.media.EncoderProfiles;
import android.media.MediaCodecInfo.CodecProfileLevel;
import android.media.MediaRecorder;
import android.util.Size;
import java.util.List;
import org.kitedroid.Hidden;
import org.kitedroid.media.Media;

/**
 * Android's list of what a camera's films can be ({@code CamcorderProfile}): the usual sizes that the camera
 * has, as H.264 with AAC in an MP4 file. Empty where the graphics chip encodes no H.264. Camera apps stop
 * without the class; that the list may be empty they know.
 */
public final class FilmQualities {
    private static final int SECONDS = 30;
    private static final int SOUND_BITS = 128_000;
    private static final int SOUND_RATE = 48_000;

    private static final Hidden.Constructor<CamcorderProfile> ONE = Hidden.constructor(
            CamcorderProfile.class, int.class, int.class, int.class, int.class, int.class, int.class,
            int.class,             int.class, int.class, int.class, int.class, int.class);
    private static final Hidden.Constructor<EncoderProfiles> ALL = Hidden.constructor(
            EncoderProfiles.class, int.class, int.class, EncoderProfiles.VideoProfile[].class,
            EncoderProfiles.AudioProfile[].class);
    private static final Hidden.Constructor<EncoderProfiles.VideoProfile> PICTURE = Hidden.constructor(
            EncoderProfiles.VideoProfile.class, int.class, int.class, int.class, int.class, int.class,
                    int.class);
    private static final Hidden.Constructor<EncoderProfiles.AudioProfile> SOUND = Hidden.constructor(
            EncoderProfiles.AudioProfile.class, int.class, int.class, int.class, int.class, int.class);

    /** The sizes that have a quality of their own, the largest first. */
    private enum Quality {
        P2160(CamcorderProfile.QUALITY_2160P, 3840, 2160),
        P1080(CamcorderProfile.QUALITY_1080P, 1920, 1080),
        P720(CamcorderProfile.QUALITY_720P, 1280, 720),
        VGA(CamcorderProfile.QUALITY_VGA, 640, 480),
        CIF(CamcorderProfile.QUALITY_CIF, 352, 288),
        QVGA(CamcorderProfile.QUALITY_QVGA, 320, 240),
        QCIF(CamcorderProfile.QUALITY_QCIF, 176, 144);

        private final int number;
        private final Size size;

        Quality(int number, int width, int height) {
            this.number = number;
            this.size = new Size(width, height);
        }
    }

    private record Film(int width, int height, int rate) {
        /** About 6 Mbit/s for 720p30. */
        int bits() {
            return (int) Math.min(40_000_000L, (long) width * height * rate * 22 / 100);
        }
    }

    private FilmQualities() {}

    public static void native_init(Class<?> self) {}

    public static boolean native_has_camcorder_profile(Class<?> self, int camera, int quality) {
        return film(camera, quality) != null;
    }

    /** Null where there is none, from which Android makes the exception. */
    public static CamcorderProfile native_get_camcorder_profile(Class<?> self, int camera, int quality) {
        Film film = film(camera, quality);
        if (film == null) {
            return null;
        }
        return ONE.call(SECONDS, quality, MediaRecorder.OutputFormat.MPEG_4, MediaRecorder.VideoEncoder.H264,
                film.bits(), film.rate(), film.width(), film.height(), MediaRecorder.AudioEncoder.AAC,
                SOUND_BITS,                 SOUND_RATE, 1);
    }

    public static EncoderProfiles native_get_camcorder_profiles(
            Class<?> self, int camera, int quality, boolean advanced) {
        Film film = film(camera, quality);
        if (film == null) {
            return null;
        }
        return ALL.call(SECONDS, MediaRecorder.OutputFormat.MPEG_4,
                new EncoderProfiles.VideoProfile[] {PICTURE.call(MediaRecorder.VideoEncoder.H264,
                        film.width(),
                        film.height(), film.rate(), film.bits(), CodecProfileLevel.AVCProfileHigh)},
                new EncoderProfiles.AudioProfile[] {SOUND.call(MediaRecorder.AudioEncoder.AAC, 1, SOUND_RATE,
                        SOUND_BITS, CodecProfileLevel.AACObjectLC)});
    }

    private static Film film(int camera, int quality) {
        Eye eye = Cameras.all().stream().filter(one -> one.id().equals(String.valueOf(camera))).findFirst()
                .orElse(null);
        if (eye == null || !Media.encodesFilms()) {
            return null;
        }
        List<Size> sizes = eye.sizes();
        Quality found = null;
        for (Quality one : Quality.values()) {
            if (!sizes.contains(one.size)) {
                continue;
            }
            boolean asked = one.number == quality || quality == CamcorderProfile.QUALITY_LOW;
            if (asked || quality == CamcorderProfile.QUALITY_HIGH && found == null) {
                found = one;
            }
        }
        if (found == null) {
            return null;
        }
        int width = found.size.getWidth();
        int height = found.size.getHeight();
        return new Film(width, height, eye.rate(width, height));
    }
}
