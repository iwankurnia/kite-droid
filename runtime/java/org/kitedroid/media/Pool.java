package org.kitedroid.media;

import android.media.SoundPool;
import android.os.ParcelFileDescriptor;
import java.io.ByteArrayOutputStream;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.HashMap;
import java.util.Map;
import org.kitedroid.Hidden;

/**
 * SoundPool's native methods: short sounds played through the desktop's PipeWire (docs/sound.md). The sounds
 * are WAV files, read whole when loaded; a sound that is not WAV is not loaded.
 */
public final class Pool {
    private static final int SAMPLE_LOADED = 1;
    private static final Hidden.Method<SoundPool, Void> LOADED = Hidden.method(
            SoundPool.class, "postEventFromNative", int.class, int.class, int.class, Object.class);
    private static final int MAX_SOUND_BYTES = 8 << 20;
    private static final int AHEAD_MS = 250;

    private static final Map<Object, Pool> POOLS = new HashMap<>();
    private static int lastSound;
    private static int lastStream;

    private final Map<Integer, Sound> sounds = new HashMap<>();
    private final Map<Integer, Playing> streams = new HashMap<>();
    private boolean muted;

    private Pool() {}

    private static synchronized Pool of(Object pool) {
        return POOLS.computeIfAbsent(pool, key -> new Pool());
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
        int done;
        Thread thread;

        Playing(int id, Sound sound, int loops, float left, float right) {
            this.id = id;
            this.sound = sound;
            this.loops = loops;
            this.left = left;
            this.right = right;
            int frames = Math.max(sound.frames(), sound.rate() * AHEAD_MS / 1000);
            this.stream = Track.openStream(sound.rate(), sound.channels(), sound.format(), frames);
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
        of(pool);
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
        Sound sound = wav(data);
        if (sound == null) {
            return 0;
        }
        int id = nextSound();
        synchronized (p) {
            p.sounds.put(id, sound);
        }
        // A game waits for this before it plays anything.
        LOADED.call((SoundPool) pool, SAMPLE_LOADED, id, 0, null);
        return id;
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
        Playing playing = p.new Playing(id, sound, loop, leftVolume, rightVolume);
        synchronized (p) {
            p.streams.put(id, playing);
        }
        playing.start();
        return playing.ended ? 0 : id;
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
