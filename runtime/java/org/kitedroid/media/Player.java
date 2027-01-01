package org.kitedroid.media;

import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioTrack;
import android.media.MediaCodec;
import android.media.MediaDataSource;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaPlayer;
import android.media.PlaybackParams;
import android.media.SyncParams;
import android.media.VolumeShaper;
import android.os.IBinder;
import android.os.ParcelFileDescriptor;
import android.os.Parcel;
import android.os.PersistableBundle;
import android.util.Log;
import android.view.Surface;
import java.io.FileDescriptor;
import java.io.IOException;
import java.lang.ref.WeakReference;
import java.nio.ByteBuffer;
import java.util.ArrayDeque;
import java.util.Collections;
import java.util.IdentityHashMap;
import java.util.Map;
import org.kitedroid.Hidden;

/**
 * MediaPlayer's native methods, answered by runtime/native/player.c (docs/media.md). Android's own Java keeps
 * the states and the callbacks; the playing is ours: MediaExtractor reads, MediaCodec decodes, AudioTrack
 * plays, and the picture follows the sound's clock.
 */
public final class Player {
    private static final int PREPARED = 1;
    private static final int COMPLETION = 2;
    private static final int SEEK_COMPLETE = 4;
    private static final int VIDEO_SIZE = 5;
    private static final int STARTED = 6;
    private static final int PAUSED = 7;
    private static final int STOPPED = 8;
    private static final int ERROR = 100;
    private static final int INFO = 200;
    private static final int RENDERING_START = 3;
    private static final int ERROR_UNKNOWN = -1004;
    private static final int SHOW_EARLY_US = 40000;
    private static final int DROP_LATE_US = 80000;
    private static final int SEEK_SLACK_US = 20000;
    private static final int AUDIO_SLACK_US = 30000;
    // Set by the app when it wants each shown frame in the log: the test app does
    // (tests/desk/test_player.py).
    private static final String TELL = "kd.player.tell";
    private static final Map<Object, Player> PLAYERS = Collections.synchronizedMap(new IdentityHashMap<>());
    private static final Hidden.Method<MediaPlayer, Void> POST = Hidden.method(
            MediaPlayer.class, "postEventFromNative", Object.class, int.class, int.class, int.class,
            Object.class);
    private static final Hidden.Method<MediaPlayer, Void> START = Hidden.method(MediaPlayer.class, "start");
    private static final Hidden.Field<MediaPlayer, Long> CONTEXT = Hidden.field(MediaPlayer.class,
            "mNativeContext");

    private final WeakReference<Object> self;
    private Surface surface;
    private float left = 1;
    private float right = 1;
    private float speed = 1;
    private volatile boolean loop;
    private boolean ready;
    private volatile boolean playing;
    private boolean over;
    private volatile boolean quit;
    private boolean said;
    private int session;
    private int width;
    private int height;
    private int stream = 3;
    private long length;
    private volatile long seek = -1;
    private volatile long base;
    private volatile long since;
    private Thread thread;
    // Goes up when the player is stopped, reset or released: what was being prepared then is dropped.
    private volatile int round;
    private Object next;
    private volatile MediaExtractor extractor;
    private MediaCodec audioCodec;
    private MediaCodec videoCodec;
    private volatile AudioTrack out;
    private int audioTrack = -1;
    private int videoTrack = -1;
    private MediaFormat audioFormat;
    private MediaFormat videoFormat;
    private int sourceKind;
    private FileDescriptor fd;
    private ParcelFileDescriptor kept;
    private long offset;
    private long size;
    private String path;
    private String[] keys;
    private String[] values;
    private MediaDataSource dataSource;

    private Player(Object owner) {
        self = new WeakReference<>(owner);
    }

    private static Player of(Object s) {
        Player p = PLAYERS.get(s);
        if (p == null) throw new IllegalStateException("the player is not set up");
        return p;
    }

    private void tell(int what, int arg1, int arg2) {
        if (self.get() == null) return;
        try {
            // Android's postEventFromNative wants the weak reference, not the player.
            POST.call(null, self, what, arg1, arg2, null);
        } catch (RuntimeException error) {
            System.out.println("player event: " + error);
        }
    }

    private static void native_setup(Object s, Object weak, Parcel parcel, int session) {
        Player p = new Player(s);
        p.session = session;
        PLAYERS.put(s, p);
        // Android's event handler drops every event while this is 0, as if the player had gone.
        try {
            CONTEXT.set((MediaPlayer) s, 1L);
        } catch (RuntimeException error) {
            // An older Android without the field: events still come, the handler just checks it.
        }
    }

    private static void native_finalize(Object s) {
        release(s);
    }

    private static void _release(Object s) {
        release(s);
    }

    private static void release(Object s) {
        Player p = PLAYERS.remove(s);
        if (p == null) return;
        p.end();
        p.drop();
    }

    private void drop() {
        if (extractor != null) {
            extractor.release();
            extractor = null;
        }
        if (kept != null) {
            try {
                kept.close();
            } catch (IOException error) {
                // Already closed.
            }
            kept = null;
        }
        audioCodec = null;
        videoCodec = null;
        out = null;
    }

    private static void _setDataSource(Object s, FileDescriptor descriptor, long offset, long length)
            throws IOException {
        Player p = of(s);
        if (p.kept != null) {
            p.kept.close();
            p.kept = null;
        }
        p.sourceKind = 1;
        // The caller closes its own file as soon as this returns, so keep one of our own.
        p.kept = ParcelFileDescriptor.dup(descriptor);
        p.fd = p.kept.getFileDescriptor();
        p.offset = offset;
        p.size = length;
    }

    private static void _setDataSource(Object s, MediaDataSource source) throws IOException {
        Player p = of(s);
        p.sourceKind = 2;
        p.dataSource = source;
    }

    private static void nativeSetDataSource(Object s, IBinder http, String path, String[] keys,
            String[] values)
            throws IOException {
        Player p = of(s);
        p.sourceKind = 0;
        p.path = path;
        p.keys = keys;
        p.values = values;
    }

    private void open() throws IOException {
        int began = round;
        if (sourceKind == 0 && path == null) throw new IllegalStateException("no source");
        if (sourceKind == 1 && fd == null) throw new IllegalStateException("no source");
        if (sourceKind == 2 && dataSource == null) throw new IllegalStateException("no source");
        MediaExtractor x = new MediaExtractor();
        synchronized (this) {
            if (extractor != null) extractor.release();
            // Known before it is open, so that a release does not wait for the network.
            extractor = x;
        }
        if (sourceKind == 0) {
            if (keys != null && values != null) {
                Map<String, String> headers = new java.util.HashMap<>();
                for (int i = 0; i < keys.length && i < values.length; i++) headers.put(keys[i], values[i]);
                x.setDataSource(path, headers);
            } else {
                x.setDataSource(path);
            }
        } else if (sourceKind == 1) {
            x.setDataSource(fd, offset, size <= 0 ? Long.MAX_VALUE : size);
        } else {
            x.setDataSource(dataSource);
        }
        audioTrack = -1;
        videoTrack = -1;
        length = 0;
        for (int i = 0; i < x.getTrackCount(); i++) {
            MediaFormat f = x.getTrackFormat(i);
            String mime = f.getString(MediaFormat.KEY_MIME);
            if (mime == null) continue;
            if (mime.startsWith("audio/") && audioTrack < 0) {
                audioTrack = i;
                audioFormat = f;
            } else if (mime.startsWith("video/") && videoTrack < 0) {
                videoTrack = i;
                videoFormat = f;
            }
            if (f.containsKey(MediaFormat.KEY_DURATION)) {
                length = Math.max(length, f.getLong(MediaFormat.KEY_DURATION));
            }
        }
        if (audioTrack < 0 && videoTrack < 0) throw new IOException("Prepare failed.: status=0x1");
        if (videoTrack >= 0) {
            width = videoFormat.getInteger(MediaFormat.KEY_WIDTH);
            height = videoFormat.getInteger(MediaFormat.KEY_HEIGHT);
            if (videoFormat.containsKey("rotation-degrees")
                    && videoFormat.getInteger("rotation-degrees") % 180 != 0) {
                int swap = width;
                width = height;
                height = swap;
            }
        }
        if (audioTrack >= 0) x.selectTrack(audioTrack);
        if (videoTrack >= 0) x.selectTrack(videoTrack);
        synchronized (this) {
            if (round != began) throw new IOException("stopped while it was being prepared");
            ready = true;
        }
    }

    private static int _prepare(Object s, Parcel parcel) throws IOException {
        Player p = of(s);
        p.open();
        if (p.width > 0) p.tell(VIDEO_SIZE, p.width, p.height);
        p.tell(PREPARED, 0, 0);
        return 0;
    }

    private static int _prepareAsync(Object s, Parcel parcel) {
        Player p = of(s);
        int round = p.round;
        Thread t = new Thread(() -> {
            try {
                p.open();
                if (p.round != round) return;
                if (p.width > 0) p.tell(VIDEO_SIZE, p.width, p.height);
                p.tell(PREPARED, 0, 0);
            } catch (Exception error) {
                if (p.round != round) return;
                System.out.println("player: " + error);
                p.tell(ERROR, 1, ERROR_UNKNOWN);
            }
        }, "player-open");
        t.setDaemon(true);
        t.start();
        return 0;
    }

    private static void _start(Object s) {
        Player p = of(s);
        synchronized (p) {
            if (!p.ready) throw new IllegalStateException("not prepared");
            if (p.over) {
                p.over = false;
                p.seek = 0;
            }
            p.playing = true;
            if (p.thread == null) {
                p.thread = new Thread(p::run, "player");
                p.thread.setDaemon(true);
                p.thread.start();
            }
            p.notifyAll();
        }
        p.tell(STARTED, 0, 0);
    }

    private static void _pause(Object s) {
        Player p = of(s);
        synchronized (p) {
            p.playing = false;
            p.notifyAll();
        }
        p.tell(PAUSED, 0, 0);
    }

    private static void _stop(Object s) {
        Player p = of(s);
        p.end();
        p.tell(STOPPED, 0, 0);
    }

    private static void _reset(Object s) {
        Player p = of(s);
        p.end();
        p.ready = false;
        p.over = false;
        p.loop = false;
        p.audioTrack = -1;
        p.videoTrack = -1;
        p.width = 0;
        p.height = 0;
        p.length = 0;
        p.seek = -1;
        p.base = 0;
        p.sourceKind = 0;
        p.path = null;
        p.fd = null;
        p.dataSource = null;
        p.drop();
    }

    private void end() {
        Thread t;
        synchronized (this) {
            round++;
            quit = true;
            playing = false;
            if (extractor != null) Extractor.cancel(extractor);
            notifyAll();
            t = thread;
        }
        if (t != null && t != Thread.currentThread()) {
            try {
                t.join(3000);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            }
        }
        thread = null;
        quit = false;
    }

    private static void _seekTo(Object s, long ms, int mode) {
        Player p = of(s);
        synchronized (p) {
            p.seek = ms * 1000;
            p.base = p.seek;
            p.over = false;
            if (p.thread == null) {
                p.thread = new Thread(p::run, "player");
                p.thread.setDaemon(true);
                p.thread.start();
            }
            p.notifyAll();
        }
    }

    private static void _setVideoSurface(Object s, Surface to) {
        Player p = of(s);
        synchronized (p) {
            p.surface = to;
            if (p.videoCodec != null) {
                try {
                    if (to != null) {
                        p.videoCodec.setOutputSurface(to);
                    } else {
                        Codec.native_detachOutputSurface(p.videoCodec);
                    }
                } catch (RuntimeException error) {
                    System.out.println("player surface: " + error);
                }
            }
            p.notifyAll();
        }
    }

    private static void _setVolume(Object s, float left, float right) {
        Player p = of(s);
        p.left = left;
        p.right = right;
        if (p.out != null) Track.native_setVolume(p.out, left, right);
    }

    private static void setLooping(Object s, boolean on) {
        of(s).loop = on;
    }

    private static boolean isLooping(Object s) {
        return of(s).loop;
    }

    private static boolean isPlaying(Object s) {
        return of(s).playing;
    }

    private static int getDuration(Object s) {
        Player p = of(s);
        // A live stream has none.
        return p.length > 0 || !p.ready ? (int) (p.length / 1000) : -1;
    }

    private static int getVideoWidth(Object s) {
        return of(s).width;
    }

    private static int getVideoHeight(Object s) {
        return of(s).height;
    }

    private static int getAudioSessionId(Object s) {
        return of(s).session;
    }

    private static void native_setAudioSessionId(Object s, int id) {
        of(s).session = id;
    }

    private static void setNextMediaPlayer(Object s, MediaPlayer next) {
        of(s).next = next;
    }

    private static int getCurrentPosition(Object s) {
        Player p = of(s);
        return (int) (p.now() / 1000);
    }

    private static PlaybackParams getPlaybackParams(Object s) {
        Player p = of(s);
        return new PlaybackParams().setSpeed(p.speed).setPitch(1);
    }

    private static void setPlaybackParams(Object s, PlaybackParams params) {
        Player p = of(s);
        if (params == null) throw new IllegalArgumentException("no params");
        p.speed = params.getSpeed();
    }

    private static SyncParams getSyncParams(Object s) {
        return new SyncParams();
    }

    private static void setSyncParams(Object s, SyncParams params) {}

    private static PersistableBundle native_getMetrics(Object s) {
        return new PersistableBundle();
    }

    private static int _getAudioStreamType(Object s) {
        return of(s).stream;
    }

    private static void _setAudioStreamType(Object s, int type) {
        of(s).stream = type;
    }

    private static int native_applyVolumeShaper(Object s, VolumeShaper.Configuration config,
            VolumeShaper.Operation operation) {
        return 0;
    }

    private static VolumeShaper.State native_getVolumeShaperState(Object s, int id) {
        return null;
    }

    private static boolean native_setOutputDevice(Object s, int id) {
        return false;
    }

    private static int[] native_getRoutedDeviceIds(Object s) {
        return new int[0];
    }

    private static void native_enableDeviceCallback(Object s, boolean on) {}

    private static void _notifyAt(Object s, long ms) {}

    private static boolean setParameter(Object s, int key, Parcel parcel) {
        return false;
    }

    private static void attachAuxEffect(Object s, int id) {}

    private static void _setAuxEffectSendLevel(Object s, float level) {}

    private static int native_invoke(Object s, Parcel request, Parcel reply) {
        return 0;
    }

    private static boolean native_getMetadata(Object s, boolean update, boolean apply, Parcel reply) {
        return false;
    }

    private static int native_setMetadataFilter(Object s, Parcel filter) {
        return -1;
    }

    private static int native_pullBatteryData(Object s, Parcel reply) {
        return 0;
    }

    private static int native_setRetransmitEndpoint(Object s, String address, int port) {
        return -1;
    }

    private static void _releaseDrm(Object s) {}

    private static void _prepareDrm(Object s, byte[] uuid, byte[] initData) {}

    /** Where we are: the sound decides when there is any, else the clock. */
    private long now() {
        AudioTrack o = out;
        if (seek >= 0) return seek;
        if (o != null && audioTrack >= 0) {
            long frames = 0;
            try {
                frames = o.getPlaybackHeadPosition() & 0xffffffffL;
            } catch (IllegalStateException error) {
                // Not playing yet.
            }
            long at = base + frames * 1000000 / o.getSampleRate();
            return Math.min(length > 0 ? length : Long.MAX_VALUE, at);
        }
        return playing && since > 0 ? base + (System.nanoTime() - since) / 1000 : base;
    }

    private void speaker() {
        MediaFormat f = audioCodec.getOutputFormat();
        int rate = f.getInteger(MediaFormat.KEY_SAMPLE_RATE);
        int channels = f.getInteger(MediaFormat.KEY_CHANNEL_COUNT);
        int mask = channels == 1 ? AudioFormat.CHANNEL_OUT_MONO
                : channels == 2 ? AudioFormat.CHANNEL_OUT_STEREO
                : channels == 6 ? AudioFormat.CHANNEL_OUT_5POINT1
                : AudioFormat.CHANNEL_OUT_7POINT1_SURROUND;
        AudioTrack o = new AudioTrack(
                new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build(),
                new AudioFormat.Builder()
                        .setSampleRate(rate)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(mask)
                        .build(),
                rate / 4 * channels * 2,
                AudioTrack.MODE_STREAM,
                session > 0 ? session : 0);
        Track.native_setVolume(o, left, right);
        o.play();
        out = o;
    }

    private void run() {
        try {
            play();
        } catch (Throwable error) {
            if (!quit) {
                System.out.println("player: " + error);
                error.printStackTrace(System.out);
                tell(ERROR, 1, 0);
            }
        } finally {
            synchronized (this) {
                if (audioCodec != null) audioCodec.release();
                if (videoCodec != null) videoCodec.release();
                if (out != null) out.release();
                audioCodec = null;
                videoCodec = null;
                out = null;
                thread = null;
            }
        }
    }

    private void play() throws Exception {
        if (audioTrack >= 0) {
            audioCodec = MediaCodec.createDecoderByType(audioFormat.getString(MediaFormat.KEY_MIME));
            audioCodec.configure(audioFormat, null, null, 0);
            audioCodec.start();
        }
        boolean audioTold = false;
        boolean videoTold = false;
        boolean inputEnd = false;
        boolean audioEnd = audioTrack < 0;
        boolean videoEnd = true;
        boolean fresh = true;
        boolean first = true;
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        ArrayDeque<long[]> shows = new ArrayDeque<>();
        long from = 0;
        ByteBuffer held = null;
        int heldAt = -1;
        while (!quit) {
            synchronized (this) {
                if (videoTrack >= 0 && videoCodec == null && surface != null) {
                    videoCodec = MediaCodec.createDecoderByType(videoFormat.getString(MediaFormat.KEY_MIME));
                    videoCodec.configure(videoFormat, surface, null, 0);
                    videoCodec.start();
                    videoEnd = false;
                    if (!fresh && seek < 0) seek = now();
                }
                if (seek >= 0) {
                    long to = seek;
                    if (out != null) {
                        out.pause();
                        out.flush();
                    }
                    if (audioCodec != null) audioCodec.flush();
                    if (videoCodec != null) videoCodec.flush();
                    held = null;
                    heldAt = -1;
                    shows.clear();
                    extractor.seekTo(to, MediaExtractor.SEEK_TO_PREVIOUS_SYNC);
                    inputEnd = false;
                    audioTold = false;
                    videoTold = false;
                    audioEnd = audioTrack < 0;
                    videoEnd = videoCodec == null;
                    base = to;
                    from = to;
                    since = playing ? System.nanoTime() : 0;
                    first = true;
                    if (out != null) {
                        out.release();
                        out = null;
                    }
                    seek = -1;
                    tell(SEEK_COMPLETE, 0, 0);
                }
                if (!playing) {
                    if (out != null && out.getPlayState() == AudioTrack.PLAYSTATE_PLAYING) out.pause();
                    if (audioTrack < 0 && since > 0) {
                        base = now();
                        since = 0;
                    }
                    wait();
                    continue;
                }
                if (audioTrack < 0 && since == 0) since = System.nanoTime();
                if (out != null && out.getPlayState() != AudioTrack.PLAYSTATE_PLAYING) out.play();
                fresh = false;
            }
            boolean did = false;
            if (!inputEnd) {
                int k = extractor.getSampleTrackIndex();
                MediaCodec codec = k == audioTrack ? audioCodec : k == videoTrack ? videoCodec : null;
                if (k >= 0 && codec == null) {
                    extractor.advance();
                    did = true;
                } else if (k < 0) {
                    int n;
                    if (audioCodec != null && !audioTold && (n = audioCodec.dequeueInputBuffer(0)) >= 0) {
                        audioCodec.queueInputBuffer(n, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                        audioTold = true;
                        did = true;
                    }
                    if (videoCodec != null && !videoTold && (n = videoCodec.dequeueInputBuffer(0)) >= 0) {
                        videoCodec.queueInputBuffer(n, 0, 0, 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                        videoTold = true;
                        did = true;
                    }
                    inputEnd = (audioCodec == null || audioTold) && (videoCodec == null || videoTold);
                } else {
                    int n = codec.dequeueInputBuffer(0);
                    if (n >= 0) {
                        int z = extractor.readSampleData(codec.getInputBuffer(n), 0);
                        codec.queueInputBuffer(n, 0, z, extractor.getSampleTime(), 0);
                        extractor.advance();
                        did = true;
                    }
                }
            }
            if (audioCodec != null && !audioEnd && heldAt < 0) {
                int n = audioCodec.dequeueOutputBuffer(info, 0);
                if (n >= 0) {
                    did = true;
                    if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                        audioEnd = true;
                        audioCodec.releaseOutputBuffer(n, false);
                    } else if (info.presentationTimeUs < from - AUDIO_SLACK_US) {
                        audioCodec.releaseOutputBuffer(n, false);
                    } else {
                        if (out == null) speaker();
                        if (first) {
                            first = false;
                            base = info.presentationTimeUs;
                        }
                        heldAt = n;
                        held = audioCodec.getOutputBuffer(n);
                        held.position(info.offset).limit(info.offset + info.size);
                    }
                } else if (n == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    if (out != null) {
                        out.stop();
                        out.release();
                        out = null;
                        first = true;
                    }
                    did = true;
                }
            }
            if (heldAt >= 0) {
                int n = out.write(held, held.remaining(), AudioTrack.WRITE_NON_BLOCKING);
                if (n > 0) did = true;
                if (n < 0) {
                    // The computer's sound was started anew, or is gone.
                    long at = now();
                    synchronized (this) {
                        out.release();
                        out = null;
                        base = at;
                    }
                    Thread.sleep(500);
                    speaker();
                    continue;
                }
                if (held.remaining() == 0) {
                    audioCodec.releaseOutputBuffer(heldAt, false);
                    heldAt = -1;
                    held = null;
                }
            }
            if (videoCodec != null && !videoEnd) {
                if (shows.isEmpty()) {
                    int n = videoCodec.dequeueOutputBuffer(info, 0);
                    if (n >= 0) {
                        did = true;
                        if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                            videoEnd = true;
                            videoCodec.releaseOutputBuffer(n, false);
                        } else if (info.presentationTimeUs < from - SEEK_SLACK_US) {
                            videoCodec.releaseOutputBuffer(n, false);
                        } else {
                            shows.add(new long[] {n, info.presentationTimeUs});
                        }
                    }
                }
                if (!shows.isEmpty()) {
                    long wait = shows.peek()[1] - now();
                    boolean soundGoing = audioTrack < 0 || (out != null && now() > base) || audioEnd;
                    if (wait < SHOW_EARLY_US && soundGoing) {
                        long[] f = shows.poll();
                        if (wait < -DROP_LATE_US) {
                            videoCodec.releaseOutputBuffer((int) f[0], false);
                        } else {
                            long when = System.nanoTime() + Math.max(0, wait) * 1000;
                            videoCodec.releaseOutputBuffer((int) f[0], when);
                            if (System.getProperty(TELL) != null) {
                                Log.i("player", "show " + f[1] + " " + when);
                            }
                        }
                        did = true;
                        if (height > 0 && !said) {
                            said = true;
                            tell(INFO, RENDERING_START, 0);
                        }
                    }
                }
            }
            if (inputEnd && audioEnd && videoEnd && heldAt < 0) {
                if (out != null) {
                    out.stop();
                    long end = System.nanoTime() + 2000000000L;
                    long was = -1;
                    long q;
                    while (!quit && System.nanoTime() < end && (q = out.getPlaybackHeadPosition()) != was) {
                        was = q;
                        Thread.sleep(60);
                    }
                } else if (audioTrack < 0) {
                    Thread.sleep(30);
                }
                synchronized (this) {
                    if (loop) {
                        seek = 0;
                        continue;
                    }
                    playing = false;
                    over = true;
                    base = length;
                    since = 0;
                    if (out != null) {
                        out.release();
                        out = null;
                    }
                }
                if (next != null) {
                    try {
                        START.call((MediaPlayer) next);
                    } catch (RuntimeException error) {
                        // The next player is not ours to start.
                    }
                }
                tell(COMPLETION, 0, 0);
            }
            if (!did) {
                // As long as can be: every wake-up costs battery. A decoder that was given something answers
                // soon; a picture waits for its time; a full track has a quarter of a second to go.
                long wait = !shows.isEmpty() ? (shows.peek()[1] - now() - SHOW_EARLY_US) / 1000
                        : videoCodec != null && !videoEnd || heldAt < 0 ? 3 : 50;
                synchronized (this) {
                    if (!quit && seek < 0) wait(Math.max(2, Math.min(wait, heldAt >= 0 ? 50 : 10)));
                }
            }
        }
    }
}
