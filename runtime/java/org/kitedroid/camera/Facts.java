package org.kitedroid.camera;

import android.graphics.Rect;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraMetadata;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.impl.CameraMetadataNative;
import android.hardware.camera2.params.StreamConfiguration;
import android.hardware.camera2.params.StreamConfigurationDuration;
import android.util.Range;
import android.util.Rational;
import android.util.Size;
import android.util.SizeF;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

/**
 * What a camera is said to be able to do, and what Android's ready-made requests ask of it. Only what is
 * true: no flash, a fixed focus, the light left to the camera itself (docs/camera.md).
 */
public final class Facts {
    private static final int PRIVATE = 0x22;
    private static final int YUV = 0x23;
    private static final int JPEG = 0x21;
    private static final long SECOND = 1_000_000_000L;
    private static final int USUAL_RATE = 30;
    private static final int SLOW_RATE = 15;
    /** No camera says what its lens is like. These are a usual webcam's, for apps that divide by them. */
    private static final float FOCAL_LENGTH = 2.6f;
    private static final float APERTURE = 2f;
    private static final SizeF SENSOR = new SizeF(3.6f, 2.025f);

    private Facts() {}

    /** The characteristics, in an object of its own for each that asks. */
    public static CameraMetadataNative of(String id) {
        Eye eye = Cameras.called(id);
        CameraMetadataNative facts = new CameraMetadataNative();
        List<Integer> named = new ArrayList<>();
        sizes(facts, eye, named);
        what(eye).forEach((key, value) -> {
            put(facts, key, value);
            named.add(key.getNativeKey().getTag());
        });
        List<Integer> asked = new ArrayList<>();
        request(eye, CameraMetadata.CONTROL_CAPTURE_INTENT_PREVIEW)
                .keySet().forEach(key -> asked.add(key.getNativeKey().getTag()));
        List<Integer> answered = new ArrayList<>(asked);
        asked.add(CaptureRequest.CONTROL_AE_PRECAPTURE_TRIGGER.getNativeKey().getTag());
        asked.add(CaptureRequest.CONTROL_AF_TRIGGER.getNativeKey().getTag());
        for (CaptureResult.Key<?> key : List.of(CaptureResult.SENSOR_TIMESTAMP,
                CaptureResult.CONTROL_AE_STATE,
                CaptureResult.CONTROL_AF_STATE, CaptureResult.CONTROL_AWB_STATE, CaptureResult.LENS_STATE,
                CaptureResult.FLASH_STATE, CaptureResult.REQUEST_PIPELINE_DEPTH)) {
            answered.add(key.getNativeKey().getTag());
        }
        facts.set(CameraCharacteristics.REQUEST_AVAILABLE_CHARACTERISTICS_KEYS, numbers(named));
        facts.set(CameraCharacteristics.REQUEST_AVAILABLE_REQUEST_KEYS, numbers(asked));
        facts.set(CameraCharacteristics.REQUEST_AVAILABLE_RESULT_KEYS, numbers(answered));
        return facts;
    }

    /** Android's ready-made request of that kind ({@code CameraDevice.TEMPLATE_*}). */
    public static CameraMetadataNative request(String id, int template) {
        CameraMetadataNative settings = new CameraMetadataNative();
        request(Cameras.called(id), template).forEach((key, value) -> put(settings, key, value));
        return settings;
    }

    static Rect whole(Eye eye) {
        return new Rect(0, 0, eye.largest().width(), eye.largest().height());
    }

    static int rate(Eye eye) {
        return Math.min(USUAL_RATE, eye.modes().stream().mapToInt(Eye.Mode::rate).max().orElse(USUAL_RATE));
    }

    private static void sizes(CameraMetadataNative facts, Eye eye, List<Integer> named) {
        List<StreamConfiguration> sizes = new ArrayList<>();
        List<StreamConfigurationDuration> fastest = new ArrayList<>();
        List<StreamConfigurationDuration> stalls = new ArrayList<>();
        for (int format : new int[] {PRIVATE, YUV, JPEG}) {
            for (Size size : eye.sizes()) {
                int width = size.getWidth();
                int height = size.getHeight();
                long each = SECOND / Math.max(1, eye.rate(width, height));
                sizes.add(new StreamConfiguration(format, width, height, false));
                fastest.add(new StreamConfigurationDuration(format, width, height, each));
                stalls.add(new StreamConfigurationDuration(format, width, height, format == JPEG ? each : 0));
            }
        }
        facts.set(CameraCharacteristics.SCALER_AVAILABLE_STREAM_CONFIGURATIONS,
                sizes.toArray(new StreamConfiguration[0]));
        facts.set(CameraCharacteristics.SCALER_AVAILABLE_MIN_FRAME_DURATIONS,
                fastest.toArray(new StreamConfigurationDuration[0]));
        facts.set(CameraCharacteristics.SCALER_AVAILABLE_STALL_DURATIONS,
                stalls.toArray(new StreamConfigurationDuration[0]));
        for (CameraCharacteristics.Key<?> key : List.of(
                CameraCharacteristics.SCALER_AVAILABLE_STREAM_CONFIGURATIONS,
                CameraCharacteristics.SCALER_AVAILABLE_MIN_FRAME_DURATIONS,
                CameraCharacteristics.SCALER_AVAILABLE_STALL_DURATIONS)) {
            named.add(key.getNativeKey().getTag());
        }
    }

    private static Map<CameraCharacteristics.Key<?>, Object> what(Eye eye) {
        Map<CameraCharacteristics.Key<?>, Object> all = new LinkedHashMap<>();
        boolean loose = eye.facing() == CameraMetadata.LENS_FACING_EXTERNAL;
        int[] none = {0};
        Rect whole = whole(eye);
        int rate = rate(eye);
        all.put(CameraCharacteristics.LENS_FACING, eye.facing());
        all.put(CameraCharacteristics.SENSOR_ORIENTATION, 0);
        all.put(CameraCharacteristics.INFO_SUPPORTED_HARDWARE_LEVEL,
                loose ? CameraMetadata.INFO_SUPPORTED_HARDWARE_LEVEL_EXTERNAL
                        : CameraMetadata.INFO_SUPPORTED_HARDWARE_LEVEL_LIMITED);
        all.put(CameraCharacteristics.FLASH_INFO_AVAILABLE, false);
        all.put(CameraCharacteristics.REQUEST_AVAILABLE_CAPABILITIES,
                new int[] {CameraMetadata.REQUEST_AVAILABLE_CAPABILITIES_BACKWARD_COMPATIBLE});
        all.put(CameraCharacteristics.REQUEST_PARTIAL_RESULT_COUNT, 1);
        all.put(CameraCharacteristics.REQUEST_PIPELINE_MAX_DEPTH, (byte) 4);
        // Raw pictures, those for windows, readers and recorders, and photos.
        all.put(CameraCharacteristics.REQUEST_MAX_NUM_OUTPUT_STREAMS, new int[] {0, 3, 1});
        all.put(CameraCharacteristics.REQUEST_MAX_NUM_INPUT_STREAMS, 0);
        all.put(CameraCharacteristics.SENSOR_INFO_ACTIVE_ARRAY_SIZE, whole);
        all.put(CameraCharacteristics.SENSOR_INFO_PRE_CORRECTION_ACTIVE_ARRAY_SIZE, whole);
        all.put(CameraCharacteristics.SENSOR_INFO_PIXEL_ARRAY_SIZE, new Size(whole.width(), whole.height()));
        all.put(CameraCharacteristics.SENSOR_INFO_PHYSICAL_SIZE, SENSOR);
        all.put(CameraCharacteristics.SENSOR_INFO_TIMESTAMP_SOURCE,
                CameraMetadata.SENSOR_INFO_TIMESTAMP_SOURCE_UNKNOWN);
        all.put(CameraCharacteristics.SENSOR_AVAILABLE_TEST_PATTERN_MODES, none);
        all.put(CameraCharacteristics.SCALER_AVAILABLE_MAX_DIGITAL_ZOOM, Framing.MOST_ZOOM);
        all.put(CameraCharacteristics.SCALER_CROPPING_TYPE, CameraMetadata.SCALER_CROPPING_TYPE_FREEFORM);
        all.put(CameraCharacteristics.CONTROL_ZOOM_RATIO_RANGE, new Range<>(1f, Framing.MOST_ZOOM));
        all.put(CameraCharacteristics.CONTROL_AE_AVAILABLE_ANTIBANDING_MODES,
                new int[] {CameraMetadata.CONTROL_AE_ANTIBANDING_MODE_AUTO});
        all.put(CameraCharacteristics.CONTROL_AE_AVAILABLE_MODES,
                new int[] {CameraMetadata.CONTROL_AE_MODE_ON});
        all.put(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES, rates(rate));
        all.put(CameraCharacteristics.CONTROL_AE_COMPENSATION_RANGE, new Range<>(0, 0));
        all.put(CameraCharacteristics.CONTROL_AE_COMPENSATION_STEP, new Rational(0, 1));
        all.put(CameraCharacteristics.CONTROL_AE_LOCK_AVAILABLE, false);
        all.put(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES, none);
        all.put(CameraCharacteristics.CONTROL_AVAILABLE_EFFECTS, none);
        all.put(CameraCharacteristics.CONTROL_AVAILABLE_MODES, new int[] {CameraMetadata.CONTROL_MODE_AUTO});
        all.put(CameraCharacteristics.CONTROL_AVAILABLE_SCENE_MODES, none);
        all.put(CameraCharacteristics.CONTROL_AVAILABLE_VIDEO_STABILIZATION_MODES, none);
        all.put(CameraCharacteristics.CONTROL_AWB_AVAILABLE_MODES,
                new int[] {CameraMetadata.CONTROL_AWB_MODE_AUTO});
        all.put(CameraCharacteristics.CONTROL_AWB_LOCK_AVAILABLE, false);
        all.put(CameraCharacteristics.CONTROL_MAX_REGIONS, new int[] {0, 0, 0});
        all.put(CameraCharacteristics.LENS_INFO_AVAILABLE_FOCAL_LENGTHS, new float[] {FOCAL_LENGTH});
        all.put(CameraCharacteristics.LENS_INFO_AVAILABLE_APERTURES, new float[] {APERTURE});
        all.put(CameraCharacteristics.LENS_INFO_AVAILABLE_FILTER_DENSITIES, new float[] {0});
        all.put(CameraCharacteristics.LENS_INFO_AVAILABLE_OPTICAL_STABILIZATION, none);
        // Android's word for a fixed focus.
        all.put(CameraCharacteristics.LENS_INFO_MINIMUM_FOCUS_DISTANCE, 0f);
        all.put(CameraCharacteristics.LENS_INFO_FOCUS_DISTANCE_CALIBRATION, 0);
        all.put(CameraCharacteristics.JPEG_AVAILABLE_THUMBNAIL_SIZES, new Size[] {new Size(0, 0)});
        all.put(CameraCharacteristics.NOISE_REDUCTION_AVAILABLE_NOISE_REDUCTION_MODES, none);
        all.put(CameraCharacteristics.EDGE_AVAILABLE_EDGE_MODES, none);
        all.put(CameraCharacteristics.HOT_PIXEL_AVAILABLE_HOT_PIXEL_MODES, none);
        all.put(CameraCharacteristics.COLOR_CORRECTION_AVAILABLE_ABERRATION_MODES, none);
        all.put(CameraCharacteristics.STATISTICS_INFO_AVAILABLE_FACE_DETECT_MODES, none);
        all.put(CameraCharacteristics.STATISTICS_INFO_MAX_FACE_COUNT, 0);
        all.put(CameraCharacteristics.STATISTICS_INFO_AVAILABLE_HOT_PIXEL_MAP_MODES, new boolean[] {false});
        all.put(CameraCharacteristics.SYNC_MAX_LATENCY, CameraMetadata.SYNC_MAX_LATENCY_UNKNOWN);
        return all;
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static Range<Integer>[] rates(int rate) {
        List<Range<Integer>> ranges = new ArrayList<>();
        for (int least : new TreeSet<>(List.of(Math.min(SLOW_RATE, rate), rate))) {
            ranges.add(new Range<>(least, rate));
        }
        return ranges.toArray(new Range[0]);
    }

    private static Map<CaptureRequest.Key<?>, Object> request(Eye eye, int template) {
        Map<CaptureRequest.Key<?>, Object> all = new LinkedHashMap<>();
        int rate = rate(eye);
        all.put(CaptureRequest.CONTROL_CAPTURE_INTENT, template);
        all.put(CaptureRequest.CONTROL_MODE, CameraMetadata.CONTROL_MODE_AUTO);
        all.put(CaptureRequest.CONTROL_AE_MODE, CameraMetadata.CONTROL_AE_MODE_ON);
        all.put(CaptureRequest.CONTROL_AE_LOCK, false);
        all.put(CaptureRequest.CONTROL_AE_ANTIBANDING_MODE, CameraMetadata.CONTROL_AE_ANTIBANDING_MODE_AUTO);
        all.put(CaptureRequest.CONTROL_AE_EXPOSURE_COMPENSATION, 0);
        all.put(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, new Range<>(rate, rate));
        all.put(CaptureRequest.CONTROL_AF_MODE, CameraMetadata.CONTROL_AF_MODE_OFF);
        all.put(CaptureRequest.CONTROL_AWB_MODE, CameraMetadata.CONTROL_AWB_MODE_AUTO);
        all.put(CaptureRequest.CONTROL_AWB_LOCK, false);
        all.put(CaptureRequest.CONTROL_EFFECT_MODE, 0);
        all.put(CaptureRequest.CONTROL_SCENE_MODE, 0);
        all.put(CaptureRequest.CONTROL_VIDEO_STABILIZATION_MODE, 0);
        all.put(CaptureRequest.CONTROL_ZOOM_RATIO, 1f);
        all.put(CaptureRequest.FLASH_MODE, 0);
        all.put(CaptureRequest.JPEG_QUALITY, (byte) 92);
        all.put(CaptureRequest.JPEG_ORIENTATION, 0);
        all.put(CaptureRequest.LENS_FOCAL_LENGTH, FOCAL_LENGTH);
        all.put(CaptureRequest.LENS_APERTURE, APERTURE);
        all.put(CaptureRequest.LENS_FOCUS_DISTANCE, 0f);
        all.put(CaptureRequest.LENS_OPTICAL_STABILIZATION_MODE, 0);
        all.put(CaptureRequest.NOISE_REDUCTION_MODE, 0);
        all.put(CaptureRequest.EDGE_MODE, 0);
        all.put(CaptureRequest.SCALER_CROP_REGION, whole(eye));
        all.put(CaptureRequest.STATISTICS_FACE_DETECT_MODE, 0);
        return all;
    }

    @SuppressWarnings("unchecked")
    private static <T> void put(CameraMetadataNative into, CameraCharacteristics.Key<T> key, Object value) {
        into.set(key, (T) value);
    }

    @SuppressWarnings("unchecked")
    private static <T> void put(CameraMetadataNative into, CaptureRequest.Key<T> key, Object value) {
        into.set(key, (T) value);
    }

    private static int[] numbers(List<Integer> list) {
        return list.stream().mapToInt(Integer::intValue).toArray();
    }
}
