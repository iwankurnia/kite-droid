package org.kitedroid.media;

import android.media.AudioFormat;
import android.media.AudioTimestamp;
import android.os.Parcel;
import android.os.PersistableBundle;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.IdentityHashMap;
import java.util.Map;

/**
 * AudioRecord's native methods, on the desktop's microphone (docs/sound.md). Android's own Java keeps its
 * states and its checks; only the sound is ours.
 */
public final class Recording {
    private static final int SUCCESS = 0;
    private static final int ERROR = -1;
    private static final int ERROR_BAD_VALUE = -2;
    private static final int ERROR_INVALID_OPERATION = -3;
    private static final int ERROR_DEAD_OBJECT = -6;
    // MediaRecorder.AudioSource.VOICE_COMMUNICATION, and the part of the attributes that says it.
    private static final int FOR_TALKING = 7;
    private static final int CHUNK = 4096;

    private static final Map<Object, Recording> ALL = new IdentityHashMap<>();
    private static int lastSession;

    private final int rate;
    private final int channels;
    private final int format;
    private final int bytes;
    private final int frames;
    private Microphone microphone;
    private ByteBuffer buffer;
    private volatile boolean recording;
    private long read;

    private Recording(int rate, int channels, int format, int frames) {
        this.rate = rate;
        this.channels = channels;
        this.format = format;
        this.frames = frames;
        this.bytes = Track.bytesPerFrame(channels, format);
    }

    private static synchronized Recording of(Object owner) {
        return ALL.get(owner);
    }

    private static boolean known(int format) {
        return format == 2 || format == 3 || format == 4 || format == 21 || format == 22;
    }

    public static int native_get_min_buff_size(int rate, int channels, int format) {
        if (rate < 4000 || rate > 192000 || channels < 1 || channels > 8 || !known(format)) {
            return 0;
        }
        // 20 ms, as a phone's recorder asks at least.
        return rate / 50 * Track.bytesPerFrame(channels, format);
    }

    public static int native_setup(Object record, Object weak, Object attributes, int[] sampleRate,
            Object channelMasks, int audioFormat, int bufferSizeInBytes, int[] sessionId, Parcel parcel,
            long nativeRecord, int halFlags, int micDirection) {
        int rate = sampleRate != null && sampleRate.length > 0 && sampleRate[0] > 0 ? sampleRate[0] : 48000;
        int channels = channelMasks instanceof AudioFormat.ChannelMasks masks ? masks.getChannelCount() : 1;
        int format = audioFormat;
        if (!known(format) || channels < 1 || channels > 8 || rate > 192000 || rate < 4000) {
            return ERROR_BAD_VALUE;
        }
        if (sampleRate != null && sampleRate.length > 0) {
            sampleRate[0] = rate;
        }
        if (sessionId != null && sessionId.length > 0 && sessionId[0] == 0) {
            synchronized (Recording.class) {
                sessionId[0] = ++lastSession;
            }
        }
        Recording made = new Recording(rate, channels, format,
                Math.max(bufferSizeInBytes / Track.bytesPerFrame(channels, format), rate / 50));
        synchronized (Recording.class) {
            ALL.put(record, made);
        }
        return SUCCESS;
    }

    public static int native_start(Object record, int event, int session) {
        Recording r = of(record);
        if (r == null) {
            return ERROR_INVALID_OPERATION;
        }
        synchronized (r) {
            if (r.microphone == null) {
                r.microphone = Microphone.open(r.rate, r.channels, r.format, r.frames, talking(record));
            }
            if (r.microphone == null) {
                return ERROR;
            }
            r.microphone.start();
            r.recording = true;
        }
        return SUCCESS;
    }

    private static boolean talking(Object record) {
        return record instanceof android.media.AudioRecord real
                && real.getAudioSource() == FOR_TALKING;
    }

    public static void native_stop(Object record) {
        Recording r = of(record);
        if (r != null) {
            r.recording = false;
            synchronized (r) {
                if (r.microphone != null) {
                    r.microphone.stop();
                }
            }
        }
    }

    public static void native_release(Object record) {
        Recording r;
        synchronized (Recording.class) {
            r = ALL.remove(record);
        }
        if (r != null) {
            synchronized (r) {
                r.recording = false;
                if (r.microphone != null) {
                    r.microphone.close();
                    r.microphone = null;
                }
            }
        }
    }

    public static void native_finalize(Object record) {
        native_release(record);
    }

    /** Whole frames of at most `size` bytes, handed to `into` piece by piece. Returns the bytes. */
    private interface Taker {
        void take(ByteBuffer from, int atByte, int length);
    }

    private static int pull(Object record, int size, boolean wait, Taker into) {
        Recording r = of(record);
        Microphone microphone;
        ByteBuffer buffer;
        if (r == null) {
            return ERROR_INVALID_OPERATION;
        }
        synchronized (r) {
            microphone = r.microphone;
            if (r.buffer == null) {
                r.buffer = ByteBuffer.allocateDirect(CHUNK * r.bytes).order(ByteOrder.nativeOrder());
            }
            buffer = r.buffer;
        }
        if (microphone == null || !r.recording) {
            return 0;
        }
        int done = 0;
        int wanted = size / r.bytes;
        while (done < wanted) {
            int took = microphone.read(buffer, Math.min(wanted - done, CHUNK), wait);
            if (took < 0) {
                return done > 0 ? done * r.bytes : ERROR_DEAD_OBJECT;
            }
            into.take(buffer, done * r.bytes, took * r.bytes);
            done += took;
            r.read += took;
            if (took == 0 || !r.recording) {
                break;
            }
        }
        return done * r.bytes;
    }

    public static int native_read_in_byte_array(Object record, byte[] data, int offset, int size,
            boolean blocking) {
        if (data == null || offset < 0 || size < 0 || offset > data.length - size) {
            return ERROR_BAD_VALUE;
        }
        return pull(record, size, blocking, (from, at, length) -> from.get(0, data, offset + at, length));
    }

    public static int native_read_in_short_array(Object record, short[] data, int offset, int size,
            boolean blocking) {
        if (data == null || offset < 0 || size < 0 || offset > data.length - size) {
            return ERROR_BAD_VALUE;
        }
        int got = pull(record, size * 2, blocking,
                (from, at, length) -> from.asShortBuffer().get(data, offset + at / 2, length / 2));
        return got < 0 ? got : got / 2;
    }

    public static int native_read_in_float_array(Object record, float[] data, int offset, int size,
            boolean blocking) {
        if (data == null || offset < 0 || size < 0 || offset > data.length - size) {
            return ERROR_BAD_VALUE;
        }
        int got = pull(record, size * 4, blocking,
                (from, at, length) -> from.asFloatBuffer().get(data, offset + at / 4, length / 4));
        return got < 0 ? got : got / 4;
    }

    public static int native_read_in_direct_buffer(Object record, Object buffer, int size, boolean blocking) {
        if (!(buffer instanceof ByteBuffer into) || !into.isDirect() || size < 0) {
            return ERROR_BAD_VALUE;
        }
        // Android writes from the buffer's start, whatever its position.
        return pull(record, Math.min(size, into.capacity()), blocking, (from, at, length) -> {
            for (int i = 0; i < length; i++) {
                into.put(at + i, from.get(i));
            }
        });
    }

    public static int native_get_buffer_size_in_frames(Object record) {
        Recording r = of(record);
        return r == null ? ERROR_INVALID_OPERATION : r.frames;
    }

    public static int native_get_timestamp(Object record, AudioTimestamp into, int base) {
        Recording r = of(record);
        if (r == null || !r.recording) {
            return ERROR_INVALID_OPERATION;
        }
        into.framePosition = r.read;
        into.nanoTime = System.nanoTime();
        return SUCCESS;
    }

    public static int native_set_marker_pos(Object record, int marker) {
        return SUCCESS;
    }

    public static int native_get_marker_pos(Object record) {
        return 0;
    }

    public static int native_set_pos_update_period(Object record, int period) {
        return SUCCESS;
    }

    public static int native_get_pos_update_period(Object record) {
        return 0;
    }

    public static boolean native_setInputDevice(Object record, int device) {
        return device == 0;
    }

    public static int[] native_getRoutedDeviceIds(Object record) {
        return new int[0];
    }

    public static void native_enableDeviceCallback(Object record) {}

    public static void native_disableDeviceCallback(Object record) {}

    public static int native_get_active_microphones(Object record, ArrayList<?> into) {
        return SUCCESS;
    }

    public static int native_getPortId(Object record) {
        return 0;
    }

    public static PersistableBundle native_getMetrics(Object record) {
        return null;
    }

    public static int native_set_preferred_microphone_direction(Object record, int direction) {
        return SUCCESS;
    }

    public static int native_set_preferred_microphone_field_dimension(Object record, float zoom) {
        return SUCCESS;
    }

    public static void native_setLogSessionId(Object record, String id) {}

    public static int native_shareAudioHistory(Object record, String packageName, long from) {
        return ERROR;
    }
}
