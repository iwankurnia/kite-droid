package org.kitedroid.media;

import android.hardware.Camera;
import android.os.Parcel;
import android.os.PersistableBundle;
import android.view.Surface;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Map;
import org.kitedroid.Hidden;
import org.kitedroid.camera.OldCamera;

/**
 * MediaRecorder's native methods: the encoder and the muxer of M5.6 behind Android's recording API
 * (docs/media.md). Sound is Opus or AAC, pictures are H.264 or HEVC on the graphics chip from a surface.
 * Sound comes from the {@link Microphone}.
 */
public final class Recorder {
    /** MediaRecorder.VideoSource.CAMERA */
    private static final int FROM_CAMERA = 1;
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_encode.so";

    static {
        System.load(LIBRARY);
    }

    private static final Hidden.Method<FileDescriptor, Integer> FD_INT = Hidden.method(
            FileDescriptor.class, "getInt$");
    private static final Map<Object, Recorder> RECORDERS =
            Collections.synchronizedMap(new IdentityHashMap<>());

    // Android's constants.
    private static final int VIDEO_SOURCE_SURFACE = 2;
    private static final int OUTPUT_MPEG_4 = 2;
    private static final int OUTPUT_THREE_GPP = 1;
    private static final int OUTPUT_WEBM = 9;
    private static final int OUTPUT_OGG = 11;
    private static final int AUDIO_AAC = 3;
    private static final int AUDIO_HE_AAC = 4;
    private static final int AUDIO_AAC_ELD = 5;
    private static final int AUDIO_OPUS = 7;
    private static final int VIDEO_H264 = 2;
    private static final int VIDEO_HEVC = 5;

    private int audioSource = -1;
    private int videoSource = -1;
    private int outputFormat = -1;
    private int audioEncoder = -1;
    private int videoEncoder = -1;
    private int width;
    private int height;
    private int frameRate = 30;
    private int sampleRate = 48000;
    private int channels = 1;
    private long audioBitrate;
    private long videoBitrate;
    private int orientation;
    private int maxDurationMs;
    private long maxFileSize;
    private int fd = -1;
    private long mux;
    private Encoder audioEnc;
    private Encoder videoEnc;
    /** The old interface's camera, whose pictures are to be recorded, or null. */
    @SuppressWarnings("deprecation")
    private Camera camera;
    private int audioTrack = -1;
    private int videoTrack = -1;
    private boolean prepared;
    private boolean started;
    private volatile boolean paused;
    private volatile boolean running;
    private Thread worker;
    private long fedSamples;
    private long startNs;

    private static final int FOR_TALKING = 7;  // MediaRecorder.AudioSource.VOICE_COMMUNICATION
    private Microphone microphone;
    private ByteBuffer heard;

    private Recorder() {}

    private static Recorder of(Object self) {
        synchronized (RECORDERS) {
            Recorder r = RECORDERS.get(self);
            if (r == null) {
                r = new Recorder();
                RECORDERS.put(self, r);
            }
            return r;
        }
    }

    private static String audioMime(int encoder) {
        switch (encoder) {
            case AUDIO_AAC:
            case AUDIO_HE_AAC:
            case AUDIO_AAC_ELD:
                return "audio/mp4a-latm";
            case AUDIO_OPUS:
                return "audio/opus";
            default:
                return null;
        }
    }

    private static String videoMime(int encoder) {
        switch (encoder) {
            case VIDEO_H264:
                return "video/avc";
            case VIDEO_HEVC:
                return "video/hevc";
            default:
                return null;
        }
    }

    private static int muxerFormat(int format) {
        switch (format) {
            case OUTPUT_MPEG_4:
                return 0;
            case OUTPUT_WEBM:
                return 1;
            case OUTPUT_THREE_GPP:
                return 2;
            case OUTPUT_OGG:
                return 4;
            default:
                return -1;
        }
    }

    /** The camera's pictures go into the film, or no longer. */
    private void film(boolean on) {
        if (camera != null && videoSource == FROM_CAMERA && videoEnc != null) {
            OldCamera.record(camera, on ? videoEnc.inputSurface() : null, width, height);
        }
    }

    private void closeAll() {
        film(false);
        running = false;
        Thread t = worker;
        worker = null;
        if (t != null && t != Thread.currentThread()) {
            try {
                t.join(2000);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            }
        }
        if (microphone != null) {
            microphone.close();
            microphone = null;
        }
        if (audioEnc != null) {
            audioEnc.close();
            audioEnc = null;
        }
        if (videoEnc != null) {
            videoEnc.close();
            videoEnc = null;
        }
        if (mux != 0) {
            Muxer.nativeMuxClose(mux);
            mux = 0;
        }
        if (fd >= 0) {
            nativeRecCloseFd(fd);
            fd = -1;
        }
        audioTrack = -1;
        videoTrack = -1;
        prepared = false;
        started = false;
        paused = false;
    }

    private void writeReady() {
        ByteBuffer info = ByteBuffer.allocateDirect(8 * 8).order(ByteOrder.nativeOrder());
        for (int which = 0; which < 2; which++) {
            Encoder enc = which == 0 ? audioEnc : videoEnc;
            int track = which == 0 ? audioTrack : videoTrack;
            if (enc == null || enc.handle == 0) {
                continue;
            }
            while (true) {
                int n = enc.get(info, 0, 2 * 1024 * 1024);
                info.position(0);
                long[] v = new long[8];
                info.asLongBuffer().get(v);
                if (v[0] == 1) {
                    break;
                }
                if (v[0] == 2) {
                    break;
                }
                if (v[0] == 3) {
                    break;
                }
                if (n < 0) {
                    break;
                }
                ByteBuffer out = enc.output(0, n);
                if (out == null) {
                    break;
                }
                int flags = (which == 1 && (v[2] & 1) != 0) ? 1 : 0;
                Muxer.nativeMuxWrite(mux, track, out, 0, n, v[1], flags);
            }
        }
    }

    /** What the microphone hears, or silence where there is no sound at all. */
    private void feedSound() {
        if (audioEnc == null) {
            return;
        }
        if (microphone != null) {
            feedMicrophone();
            return;
        }
        long now = System.nanoTime();
        long want = (now - startNs) * sampleRate / 1_000_000_000L;
        int chunk = sampleRate / 50;  // 20 ms
        if (want - fedSamples > sampleRate) {
            fedSamples = want - sampleRate;  // do not run far ahead after a pause
        }
        while (fedSamples + chunk <= want) {
            ByteBuffer silence = ByteBuffer.allocateDirect(chunk * channels * 2);
            long pts = fedSamples * 1_000_000L / sampleRate;
            audioEnc.send(silence, chunk * channels * 2, pts, false);
            fedSamples += chunk;
        }
    }

    private void feedMicrophone() {
        int chunk = sampleRate / 50;  // 20 ms
        int got;
        do {
            got = microphone.read(heard, chunk, false);
            if (got > 0) {
                audioEnc.send(heard, got * channels * 2, fedSamples * 1_000_000L / sampleRate, false);
                fedSamples += got;
            }
        } while (got == chunk);
    }

    private void loop() {
        while (running) {
            try {
                if (!paused) {
                    feedSound();
                }
                writeReady();
                Thread.sleep(10);
            } catch (InterruptedException error) {
                break;
            } catch (RuntimeException error) {
                break;
            }
        }
        // Send what is left and write the last packets.
        try {
            if (audioEnc != null) {
                feedSound();
                audioEnc.end();
            }
            if (videoEnc != null) {
                videoEnc.end();
            }
            for (int i = 0; i < 50; i++) {
                writeReady();
                Thread.sleep(5);
            }
        } catch (InterruptedException | RuntimeException error) {
            // The recording stops with what it has.
        }
    }

    // ---- Android's native methods ----

    public static void native_init(Object clazz) {}

    public static void native_setup(Object self, Object recorder, String packageName, Parcel parcel) {
        of(self);
    }

    public static void setAudioSource(Object self, int source) {
        of(self).audioSource = source;
    }

    public static void setVideoSource(Object self, int source) {
        of(self).videoSource = source;
    }

    public static void setOutputFormat(Object self, int format) {
        of(self).outputFormat = format;
    }

    public static void setAudioEncoder(Object self, int encoder) {
        of(self).audioEncoder = encoder;
    }

    public static void setVideoEncoder(Object self, int encoder) {
        of(self).videoEncoder = encoder;
    }

    public static void setVideoSize(Object self, int width, int height) {
        Recorder r = of(self);
        r.width = width;
        r.height = height;
    }

    public static void setVideoFrameRate(Object self, int rate) {
        of(self).frameRate = rate;
    }

    public static void setMaxDuration(Object self, int ms) {
        of(self).maxDurationMs = ms;
    }

    public static void setMaxFileSize(Object self, long bytes) {
        of(self).maxFileSize = bytes;
    }

    public static void setParameter(Object self, String parameter) {
        Recorder r = of(self);
        if (parameter == null || !parameter.contains("=")) {
            return;
        }
        String key = parameter.substring(0, parameter.indexOf('='));
        String value = parameter.substring(parameter.indexOf('=') + 1);
        try {
            switch (key) {
                case "audio-param-sampling-rate" -> r.sampleRate = Integer.parseInt(value);
                case "audio-param-number-of-channels" -> r.channels = Integer.parseInt(value);
                case "audio-param-encoding-bitrate" -> r.audioBitrate = Long.parseLong(value);
                case "video-param-encoding-bitrate" -> r.videoBitrate = Long.parseLong(value);
                case "video-param-i-frames-interval" -> r.frameRate = r.frameRate;
                case "video-param-rotation-angle-degrees" -> r.orientation = Integer.parseInt(value);
                default -> {}
            }
        } catch (NumberFormatException error) {
            // A parameter we do not know the shape of is left out.
        }
    }

    public static void _setOutputFile(Object self, FileDescriptor descriptor) throws IOException {
        Recorder r = of(self);
        int raw = FD_INT.call(descriptor);
        int dup = nativeRecDupFd(raw);
        if (dup < 0) {
            throw new IOException("the output file is not open");
        }
        if (r.fd >= 0) {
            nativeRecCloseFd(r.fd);
        }
        r.fd = dup;
    }

    public static void _setNextOutputFile(Object self, FileDescriptor descriptor) {}

    public static void _prepare(Object self) throws IOException {
        Recorder r = of(self);
        if (r.fd < 0) {
            throw new IOException("no output file");
        }
        int format = muxerFormat(r.outputFormat);
        if (format < 0) {
            throw new IOException("no muxer for output format " + r.outputFormat);
        }
        r.mux = Muxer.nativeMuxOpen(r.fd, format);
        if (r.mux == 0) {
            throw new IOException("no muxer: " + Muxer.nativeMuxProblem());
        }
        boolean any = false;
        String am = r.audioSource >= 0 && r.audioEncoder >= 0 ? audioMime(r.audioEncoder) : null;
        if (am != null) {
            r.audioEnc = Encoder.openAudio(am, r.sampleRate, r.channels, r.audioBitrate);
            byte[] extra = r.audioEnc.extra();
            long[] opts = {r.sampleRate, r.channels, 0, r.audioBitrate};
            r.audioTrack = Muxer.nativeMuxTrack(r.mux, am, opts, extra, extra.length);
            if (r.audioTrack < 0) {
                throw new IOException("no sound track: " + Muxer.nativeMuxProblem());
            }
            any = true;
        }
        String vm = r.videoSource >= 0 && r.videoEncoder >= 0 ? videoMime(r.videoEncoder) : null;
        if (vm != null) {
            if (r.width <= 0 || r.height <= 0) {
                throw new IOException("the video's size is not set");
            }
            r.videoEnc = Encoder.openVideo(vm, r.width, r.height, r.videoBitrate, r.frameRate, true, 0, 0);
            byte[] extra = r.videoEnc.extra();
            long[] opts = {r.width, r.height, r.orientation, r.videoBitrate};
            r.videoTrack = Muxer.nativeMuxTrack(r.mux, vm, opts, extra, extra.length);
            if (r.videoTrack < 0) {
                throw new IOException("no picture track: " + Muxer.nativeMuxProblem());
            }
            any = true;
        }
        if (!any) {
            throw new IOException("no sound or picture to record");
        }
        r.prepared = true;
    }

    public static void start(Object self) {
        Recorder r = of(self);
        if (!r.prepared || r.started) {
            throw new IllegalStateException("the recorder is not ready");
        }
        if (Muxer.nativeMuxStart(r.mux) != 0) {
            throw new IllegalStateException("the muxer would not start: " + Muxer.nativeMuxProblem());
        }
        r.startNs = System.nanoTime();
        r.fedSamples = 0;
        if (r.audioEnc != null) {
            r.audioEnc.start();
            if (r.microphone == null) {
                r.microphone = Microphone.open(r.sampleRate, r.channels, 2, r.sampleRate / 2,
                        r.audioSource == FOR_TALKING);
                r.heard = ByteBuffer.allocateDirect(r.sampleRate / 50 * r.channels * 2);
            }
            if (r.microphone != null) {
                r.microphone.start();
            }
        }
        if (r.videoEnc != null) {
            r.videoEnc.start();
        }
        r.running = true;
        r.started = true;
        r.paused = false;
        r.worker = new Thread(r::loop, "media recorder");
        r.worker.setDaemon(true);
        r.worker.start();
        r.film(true);
    }

    public static void stop(Object self) {
        Recorder r = of(self);
        if (!r.started) {
            throw new IllegalStateException("the recorder is not recording");
        }
        r.film(false);
        r.running = false;
        Thread t = r.worker;
        r.worker = null;
        if (t != null && t != Thread.currentThread()) {
            try {
                t.join(5000);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            }
        }
        r.started = false;
        if (r.microphone != null) {
            r.microphone.close();
            r.microphone = null;
        }
        if (r.mux != 0) {
            if (Muxer.nativeMuxStop(r.mux) != 0) {
                throw new IllegalStateException("the muxer would not stop: " + Muxer.nativeMuxProblem());
            }
        }
    }

    public static void pause(Object self) {
        Recorder r = of(self);
        r.paused = true;
        if (r.microphone != null) {
            r.microphone.stop();
        }
    }

    public static void resume(Object self) {
        Recorder r = of(self);
        // Starting drops what was heard meanwhile.
        if (r.microphone != null) {
            r.microphone.start();
        }
        r.paused = false;
    }

    public static void native_reset(Object self) {
        Recorder r = of(self);
        r.closeAll();
        r.audioSource = -1;
        r.videoSource = -1;
        r.outputFormat = -1;
        r.audioEncoder = -1;
        r.videoEncoder = -1;
        r.width = 0;
        r.height = 0;
        r.frameRate = 30;
        r.sampleRate = 48000;
        r.channels = 1;
        r.audioBitrate = 0;
        r.videoBitrate = 0;
        r.orientation = 0;
    }

    public static void native_release(Object self) {
        Recorder r;
        synchronized (RECORDERS) {
            r = RECORDERS.remove(self);
        }
        if (r != null) {
            r.closeAll();
        }
    }

    public static void native_finalize(Object self) {
        native_release(self);
    }

    public static int getMaxAmplitude(Object self) {
        return 0;
    }

    @SuppressWarnings("deprecation")
    public static void setCamera(Object self, Camera camera) {
        of(self).camera = camera;
    }

    public static Surface getSurface(Object self) {
        Recorder r = of(self);
        if (r.videoEnc == null) {
            return null;
        }
        return r.videoEnc.inputSurface();
    }

    public static void native_setInputSurface(Object self, Surface surface) {}

    public static void setPrivacySensitive(Object self, boolean sensitive) {}

    public static boolean isPrivacySensitive(Object self) {
        return false;
    }

    public static boolean native_setInputDevice(Object self, int device) {
        return false;
    }

    public static int[] native_getRoutedDeviceIds(Object self) {
        return new int[0];
    }

    public static void native_enableDeviceCallback(Object self, boolean enabled) {}

    public static int native_getActiveMicrophones(Object self, ArrayList<?> list) {
        return 0;
    }

    public static int native_setPreferredMicrophoneDirection(Object self, int direction) {
        return 0;
    }

    public static int native_setPreferredMicrophoneFieldDimension(Object self, float dimension) {
        return 0;
    }

    public static int native_getPortId(Object self) {
        return 0;
    }

    public static PersistableBundle native_getMetrics(Object self) {
        return null;
    }

    static native int nativeRecDupFd(int fd);

    static native void nativeRecCloseFd(int fd);
}
