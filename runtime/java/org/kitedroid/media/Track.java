package org.kitedroid.media;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.PlaybackParams;
import android.media.VolumeShaper;
import android.os.Parcel;
import android.os.PersistableBundle;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Map;
import java.util.Timer;
import java.util.TimerTask;

/**
 * AudioTrack's native methods, answered by runtime/native/sound.c and the desktop's PipeWire
 * (docs/sound.md). Android's own Java keeps its states and its checks; only the sound is ours.
 */
public final class Track {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_audio.so";

    static {
        System.load(LIBRARY);
    }

    private static final int SUCCESS = 0;
    private static final int ERROR = -1;
    private static final int ERROR_DEAD_OBJECT = -6;
    private static final int ERROR_BAD_VALUE = -2;
    private static final int ERROR_INVALID_OPERATION = -3;
    private static final int MODE_STATIC = 0;
    // How much sound the app may write ahead of the ear.
    private static final int AHEAD_MS = 250;
    // A track that plays nothing for this long gives its stream back.
    private static final long IDLE_MS = 3000;
    // A waiting write looks for room again after this part of what may be written ahead: no gap comes of it,
    // and the processor sleeps longer than if it were called for each bit that was played.
    private static final int LOOKS = 5;

    private static final Map<Object, Track> TRACKS = Collections.synchronizedMap(new IdentityHashMap<>());
    private static final Timer IDLE = new Timer("sound idle", true);
    private static int lastSession;

    private final Object owner;
    private final int rate;
    private final int channels;
    private final int format;
    private final int bytes;
    private final int frames;
    private final int mode;
    private final int session;
    // Held by whoever writes, one at a time; taken before this track's own lock.
    private final Object pen = new Object();
    private ByteBuffer buffer;
    private long stream;
    private float left = 1;
    private float right = 1;
    private boolean playing;
    private boolean paused;
    private boolean released;
    private long written;
    private long heardBase;
    private int loopStart;
    private int loopEnd;
    private int loopCount;
    private TimerTask idle;

    private Track(Object owner, int rate, int channels, int format, int bytes, int frames, int mode,
            int session) {
        this.owner = owner;
        this.rate = rate;
        this.channels = channels;
        this.format = format;
        this.bytes = bytes;
        this.frames = frames;
        this.mode = mode;
        this.session = session;
    }

    static int bytesPerFrame(int channels, int format) {
        int each = format == 4 || format == 22 ? 4 : format == 3 ? 1 : format == 21 ? 3 : 2;
        return channels * each;
    }

    private static boolean known(int format) {
        return format == 2 || format == 3 || format == 4 || format == 21 || format == 22;
    }

    private static synchronized Track of(Object owner) {
        return TRACKS.get(owner);
    }

    private static synchronized int nextSession() {
        lastSession = lastSession >= 0x7ffffffe ? 1 : lastSession + 1;
        return lastSession;
    }

    /** Opens the stream on the app's connection, if it is not open. */
    private synchronized boolean open() {
        char[] why = new char[256];
        int connection;
        if (stream != 0) {
            return true;
        }
        if (released) {
            return false;
        }
        try {
            connection = Media.connection();
        } catch (IOException error) {
            return false;
        }
        stream = nativeOpen(connection, Media.name(), Media.icon(), rate, channels, format, frames);
        return stream != 0;
    }

    private synchronized void closeStream() {
        if (stream != 0) {
            heardBase += nativeHeard(stream);
            nativeClose(stream);
            stream = 0;
        }
    }

    private synchronized void idleLater() {
        if (idle != null) {
            idle.cancel();
        }
        idle = new TimerTask() {
            @Override
            public void run() {
                synchronized (Track.this) {
                    if (!playing && !released) {
                        closeStream();
                    }
                }
            }
        };
        IDLE.schedule(idle, IDLE_MS);
    }

    private synchronized void idleStop() {
        if (idle != null) {
            idle.cancel();
            idle = null;
        }
    }

    private long heard() {
        return heardBase + (stream != 0 ? nativeHeard(stream) : 0);
    }

    /**
     * Called with `pen`, and without this track's own lock while it waits for room: pausing and asking for
     * the position must not wait for a write.
     */
    private int writeFrames(ByteBuffer data, int offsetBytes, int count, boolean blocking) {
        int done = 0;
        while (done < count) {
            int took;
            synchronized (this) {
                if (released) {
                    return done > 0 ? done : ERROR_INVALID_OPERATION;
                }
                if (!open()) {
                    return done > 0 ? done : ERROR;
                }
                took = nativeWrite(stream, data, offsetBytes + done * bytes, count - done, false);
                if (took < 0) {
                    // The computer's sound was started anew: players make a new track at this answer.
                    return done > 0 ? done : ERROR_DEAD_OBJECT;
                }
                done += took;
                written += took;
                // Paused or stopped: Android's write returns what it wrote so far.
                if (done == count || !blocking || !playing) {
                    return done;
                }
                try {
                    wait(frames * 1000L / rate / LOOKS);
                } catch (InterruptedException error) {
                    Thread.currentThread().interrupt();
                    return done;
                }
            }
        }
        return done;
    }

    private ByteBuffer buffer() {
        if (buffer == null) {
            buffer = ByteBuffer.allocateDirect(frames * bytes).order(ByteOrder.LITTLE_ENDIAN);
        }
        return buffer;
    }

    // ---- Android's native methods ----

    public static int native_setup(Object track, Object weak, Object attributes, int[] sampleRates,
            Object channelMasks, int audioFormat, int bufferSizeInBytes, int mode, int[] sessionId,
            Parcel parcel, long nativeTrack, boolean offload, int encapsulationMode, Object tuner,
            String opPackageName, String codecProvenance) {
        int rate = sampleRates != null && sampleRates.length > 0 ? sampleRates[0] : 0;
        int channels = 2;
        int format = audioFormat;
        int bytes;
        int frames;
        int session;
        Track made;
        if (!known(format)) {
            return ERROR_BAD_VALUE;
        }
        if (channelMasks instanceof AudioFormat.ChannelMasks masks) {
            channels = masks.getChannelCount();
        }
        if (channels < 1 || channels > 8) {
            return ERROR_BAD_VALUE;
        }
        if (rate <= 0) {
            rate = 48000;
        }
        if (sampleRates != null && sampleRates.length > 0) {
            sampleRates[0] = rate;
        }
        bytes = bytesPerFrame(channels, format);
        frames = bufferSizeInBytes > 0 ? bufferSizeInBytes / bytes : 0;
        if (frames < rate * AHEAD_MS / 1000) {
            frames = rate * AHEAD_MS / 1000;
        }
        if (frames > (1 << 20)) {
            frames = 1 << 20;
        }
        session = sessionId != null && sessionId.length > 0 ? sessionId[0] : 0;
        if (session == 0) {
            session = nextSession();
            if (sessionId != null && sessionId.length > 0) {
                sessionId[0] = session;
            }
        }
        made = new Track(track, rate, channels, format, bytes, frames, mode, session);
        synchronized (TRACKS) {
            TRACKS.put(track, made);
        }
        return SUCCESS;
    }

    public static void native_finalize(Object track) {
        native_release(track);
    }

    public static void native_release(Object track) {
        Track t;
        synchronized (TRACKS) {
            t = TRACKS.remove(track);
        }
        if (t == null) {
            return;
        }
        synchronized (t) {
            t.released = true;
            t.playing = false;
            t.paused = false;
            t.notifyAll();
            t.idleStop();
            if (t.stream != 0) {
                nativeClose(t.stream);
                t.stream = 0;
            }
        }
    }

    public static void native_start(Object track) {
        Track t = of(track);
        if (t == null) {
            return;
        }
        synchronized (t) {
            if (t.released) {
                return;
            }
            t.idleStop();
            if (!t.open()) {
                return;
            }
            if (t.mode == MODE_STATIC && t.written > 0 && t.heard() >= t.written) {
                t.reload();
            }
            t.playing = true;
            t.paused = false;
            nativeStart(t.stream);
        }
    }

    public static void native_stop(Object track) {
        Track t = of(track);
        if (t == null) {
            return;
        }
        synchronized (t) {
            if (t.stream != 0) {
                nativeStop(t.stream);
            }
            t.playing = false;
            t.paused = false;
            if (t.mode == MODE_STATIC) {
                t.heardBase = 0;
            }
            t.notifyAll();
            t.idleLater();
        }
    }

    public static void native_pause(Object track) {
        Track t = of(track);
        if (t == null) {
            return;
        }
        synchronized (t) {
            if (t.stream != 0) {
                nativePause(t.stream);
            }
            t.playing = false;
            t.paused = true;
            t.notifyAll();
            t.idleLater();
        }
    }

    public static void native_flush(Object track) {
        Track t = of(track);
        if (t == null) {
            return;
        }
        synchronized (t) {
            if (t.stream != 0) {
                nativeFlush(t.stream);
            }
            t.written = 0;
            t.heardBase = 0;
            t.notifyAll();
        }
    }

    /** Puts the app's sound from there on, so many frames, into the room between. */
    private interface Copier {
        void copy(ByteBuffer into, int from, int count);
    }

    /**
     * An app's array, as much at a time as there is room for. Without waiting it takes what fits, and an app
     * that gives more than that gets the number back (VLC).
     */
    private int writeAll(int count, boolean blocking, Copier copier) {
        if (count <= 0) {
            return 0;
        }
        synchronized (pen) {
            int done = 0;
            while (done < count) {
                int part = Math.min(count - done, frames);
                ByteBuffer data = buffer();
                data.clear();
                copier.copy(data, done, part);
                int took = writeFrames(data, 0, part, blocking);
                if (took < 0) {
                    return done > 0 ? done : took;
                }
                done += took;
                if (took < part) {
                    break;
                }
            }
            return done;
        }
    }

    public static int native_write_byte(Object track, byte[] audioData, int offsetInBytes,
            int sizeInBytes, int audioFormat, boolean blocking) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        int done = t.writeAll(sizeInBytes / t.bytes, blocking, (into, from, count) ->
                into.put(audioData, offsetInBytes + from * t.bytes, count * t.bytes));
        return done < 0 ? done : done * t.bytes;
    }

    public static int native_write_short(Object track, short[] audioData, int offsetInShorts,
            int sizeInShorts, int audioFormat, boolean blocking) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        int done = t.writeAll(sizeInShorts / t.channels, blocking, (into, from, count) ->
                into.asShortBuffer().put(audioData, offsetInShorts + from * t.channels, count * t.channels));
        return done < 0 ? done : done * t.channels;
    }

    public static int native_write_float(Object track, float[] audioData, int offsetInFloats,
            int sizeInFloats, int audioFormat, boolean blocking) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        int done = t.writeAll(sizeInFloats / t.channels, blocking, (into, from, count) ->
                into.asFloatBuffer().put(audioData, offsetInFloats + from * t.channels, count * t.channels));
        return done < 0 ? done : done * t.channels;
    }

    public static int native_write_native_bytes(Object track, ByteBuffer audioData, int offsetInBytes,
            int sizeInBytes, int audioFormat, boolean blocking) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        synchronized (t.pen) {
            int done = t.writeFrames(audioData, offsetInBytes, sizeInBytes / t.bytes, blocking);
            return done < 0 ? done : done * t.bytes;
        }
    }

    public static int native_reload_static(Object track) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        synchronized (t) {
            t.reload();
            return SUCCESS;
        }
    }

    private void reload() {
        if (!open()) {
            return;
        }
        nativeFlush(stream);
        heardBase = 0;
        if (written > 0 && buffer != null) {
            int count = (int) Math.min(written, frames);
            nativeWrite(stream, buffer, 0, count, false);
        }
    }

    public static int native_get_buffer_size_frames(Object track) {
        Track t = of(track);
        return t == null ? 0 : t.frames;
    }

    public static int native_set_buffer_size_frames(Object track, int sizeInFrames) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        return sizeInFrames > 0 && sizeInFrames <= t.frames ? SUCCESS : ERROR_BAD_VALUE;
    }

    public static int native_get_buffer_capacity_frames(Object track) {
        Track t = of(track);
        return t == null ? 0 : t.frames;
    }

    public static void native_setVolume(Object track, float left, float right) {
        Track t = of(track);
        if (t == null) {
            return;
        }
        synchronized (t) {
            t.left = left;
            t.right = right;
            if (t.stream != 0) {
                nativeVolume(t.stream, left, right);
            }
        }
    }

    public static int native_set_playback_rate(Object track, int rate) {
        return SUCCESS;
    }

    public static int native_get_playback_rate(Object track) {
        return 1000;
    }

    public static void native_set_playback_params(Object track, PlaybackParams params) {}

    public static PlaybackParams native_get_playback_params(Object track) {
        return new PlaybackParams();
    }

    public static int native_set_marker_pos(Object track, int position) {
        return SUCCESS;
    }

    public static int native_get_marker_pos(Object track) {
        return 0;
    }

    public static int native_set_pos_update_period(Object track, int period) {
        return SUCCESS;
    }

    public static int native_get_pos_update_period(Object track) {
        return 0;
    }

    public static long native_get_written_frames_count(Object track) {
        Track t = of(track);
        if (t == null) {
            return 0;
        }
        synchronized (t) {
            return t.written;
        }
    }

    public static int native_set_position(Object track, int position) {
        return SUCCESS;
    }

    public static int native_get_position(Object track) {
        Track t = of(track);
        if (t == null) {
            return 0;
        }
        synchronized (t) {
            long heard = t.heard();
            if (t.mode == MODE_STATIC && t.frames > 0) {
                return (int) (heard % t.frames);
            }
            return (int) heard;
        }
    }

    public static int native_get_latency(Object track) {
        Track t = of(track);
        if (t == null) {
            return 0;
        }
        synchronized (t) {
            long ahead = t.written - t.heard();
            return ahead <= 0 ? 0 : (int) (ahead * 1000 / t.rate);
        }
    }

    public static int native_get_underrun_count(Object track) {
        Track t = of(track);
        if (t == null) {
            return 0;
        }
        synchronized (t) {
            return t.stream != 0 ? nativeGaps(t.stream) : 0;
        }
    }

    public static int native_get_flags(Object track) {
        return 0;
    }

    public static int native_get_timestamp(Object track, long[] timestamp) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        synchronized (t) {
            if (!t.playing) {
                return ERROR_INVALID_OPERATION;
            }
            timestamp[0] = t.heard();
            timestamp[1] = System.nanoTime();
            return SUCCESS;
        }
    }

    public static int native_set_loop(Object track, int start, int end, int count) {
        Track t = of(track);
        if (t == null) {
            return ERROR_INVALID_OPERATION;
        }
        synchronized (t) {
            t.loopStart = start;
            t.loopEnd = end;
            t.loopCount = count;
        }
        return SUCCESS;
    }

    public static int native_get_output_sample_rate(Object streamType, int stream) {
        return 48000;
    }

    public static int native_get_min_buff_size(Object streamType, int rate, int channels, int format) {
        if (rate <= 0 || channels <= 0 || !known(format)) {
            return ERROR_BAD_VALUE;
        }
        return rate / 25 * bytesPerFrame(channels, format);
    }

    public static int native_attachAuxEffect(Object track, int effectId) {
        return SUCCESS;
    }

    public static int native_setAuxEffectSendLevel(Object track, float level) {
        return SUCCESS;
    }

    public static boolean native_setOutputDevice(Object track, int deviceId) {
        return false;
    }

    public static int[] native_getRoutedDeviceIds(Object track) {
        return new int[0];
    }

    public static void native_enableDeviceCallback(Object track) {}

    public static void native_disableDeviceCallback(Object track) {}

    public static int native_applyVolumeShaper(Object track, VolumeShaper.Configuration configuration,
            VolumeShaper.Operation operation) {
        return SUCCESS;
    }

    public static VolumeShaper.State native_getVolumeShaperState(Object track, int id) {
        return null;
    }

    public static int native_setPresentation(Object track, int presentationId, int programId) {
        return SUCCESS;
    }

    public static int native_getPortId(Object track) {
        return 0;
    }

    public static void native_set_delay_padding(Object track, int delay, int padding) {}

    public static int native_set_audio_description_mix_level_db(Object track, float level) {
        return SUCCESS;
    }

    public static int native_get_audio_description_mix_level_db(Object track, float[] level) {
        return SUCCESS;
    }

    public static int native_set_dual_mono_mode(Object track, int mode) {
        return SUCCESS;
    }

    public static int native_get_dual_mono_mode(Object track, int[] mode) {
        return SUCCESS;
    }

    public static void native_setLogSessionId(Object track, String sessionId) {}

    public static int native_setStartThresholdInFrames(Object track, int threshold) {
        return SUCCESS;
    }

    public static int native_getStartThresholdInFrames(Object track) {
        return 0;
    }

    public static int native_getFlushWrittenFramesFromPositionSupport(Object type, int format, int rate,
            AudioFormat.ChannelMasks channelMasks, AudioAttributes attributes) {
        return 0;
    }

    public static long native_flushFromFrame(Object track, int frame, long timeout) {
        return ERROR;
    }

    public static void native_setPlayerIId(Object track, int id) {}

    public static PersistableBundle native_getMetrics(Object track) {
        return new PersistableBundle();
    }

    public static boolean native_is_direct_output_supported(Object type, int format, int rate,
            Object channelMasks, int content, int usage, int flags) {
        return false;
    }

    // ---- for SoundPool: a stream of its own, without Android's AudioTrack ----

    static long openStream(int rate, int channels, int format, int frames) {
        try {
            return nativeOpen(Media.connection(), Media.name(), Media.icon(), rate, channels, format, frames);
        } catch (IOException error) {
            return 0;
        }
    }

    static int writeStream(long stream, ByteBuffer data, int offsetBytes, int frames, boolean blocking) {
        return nativeWrite(stream, data, offsetBytes, frames, blocking);
    }

    static void startStream(long stream) {
        nativeStart(stream);
    }

    static void pauseStream(long stream) {
        nativePause(stream);
    }

    static void stopStream(long stream) {
        nativeStop(stream);
    }

    static void flushStream(long stream) {
        nativeFlush(stream);
    }

    static void volumeStream(long stream, float left, float right) {
        nativeVolume(stream, left, right);
    }

    static void closeStream(long stream) {
        nativeClose(stream);
    }

    // ---- runtime/native/sound.c ----

    /** Tells the native libraries (AAudio, OpenSL ES) which connection the app plays through. */
    static void rememberConnection(int fd, String name, String icon) {
        nativeConnection(fd, name, icon);
    }

    private static native void nativeConnection(int fd, String name, String icon);

    private static native long nativeOpen(int connection, String name, String icon, int rate, int channels,
            int format, int frames);

    private static native int nativeWrite(long stream, ByteBuffer data, int offsetBytes, int frames,
            boolean blocking);

    private static native void nativeStart(long stream);

    private static native void nativePause(long stream);

    private static native void nativeStop(long stream);

    private static native void nativeFlush(long stream);

    private static native void nativeVolume(long stream, float left, float right);

    private static native long nativeHeard(long stream);

    private static native int nativeGaps(long stream);

    private static native void nativeClose(long stream);
}
