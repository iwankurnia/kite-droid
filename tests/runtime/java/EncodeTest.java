package org.kitedroid.media;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.media.MediaMuxer;
import android.media.MediaRecorder;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import android.view.Surface;
import org.kitedroid.services.SystemContext;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Recording inside Android, called as an app calls it: MediaCodec's encoders and MediaMuxer write a made-up
 * tone as AAC and Opus and a made-up film as H.264 on the chip from an input surface; MediaRecorder records
 * sound and a film (M5.6, docs/media.md). KD_ENCODE_OUT says where the files go; tests/runtime/test_encode.py
 * reads them back.
 */
public final class EncodeTest {
    private static final int W = 160, H = 120, FRAMES = 12, FPS = 10, BARS = 8, BAR_W = 16, BAR_Y = 50;
    private static final int RATE = 48000;

    static {
        // What an app gets before its own code runs (AppStart's "sound" stage).
        Media.install();
    }

    private static File out() {
        String env = System.getenv("KD_ENCODE_OUT");
        File dir = new File(env != null ? env : "/data/encode");
        dir.mkdirs();
        return dir;
    }

    /** The test runner has no Application, so MediaRecorder gets the system's context instead. */
    private static Context context() {
        return SystemContext.get();
    }

    private static byte[] tone(int samples) {
        byte[] pcm = new byte[samples * 2];
        for (int i = 0; i < samples; i++) {
            short v = (short) (Math.sin(2 * Math.PI * 440 * i / RATE) * 12000);
            pcm[2 * i] = (byte) v;
            pcm[2 * i + 1] = (byte) (v >> 8);
        }
        return pcm;
    }

    private static void drawBars(Surface surface, int n) {
        Canvas canvas = surface.lockCanvas(null);
        assert canvas != null : "no canvas for the input surface";
        canvas.drawColor(Color.BLACK);
        Paint paint = new Paint();
        paint.setColor(Color.WHITE);
        for (int i = 0; i < BARS; i++) {
            if (((n >> i) & 1) != 0) {
                canvas.drawRect(i * BAR_W, BAR_Y, (i + 1) * BAR_W, BAR_Y + 20, paint);
            }
        }
        surface.unlockCanvasAndPost(canvas);
    }

    // --- the tests ---

    public void testTheListHasEncoders() {
        int count = MediaCodecList.getCodecCount();
        boolean aac = false, opus = false, avc = false;
        for (int i = 0; i < count; i++) {
            MediaCodecInfo info = MediaCodecList.getCodecInfoAt(i);
            if (!info.isEncoder()) {
                continue;
            }
            for (String type : info.getSupportedTypes()) {
                if (type.equals("audio/mp4a-latm")) {
                    aac = true;
                }
                if (type.equals("audio/opus")) {
                    opus = true;
                }
                if (type.equals("video/avc") && info.isHardwareAccelerated()) {
                    avc = true;
                }
            }
        }
        assert aac && opus : "aac=" + aac + " opus=" + opus;
        MediaCodecList list = new MediaCodecList(MediaCodecList.REGULAR_CODECS);
        String name = list.findEncoderForFormat(MediaFormat.createAudioFormat("audio/opus", RATE, 1));
        assert name != null && name.contains("opus") : name;
        String vname = list.findEncoderForFormat(MediaFormat.createVideoFormat("video/avc", W, H));
        if (avc) {
            assert vname != null && vname.contains("avc") : vname;
        } else {
            assert vname == null : vname;
        }
    }

    private static void recordTone(String mime, int format, String name) throws IOException {
        MediaCodec codec = MediaCodec.createEncoderByType(mime);
        MediaFormat f = MediaFormat.createAudioFormat(mime, RATE, 1);
        f.setInteger(MediaFormat.KEY_BIT_RATE, 64000);
        codec.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        codec.start();
        File file = new File(out(), name);
        FileOutputStream stream = new FileOutputStream(file);
        MediaMuxer muxer = new MediaMuxer(stream.getFD(), format);
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int track = -1;
        int total = RATE;
        int fed = 0;
        boolean ended = false;
        long deadline = System.nanoTime() + 20_000_000_000L;
        while (System.nanoTime() < deadline) {
            if (fed < total) {
                int i = codec.dequeueInputBuffer(10000);
                if (i >= 0) {
                    int n = Math.min(RATE / 50, total - fed);
                    byte[] pcm = tone(n);
                    ByteBuffer buf = codec.getInputBuffer(i);
                    buf.clear();
                    buf.put(pcm);
                    codec.queueInputBuffer(i, 0, pcm.length, fed * 1000000L / RATE, 0);
                    fed += n;
                }
            } else if (!ended) {
                int i = codec.dequeueInputBuffer(10000);
                if (i >= 0) {
                    codec.queueInputBuffer(i, 0, 0, total * 1000000L / RATE,
                            MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                    ended = true;
                }
            }
            int out = codec.dequeueOutputBuffer(info, 10000);
            if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                if (track < 0) {
                    track = muxer.addTrack(codec.getOutputFormat());
                    muxer.start();
                }
                continue;
            }
            if (out < 0) {
                continue;
            }
            if (info.size > 0) {
                ByteBuffer buf = codec.getOutputBuffer(out);
                buf.position(info.offset);
                buf.limit(info.offset + info.size);
                muxer.writeSampleData(track, buf, info);
            }
            boolean eos = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
            codec.releaseOutputBuffer(out, false);
            if (eos) {
                break;
            }
        }
        codec.stop();
        codec.release();
        muxer.stop();
        muxer.release();
        stream.close();
        assert track >= 0 : "no track was added";
    }

    public void testAToneIsRecorded() throws IOException {
        recordTone("audio/mp4a-latm", MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4, "tone-aac.m4a");
        recordTone("audio/opus", MediaMuxer.OutputFormat.MUXER_OUTPUT_OGG, "tone-opus.ogg");
        recordTone("audio/opus", MediaMuxer.OutputFormat.MUXER_OUTPUT_WEBM, "tone-opus.webm");
    }

    /** As most recording apps do it now: the encoder asks for each buffer and hands out each packet. */
    public void testAToneIsRecordedWithCallbacks() throws IOException, InterruptedException {
        final byte[] pcm = tone(RATE);
        final int part = 2 * 960;
        final int[] at = {0};
        final int[] track = {-1};
        final boolean[] asked = {false};
        final String[] wrong = {null};
        CountDownLatch done = new CountDownLatch(1);
        FileOutputStream stream = new FileOutputStream(new File(out(), "tone-async.m4a"));
        MediaMuxer muxer = new MediaMuxer(stream.getFD(), MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
        HandlerThread thread = new HandlerThread("encoder's callbacks");
        thread.start();
        // An app's thread has a looper; the test runner's has none.
        if (Looper.myLooper() == null) {
            Looper.prepare();
        }
        MediaCodec codec = MediaCodec.createEncoderByType("audio/mp4a-latm");
        codec.setCallback(new MediaCodec.Callback() {
            @Override
            public void onInputBufferAvailable(MediaCodec c, int index) {
                if (asked[0]) {
                    return;
                }
                int n = Math.min(part, pcm.length - at[0]);
                c.getInputBuffer(index).put(pcm, at[0], n);
                asked[0] = n == 0;
                c.queueInputBuffer(index, 0, n, at[0] / 2 * 1_000_000L / RATE,
                        asked[0] ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                at[0] += n;
            }

            @Override
            public void onOutputBufferAvailable(MediaCodec c, int index, MediaCodec.BufferInfo info) {
                if (track[0] < 0) {
                    wrong[0] = "a packet before the format";
                }
                if (info.size > 0) {
                    muxer.writeSampleData(track[0], c.getOutputBuffer(index), info);
                }
                c.releaseOutputBuffer(index, false);
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                    done.countDown();
                }
            }

            @Override
            public void onOutputFormatChanged(MediaCodec c, MediaFormat format) {
                track[0] = muxer.addTrack(format);
                muxer.start();
            }

            @Override
            public void onError(MediaCodec c, MediaCodec.CodecException error) {
                wrong[0] = String.valueOf(error);
                done.countDown();
            }
        }, new Handler(thread.getLooper()));
        MediaFormat f = MediaFormat.createAudioFormat("audio/mp4a-latm", RATE, 1);
        f.setInteger(MediaFormat.KEY_BIT_RATE, 64000);
        codec.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        codec.start();
        assert done.await(20, TimeUnit.SECONDS) : "no end: " + at[0] + " bytes given";
        assert wrong[0] == null : wrong[0];
        codec.stop();
        codec.release();
        muxer.stop();
        muxer.release();
        stream.close();
        thread.quit();
    }

    public void testAFilmIsRecorded() throws IOException {
        if (Encoder.chip("video/avc") == 0) {
            System.out.println("skip testAFilmIsRecorded: no chip encoder");
            return;
        }
        MediaCodec codec = MediaCodec.createEncoderByType("video/avc");
        MediaFormat f = MediaFormat.createVideoFormat("video/avc", W, H);
        f.setInteger(MediaFormat.KEY_BIT_RATE, 400000);
        f.setInteger(MediaFormat.KEY_FRAME_RATE, FPS);
        f.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 1);
        codec.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
        Surface surface = codec.createInputSurface();
        assert surface != null : "no input surface";
        codec.start();
        File file = new File(out(), "film.mp4");
        FileOutputStream stream = new FileOutputStream(file);
        MediaMuxer muxer = new MediaMuxer(stream.getFD(), MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int track = -1;
        boolean ended = false;
        long deadline = System.nanoTime() + 20_000_000_000L;
        for (int n = 0; n < FRAMES; n++) {
            drawBars(surface, n);
            // Drain what the encoder has ready.
            while (true) {
                int out = codec.dequeueOutputBuffer(info, 0);
                if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    if (track < 0) {
                        track = muxer.addTrack(codec.getOutputFormat());
                        muxer.start();
                    }
                    continue;
                }
                if (out < 0) {
                    break;
                }
                if (info.size > 0) {
                    ByteBuffer buf = codec.getOutputBuffer(out);
                    buf.position(info.offset);
                    buf.limit(info.offset + info.size);
                    muxer.writeSampleData(track, buf, info);
                }
                codec.releaseOutputBuffer(out, false);
            }
            try {
                Thread.sleep(1000 / FPS);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            }
        }
        codec.signalEndOfInputStream();
        while (System.nanoTime() < deadline) {
            int out = codec.dequeueOutputBuffer(info, 10000);
            if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                if (track < 0) {
                    track = muxer.addTrack(codec.getOutputFormat());
                    muxer.start();
                }
                continue;
            }
            if (out < 0) {
                continue;
            }
            if (info.size > 0) {
                ByteBuffer buf = codec.getOutputBuffer(out);
                buf.position(info.offset);
                buf.limit(info.offset + info.size);
                muxer.writeSampleData(track, buf, info);
            }
            boolean eos = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
            codec.releaseOutputBuffer(out, false);
            if (eos) {
                break;
            }
        }
        codec.stop();
        codec.release();
        muxer.stop();
        muxer.release();
        stream.close();
        assert track >= 0 : "no track was added";
    }

    public void testMediaRecorderRecordsSound() throws IOException {
        File file = new File(out(), "recorder.m4a");
        MediaRecorder recorder = new MediaRecorder(context());
        recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
        recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
        recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
        recorder.setAudioSamplingRate(RATE);
        recorder.setAudioChannels(1);
        recorder.setAudioEncodingBitRate(64000);
        recorder.setOutputFile(file.getAbsolutePath());
        recorder.prepare();
        recorder.start();
        try {
            Thread.sleep(1000);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
        recorder.stop();
        recorder.release();
        assert file.length() > 1000 : "the recording is empty";
    }

    public void testMediaRecorderRecordsAFilm() throws IOException {
        if (Encoder.chip("video/avc") == 0) {
            System.out.println("skip testMediaRecorderRecordsAFilm: no chip encoder");
            return;
        }
        File file = new File(out(), "recorder.mp4");
        MediaRecorder recorder = new MediaRecorder(context());
        recorder.setVideoSource(MediaRecorder.VideoSource.SURFACE);
        recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
        recorder.setVideoEncoder(MediaRecorder.VideoEncoder.H264);
        recorder.setVideoSize(W, H);
        recorder.setVideoFrameRate(FPS);
        recorder.setVideoEncodingBitRate(400000);
        recorder.setOutputFile(file.getAbsolutePath());
        recorder.prepare();
        Surface surface = recorder.getSurface();
        assert surface != null : "no surface from the recorder";
        recorder.start();
        for (int n = 0; n < FRAMES; n++) {
            drawBars(surface, n);
            try {
                Thread.sleep(1000 / FPS);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            }
        }
        try {
            Thread.sleep(200);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
        recorder.stop();
        recorder.release();
        assert file.length() > 1000 : "the recording is empty";
    }
}
