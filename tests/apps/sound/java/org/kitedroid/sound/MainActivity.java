package org.kitedroid.sound;

import android.app.Activity;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioRecord;
import android.media.AudioTimestamp;
import android.media.AudioTrack;
import android.media.MediaCodec;
import android.media.MediaExtractor;
import android.media.MediaRecorder;
import android.media.SoundPool;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;
import java.io.IOException;
import java.nio.ByteOrder;
import java.nio.ShortBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Plays a 440 Hz tone: through AudioTrack for ten seconds (the default), or through AAudio or OpenSL ES for
 * three seconds when the file "mode" in its own folder says so. It says what the track told it.
 */
public class MainActivity extends Activity {
    private static final String TAG = "sound";
    private static final int RATE = 48000;
    private static final int SECONDS = 10;
    private static final int SHORT_SECONDS = 3;
    private static final double TONE = 440.0;
    private static final Path HOME = Path.of("/data/user/0/org.kitedroid.sound");
    private static final Path LIBRARY = Path.of("/data/app/org.kitedroid.sound/lib/x86_64/libsound.so");

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(new TextView(this));
        Thread player = new Thread(this::play, "player");
        player.start();
    }

    private String mode() {
        try {
            Path file = HOME.resolve("mode");
            if (Files.exists(file)) {
                return Files.readString(file, StandardCharsets.UTF_8).trim();
            }
        } catch (IOException error) {
            Log.i(TAG, "no mode: " + error);
        }
        return "track";
    }

    /** Records one second through AudioRecord or AAudio and says its pitch and its loudest sample. */
    private void record(String mode) {
        short[] heard = new short[RATE];
        if (mode.equals("record-film")) {
            recorder(heard);
        } else if (mode.equals("record-aaudio")) {
            System.load(LIBRARY.toString());
            Log.i(TAG, "frames " + Native.aaudioRecord(heard));
        } else {
            AudioRecord record = new AudioRecord(MediaRecorder.AudioSource.MIC, RATE,
                    AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, RATE);
            record.startRecording();
            // The microphone is opened after the recording starts.
            record.read(heard, 0, RATE / 2);
            int got = 0;
            while (got < RATE) {
                int took = record.read(heard, got, RATE - got);
                if (took <= 0) {
                    break;
                }
                got += took;
            }
            record.stop();
            record.release();
            Log.i(TAG, "frames " + got);
        }
        int crossings = 0;
        int loud = 0;
        for (int i = 1; i < heard.length; i++) {
            crossings += heard[i - 1] <= 0 && heard[i] > 0 ? 1 : 0;
            loud = Math.max(loud, Math.abs(heard[i]));
        }
        Log.i(TAG, "heard " + crossings + " " + loud);
        Log.i(TAG, "done");
    }

    /** Two seconds through MediaRecorder into a file, then one second of it, half a second in, unpacked. */
    private void recorder(short[] heard) {
        String file = HOME.resolve("heard.mp4").toString();
        try {
            MediaRecorder recorder = new MediaRecorder(this);
            recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
            recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            recorder.setAudioSamplingRate(RATE);
            recorder.setOutputFile(file);
            recorder.prepare();
            recorder.start();
            Thread.sleep(2500);
            recorder.stop();
            recorder.release();
            unpack(file, heard);
        } catch (IOException | InterruptedException error) {
            Log.i(TAG, "no film: " + error);
        }
    }

    private void unpack(String file, short[] heard) throws IOException {
        MediaExtractor film = new MediaExtractor();
        film.setDataSource(file);
        film.selectTrack(0);
        MediaCodec codec = MediaCodec.createDecoderByType("audio/mp4a-latm");
        codec.configure(film.getTrackFormat(0), null, null, 0);
        codec.start();
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int skip = RATE / 2;
        int got = 0;
        boolean ended = false;
        long until = System.nanoTime() + 10_000_000_000L;
        while (got < heard.length && !ended && System.nanoTime() < until) {
            int in = codec.dequeueInputBuffer(1000);
            if (in >= 0) {
                int size = film.readSampleData(codec.getInputBuffer(in), 0);
                codec.queueInputBuffer(in, 0, Math.max(size, 0), film.getSampleTime(),
                        size < 0 ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                film.advance();
            }
            int out = codec.dequeueOutputBuffer(info, 1000);
            if (out >= 0) {
                ShortBuffer samples =
                        codec.getOutputBuffer(out).order(ByteOrder.nativeOrder()).asShortBuffer();
                for (int i = 0; i < info.size / 2 && got < heard.length; i++) {
                    if (skip > 0) {
                        skip--;
                    } else {
                        heard[got++] = samples.get(i);
                    }
                }
                ended = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                codec.releaseOutputBuffer(out, false);
            }
        }
        codec.release();
        film.release();
        Log.i(TAG, "frames " + got);
    }

    private void play() {
        String mode = mode();
        if (mode.startsWith("record")) {
            record(mode);
            return;
        }
        if (mode.equals("aaudio") || mode.equals("opensl")) {
            System.load(LIBRARY.toString());
            int frames = mode.equals("aaudio")
                    ? Native.aaudioTone(RATE, (int) TONE, SHORT_SECONDS)
                    : Native.openslTone(RATE, (int) TONE, SHORT_SECONDS);
            Log.i(TAG, mode + " " + frames);
            Log.i(TAG, "done");
            return;
        }
        if (mode.startsWith("pool ")) {
            pool(HOME.resolve(mode.substring(5)).toString());
            return;
        }
        AudioManager manager = (AudioManager) getSystemService(AUDIO_SERVICE);
        AudioFocusRequest request = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build())
                .build();
        int focus = manager.requestAudioFocus(request);
        Log.i(TAG, "focus " + focus + " volume " + manager.getStreamVolume(AudioManager.STREAM_MUSIC)
                + " of " + manager.getStreamMaxVolume(AudioManager.STREAM_MUSIC));
        int bytes = 2 * 2;
        int frames = RATE / 10;
        AudioTrack track = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build())
                .setAudioFormat(new AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                        .build())
                .setBufferSizeInBytes(frames * bytes)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build();
        Log.i(TAG, "state " + track.getState() + " rate " + track.getSampleRate()
                + " buffer " + track.getBufferSizeInFrames());
        short[] block = new short[frames * 2];
        double step = 2 * Math.PI * TONE / RATE;
        for (int i = 0; i < frames; i++) {
            short value = (short) (12000 * Math.sin(step * i));
            block[2 * i] = value;
            block[2 * i + 1] = value;
        }
        track.play();
        int total = RATE * SECONDS;
        int written = 0;
        while (written < total) {
            int took = track.write(block, 0, block.length, AudioTrack.WRITE_BLOCKING);
            if (took <= 0) {
                Log.i(TAG, "write stopped at " + written + ": " + took);
                break;
            }
            written += took / 2;
        }
        AudioTimestamp stamp = new AudioTimestamp();
        boolean timed = track.getTimestamp(stamp);
        Log.i(TAG, "played " + written + " position " + track.getPlaybackHeadPosition()
                + " timestamp " + timed + (timed ? " at " + stamp.framePosition : ""));
        track.stop();
        Log.i(TAG, "stopped");
        // The track is still open: its stream must close by itself after three seconds of silence.
        try {
            Thread.sleep(8000);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
        track.release();
        manager.abandonAudioFocusRequest(request);
        Log.i(TAG, "done");
    }

    /** As a game: loads a short sound and plays it three times in a row once it is told it is ready. */
    private void pool(String file) {
        SoundPool pool = new SoundPool.Builder().setMaxStreams(2).build();
        CountDownLatch loaded = new CountDownLatch(1);
        pool.setOnLoadCompleteListener((from, sound, status) -> {
            Log.i(TAG, "pool loaded " + status);
            Log.i(TAG, "pool plays " + (from.play(sound, 1, 1, 0, 2, 1) != 0));
            loaded.countDown();
        });
        pool.load(file, 1);
        try {
            loaded.await(10, TimeUnit.SECONDS);
            Thread.sleep(SHORT_SECONDS * 1000 + 500);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
        pool.release();
        Log.i(TAG, "done");
    }
}
