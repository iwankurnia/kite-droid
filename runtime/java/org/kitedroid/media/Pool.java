package org.kitedroid.media;

import android.media.AudioFormat;
import android.media.MediaCodec;
import android.media.MediaDataSource;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.SoundPool;
import android.os.ParcelFileDescriptor;
import java.io.ByteArrayOutputStream;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Hidden;

/**
 * SoundPool's native methods: short sounds played through the desktop's PipeWire (docs/sound.md). The sounds
 * are read whole when loaded: WAV as it is, anything else (OGG, MP3) through our decoders, on a thread
 * of their own.
 */
public final class Pool {
    private static final int SAMPLE_LOADED = 1;
    private static final Hidden.Method<SoundPool, Void> LOADED = Hidden.method(
            SoundPool.class, "postEventFromNative", int.class, int.class, int.class, Object.class);
    private static final int MAX_SOUND_BYTES = 8 << 20;
    private static final int AHEAD_MS = 250;
    private static final float SLOWEST = 0.5f;
    private static final float FASTEST = 2;
    // What one decoded sound may take, as in Android: longer ones are cut there.
    private static final int MAX_DECODED_BYTES = 1 << 20;
    private static final int BAD_SOUND = -1;
    private static final long DECODE_WAIT_US = 10_000;
    private static final long DECODE_MOST_MS = 10_000;
    private static final int LOADER_REST_S = 5;
    private static final ThreadPoolExecutor LOADER = new ThreadPoolExecutor(1, 1, LOADER_REST_S,
            TimeUnit.SECONDS, new LinkedBlockingQueue<>(), work -> {
        Thread thread = new Thread(work, "sound pool loader");
        thread.setDaemon(true);
        return thread;
    });

    static {
        LOADER.allowCoreThreadTimeOut(true);
    }

    private static final Map<Object, Pool> POOLS = new HashMap<>();
    private static int lastSound;
    private static int lastStream;

    private final Map<Integer, Sound> sounds = new HashMap<>();
    // In the order they began.
    private final Map<Integer, Playing> streams = new LinkedHashMap<>();
    private int most = 1;
    private boolean muted;

    private Pool() {}

    private static Pool of(Object pool) {
        synchronized (POOLS) {
            return POOLS.computeIfAbsent(pool, key -> new Pool());
        }
    }

    private static synchronized int nextSound() {
        lastSound = lastSound >= 0x7ffffffe ? 1 : lastSound + 1;
        return lastSound;
    }

    private static synchronized int nextStream() {
        lastStream = lastStream >= 0x7ffffffe ? 1 : lastStream + 1;
        return lastStream;
    }

    private record Sound(byte[] data, int rate, int channels, int format, int bytes, int frames) {}

    private final class Playing implements Runnable {
        final int id;
        final Sound sound;
        final long stream;
        final ByteBuffer buffer;
        int loops;
        float left;
        float right;
        volatile boolean paused;
        volatile boolean stopped;
        volatile boolean ended;
        final int priority;
        int done;
        Thread thread;

        Playing(int id, Sound sound, int priority, int loops, float rate, float left, float right) {
            this.id = id;
            this.sound = sound;
            this.priority = priority;
            this.loops = loops;
            this.left = left;
            this.right = right;
            // The desktop's side brings any rate to the speaker's: faster is higher, as Android's is.
            int faster = Math.round(sound.rate() * Math.max(SLOWEST, Math.min(rate, FASTEST)));
            int frames = Math.max(sound.frames(), sound.rate() * AHEAD_MS / 1000);
            this.stream = Track.openStream(faster, sound.channels(), sound.format(), frames);
            this.buffer = ByteBuffer.allocateDirect(sound.data().length);
            this.buffer.put(sound.data());
            this.buffer.flip();
        }

        void start() {
            if (stream == 0) {
                ended = true;
                return;
            }
            Track.volumeStream(stream, muted ? 0 : left, muted ? 0 : right);
            int prefill = Math.min(sound.frames(), sound.rate() * AHEAD_MS / 1000);
            int wrote = Track.writeStream(stream, buffer, 0, prefill, false);
            done = Math.max(wrote, 0);
            Track.startStream(stream);
            thread = new Thread(this, "sound pool stream " + id);
            thread.setDaemon(true);
            thread.start();
        }

        @Override
        public void run() {
            int remaining = loops;
            while (!stopped) {
                if (paused) {
                    sleep(5);
                    continue;
                }
                int took = Track.writeStream(stream, buffer, done * sound.bytes(),
                        Math.min(sound.frames() - done, sound.rate() / 10), true);
                if (took <= 0) {
                    sleep(2);
                    continue;
                }
                done += took;
                if (done >= sound.frames()) {
                    done = 0;
                    if (remaining == 0) {
                        break;
                    }
                    if (remaining > 0) {
                        remaining--;
                    }
                }
            }
            Track.stopStream(stream);
            Track.closeStream(stream);
            ended = true;
            synchronized (Pool.this) {
                streams.remove(id);
            }
        }

        void pause() {
            paused = true;
            Track.pauseStream(stream);
        }

        void resume() {
            paused = false;
            Track.startStream(stream);
        }

        void stop() {
            stopped = true;
            Track.stopStream(stream);
        }

        void volume(float left, float right) {
            this.left = left;
            this.right = right;
            Track.volumeStream(stream, muted ? 0 : left, muted ? 0 : right);
        }
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
    }

    public static int native_setup(Object pool, int maxStreams, Object attributes, String opPackageName) {
        of(pool).most = Math.max(maxStreams, 1);
        return 0;
    }

    public static void native_release(Object pool) {
        Pool p;
        synchronized (POOLS) {
            p = POOLS.remove(pool);
        }
        if (p == null) {
            return;
        }
        synchronized (p) {
            for (Playing playing : p.streams.values()) {
                playing.stop();
            }
            p.streams.clear();
            p.sounds.clear();
        }
    }

    public static int _load(Object pool, FileDescriptor fd, long offset, long length, int priority) {
        Pool p = of(pool);
        byte[] data = read(fd, offset, length);
        if (data == null) {
            return 0;
        }
        int id = nextSound();
        LOADER.execute(() -> load(pool, p, id, data));
        return id;
    }

    private static void load(Object pool, Pool p, int id, byte[] data) {
        Sound sound = wav(data);
        if (sound == null) {
            sound = decoded(data);
        }
        synchronized (POOLS) {
            if (POOLS.get(pool) != p) {
                return;
            }
        }
        if (sound != null) {
            synchronized (p) {
                p.sounds.put(id, sound);
            }
        }
        // A game waits for this before it plays anything.
        LOADED.call((SoundPool) pool, SAMPLE_LOADED, id, sound != null ? 0 : BAD_SOUND, null);
    }

    /** A sound in any form our decoders know, or null. */
    private static Sound decoded(byte[] data) {
        MediaExtractor file = new MediaExtractor();
        MediaCodec codec = null;
        try {
            file.setDataSource(new Bytes(data));
            MediaFormat format = null;
            for (int i = 0; i < file.getTrackCount() && format == null; i++) {
                MediaFormat one = file.getTrackFormat(i);
                if (one.getString(MediaFormat.KEY_MIME).startsWith("audio/")) {
                    format = one;
                    file.selectTrack(i);
                }
            }
            if (format == null) {
                return null;
            }
            codec = MediaCodec.createDecoderByType(format.getString(MediaFormat.KEY_MIME));
            codec.configure(format, null, null, 0);
            codec.start();
            return decoded(file, codec);
        } catch (IOException | RuntimeException error) {
            System.out.println("sound pool: " + error);
            return null;
        } finally {
            if (codec != null) {
                codec.release();
            }
            file.release();
        }
    }

    private static Sound decoded(MediaExtractor file, MediaCodec codec) {
        ByteArrayOutputStream pcm = new ByteArrayOutputStream();
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        long end = System.nanoTime() + DECODE_MOST_MS * 1_000_000;
        boolean fed = false;
        while (pcm.size() < MAX_DECODED_BYTES && System.nanoTime() < end) {
            int in = fed ? -1 : codec.dequeueInputBuffer(0);
            if (in >= 0) {
                int size = file.readSampleData(codec.getInputBuffer(in), 0);
                fed = size < 0;
                codec.queueInputBuffer(in, 0, Math.max(size, 0), fed ? 0 : file.getSampleTime(),
                        fed ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                file.advance();
            }
            int out = codec.dequeueOutputBuffer(info, in >= 0 ? 0 : DECODE_WAIT_US);
            if (out < 0) {
                continue;
            }
            byte[] part = new byte[info.size];
            codec.getOutputBuffer(out).get(part);
            pcm.write(part, 0, part.length);
            codec.releaseOutputBuffer(out, false);
            if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                break;
            }
        }
        MediaFormat made = codec.getOutputFormat();
        int channels = made.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
        int format = made.getInteger(MediaFormat.KEY_PCM_ENCODING, AudioFormat.ENCODING_PCM_16BIT);
        int bytes = Track.bytesPerFrame(channels, format);
        int frames = Math.min(pcm.size(), MAX_DECODED_BYTES) / bytes;
        if (frames <= 0) {
            return null;
        }
        return new Sound(Arrays.copyOf(pcm.toByteArray(), frames * bytes),
                made.getInteger(MediaFormat.KEY_SAMPLE_RATE), channels, format, bytes, frames);
    }

    /** A file that was read already. */
    private static final class Bytes extends MediaDataSource {
        private final byte[] data;

        Bytes(byte[] data) {
            this.data = data;
        }

        @Override
        public int readAt(long at, byte[] into, int offset, int size) {
            if (at >= data.length) {
                return -1;
            }
            int took = (int) Math.min(size, data.length - at);
            System.arraycopy(data, (int) at, into, offset, took);
            return took;
        }

        @Override
        public long getSize() {
            return data.length;
        }

        @Override
        public void close() {}
    }

    private static byte[] read(FileDescriptor fd, long offset, long length) {
        if (length <= 0 || length > MAX_SOUND_BYTES) {
            return null;
        }
        try (ParcelFileDescriptor own = ParcelFileDescriptor.dup(fd);
                FileInputStream in = new ParcelFileDescriptor.AutoCloseInputStream(own)) {
            in.getChannel().position(offset);
            byte[] data = new byte[(int) length];
            int got = 0;
            while (got < data.length) {
                int took = in.read(data, got, data.length - got);
                if (took < 0) {
                    break;
                }
                got += took;
            }
            if (got == 0) {
                return null;
            }
            if (got == data.length) {
                return data;
            }
            byte[] shorter = new byte[got];
            System.arraycopy(data, 0, shorter, 0, got);
            return shorter;
        } catch (IOException error) {
            return null;
        }
    }

    /** The sound in a WAV file, or null if it is not one we can play. */
    private static Sound wav(byte[] data) {
        if (data.length < 44) {
            return null;
        }
        ByteBuffer file = ByteBuffer.wrap(data).order(ByteOrder.LITTLE_ENDIAN);
        if (file.getInt(0) != 0x46464952 || file.getInt(8) != 0x45564157) {
            return null;
        }
        int channels = 0;
        int rate = 0;
        int bits = 0;
        int kind = 0;
        int at = 12;
        int start = -1;
        int size = 0;
        while (at + 8 <= data.length) {
            int tag = file.getInt(at);
            int length = file.getInt(at + 4);
            int body = at + 8;
            if (length < 0 || body + length > data.length) {
                length = data.length - body;
            }
            if (tag == 0x20746d66 && length >= 16) {
                kind = file.getShort(body) & 0xffff;
                channels = file.getShort(body + 2) & 0xffff;
                rate = file.getInt(body + 4);
                bits = file.getShort(body + 14) & 0xffff;
            } else if (tag == 0x61746164) {
                start = body;
                size = length;
                break;
            }
            at = body + length + (length & 1);
        }
        if (start < 0 || channels < 1 || channels > 8 || rate <= 0) {
            return null;
        }
        int format;
        if (kind == 1 && bits == 8) {
            format = 3;
        } else if (kind == 1 && bits == 16) {
            format = 2;
        } else if (kind == 1 && bits == 24) {
            format = 21;
        } else if (kind == 1 && bits == 32) {
            format = 22;
        } else if (kind == 3 && bits == 32) {
            format = 4;
        } else {
            return null;
        }
        int bytes = Track.bytesPerFrame(channels, format);
        int frames = size / bytes;
        if (frames <= 0) {
            return null;
        }
        byte[] pcm = new byte[frames * bytes];
        System.arraycopy(data, start, pcm, 0, pcm.length);
        return new Sound(pcm, rate, channels, format, bytes, frames);
    }

    public static int _play(Object pool, int soundID, float leftVolume, float rightVolume, int priority,
            int loop, float rate, int playerIid) {
        Pool p = of(pool);
        Sound sound;
        synchronized (p) {
            sound = p.sounds.get(soundID);
        }
        if (sound == null) {
            return 0;
        }
        int id = nextStream();
        synchronized (p) {
            if (!p.makeRoom(priority)) {
                return 0;
            }
            Playing playing = p.new Playing(id, sound, priority, loop, rate, leftVolume, rightVolume);
            p.streams.put(id, playing);
            playing.start();
            if (playing.ended) {
                p.streams.remove(id);
                return 0;
            }
        }
        return id;
    }

    /** Ends the least important sound, the oldest of them, when as many play as the app asked for at most. */
    private boolean makeRoom(int priority) {
        while (streams.size() >= most) {
            Playing least = null;
            for (Playing one : streams.values()) {
                if (least == null || one.priority < least.priority) {
                    least = one;
                }
            }
            if (least.priority > priority) {
                return false;
            }
            streams.remove(least.id);
            least.stop();
        }
        return true;
    }

    public static void _setVolume(Object pool, int streamID, float leftVolume, float rightVolume) {
        Pool p = of(pool);
        Playing playing;
        synchronized (p) {
            playing = p.streams.get(streamID);
        }
        if (playing != null) {
            playing.volume(leftVolume, rightVolume);
        }
    }

    public static void _mute(Object pool, boolean muting) {
        Pool p = of(pool);
        synchronized (p) {
            p.muted = muting;
            for (Playing playing : p.streams.values()) {
                playing.volume(playing.left, playing.right);
            }
        }
    }

    public static boolean unload(Object pool, int soundID) {
        Pool p = of(pool);
        synchronized (p) {
            return p.sounds.remove(soundID) != null;
        }
    }

    public static void pause(Object pool, int streamID) {
        Pool p = of(pool);
        Playing playing;
        synchronized (p) {
            playing = p.streams.get(streamID);
        }
        if (playing != null) {
            playing.pause();
        }
    }

    public static void resume(Object pool, int streamID) {
        Pool p = of(pool);
        Playing playing;
        synchronized (p) {
            playing = p.streams.get(streamID);
        }
        if (playing != null) {
            playing.resume();
        }
    }

    public static void autoPause(Object pool) {
        Pool p = of(pool);
        synchronized (p) {
            for (Playing playing : p.streams.values()) {
                playing.pause();
            }
        }
    }

    public static void autoResume(Object pool) {
        Pool p = of(pool);
        synchronized (p) {
            for (Playing playing : p.streams.values()) {
                playing.resume();
            }
        }
    }

    public static void stop(Object pool, int streamID) {
        Pool p = of(pool);
        Playing playing;
        synchronized (p) {
            playing = p.streams.remove(streamID);
        }
        if (playing != null) {
            playing.stop();
        }
    }

    public static void setPriority(Object pool, int streamID, int priority) {}

    public static void setLoop(Object pool, int streamID, int loop) {
        Pool p = of(pool);
        Playing playing;
        synchronized (p) {
            playing = p.streams.get(streamID);
        }
        if (playing != null) {
            playing.loops = loop;
        }
    }

    public static void setRate(Object pool, int streamID, float rate) {}
}
