package org.kitedroid.media;

import android.media.Image;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCrypto;
import android.media.MediaFormat;
import android.os.PersistableBundle;
import android.view.Surface;
import java.io.ByteArrayOutputStream;
import java.lang.ref.WeakReference;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.PriorityQueue;
import org.kitedroid.Hidden;

/**
 * MediaCodec's native methods, answered by runtime/native/codec.c and the desktop's libkd_media.so
 * (docs/media.md). Android's own Java keeps the states and the checks; the decoding is ours: on the graphics
 * chip where it can, on the processor otherwise.
 */
public final class Codec {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_codec.so";

    static {
        System.load(LIBRARY);
    }

    private static final int EVENT = 1;
    private static final int IN = 1;
    private static final int OUT = 2;
    private static final int ERROR = 3;
    private static final int FORMAT = 4;
    private static final int RENDERED = 3;
    private static final int EOS = 4;
    private static final int CONFIG = 2;
    private static final int TRY = -1;
    private static final int CHANGED = -2;
    // How often an encoder that waits is asked whether a picture came to its surface.
    private static final long LOOK_MS = 10;
    /** For tests: what became of each picture. */
    private static boolean tells() {
        return System.getenv("KD_MEDIA_TELL") != null || System.getProperty("kd.player.tell") != null;
    }

    private static final Map<Object, Codec> CODECS = Collections.synchronizedMap(new IdentityHashMap<>());
    private static int count;

    private static final Hidden.Method<MediaCodec, Void> POST = Hidden.method(
            MediaCodec.class, "postEventFromNative", int.class, int.class, int.class, Object.class);
    // What a callback's onError is given; only the platform may make one.
    private static final Hidden.Constructor<MediaCodec.CodecException> CODEC_ERROR =
            Hidden.constructor(MediaCodec.CodecException.class, int.class, int.class, String.class);
    private static final Hidden.Constructor<Object> IMAGE_NEW = Hidden.constructor(
            Hidden.type("android.media.MediaCodec$MediaImage"),
            ByteBuffer[].class,
            int[].class,
            int[].class,
            int.class,
            int.class,
            int.class,
            boolean.class,
            long.class,
            int.class,
            int.class,
            android.graphics.Rect.class,
            long.class);

    static final class Slot {
        int index;
        ByteBuffer mem;
        int n;
        long pts;
        int flags;
        long frame;
        Map<String, Object> format;
        boolean out;
    }

    private final WeakReference<Object> self;
    private String name;
    private String mime;
    private boolean video;
    private boolean hw;
    private boolean async;
    private boolean running;
    private boolean dead;
    private boolean tellRendered;
    private boolean broken;
    private boolean encoder;
    private boolean encoderFormatSent;
    private Encoder enc;
    private Surface inputSurface;
    private boolean inputEnded;
    private long lastEncPts;
    private int gen;
    private long dec;
    private Surface surface;
    private int w;
    private int h;
    private int rate;
    private int ch;
    private int pcm = 2;
    private int turn;
    private int inSize;
    private Map<String, Object> asked = new HashMap<>();
    private Map<String, Object> told;
    private Map<String, Object> shownFormat;
    private final List<byte[]> csd = new ArrayList<>();
    private final Slot[] in = new Slot[6];
    private final Slot[] out = new Slot[24];
    private final ArrayDeque<Integer> freeIn = new ArrayDeque<>();
    private final ArrayDeque<Integer> work = new ArrayDeque<>();
    private final ArrayDeque<Integer> ready = new ArrayDeque<>();
    private int waitingOut;
    private Thread worker;
    private boolean ended;
    private boolean more;
    private long lastEnd;
    private long frames;
    private long shown;
    private long dropped;
    private long late;
    private long worst;
    private final Object busy = new Object();
    private final Object pen = new Object();

    private Codec(Object s) {
        self = new WeakReference<>(s);
    }

    private static Codec of(Object s) {
        synchronized (CODECS) {
            Codec c = CODECS.get(s);
            if (c == null) {
                throw new IllegalStateException("this MediaCodec is not set up");
            }
            return c;
        }
    }

    private static RuntimeException wrong(String why) {
        return new IllegalStateException(why);
    }

    private static ByteBuffer room(int n) {
        return ByteBuffer.allocateDirect(n).order(ByteOrder.nativeOrder());
    }

    private static int num(Map<String, Object> m, String key, int fallback) {
        Object v = m == null ? null : m.get(key);
        return v instanceof Number ? ((Number) v).intValue() : fallback;
    }

    // ---- Android's native methods ----

    public static void native_init(Object s) {}

    public static void native_setup(Object s, String n, boolean isType, boolean encoder, int pid, int uid) {
        CodecList.ensure();
        String mime = null;
        boolean hw = false;
        if (encoder) {
            if (isType) {
                mime = n;
                if (!CodecFacts.encoders().contains(mime)) {
                    throw wrong("no encoder for " + mime);
                }
                hw = CodecFacts.chipEncode().contains(mime);
                n = CodecFacts.encoderName(mime, hw);
            } else {
                mime = CodecFacts.MIMES.get(n);
                hw = n.startsWith("c2.kite.chip.");
                if (mime == null || !CodecFacts.encoders().contains(mime)) {
                    throw wrong("no encoder named " + n);
                }
            }
            Codec c = new Codec(s);
            c.name = n;
            c.mime = mime;
            c.video = mime.startsWith("video");
            c.hw = hw;
            c.encoder = true;
            synchronized (CODECS) {
                CODECS.put(s, c);
            }
            return;
        }
        if (isType) {
            mime = n;
            hw = CodecFacts.chip().contains(mime);
            n = CodecFacts.name(mime, hw);
        } else {
            mime = CodecFacts.MIMES.get(n);
            hw = n.startsWith("c2.kite.chip.");
        }
        if (mime == null) {
            throw wrong("no decoder named " + n);
        }
        Codec c = new Codec(s);
        c.name = n;
        c.mime = mime;
        c.video = mime.startsWith("video");
        c.hw = hw;
        synchronized (CODECS) {
            CODECS.put(s, c);
        }
    }

    public static void native_configure(Object s, String[] keys, Object[] values, Surface to,
            MediaCrypto crypto, android.os.IHwBinder cas, int flags) {
        if (crypto != null) {
            throw wrong("protected films are not possible");
        }
        Codec c = of(s);
        synchronized (c) {
            Map<String, Object> m = new HashMap<>();
            for (int i = 0; i < keys.length; i++) {
                m.put(keys[i], values[i]);
            }
            c.asked = m;
            c.w = num(m, "width", 0);
            c.h = num(m, "height", 0);
            c.rate = num(m, "sample-rate", 0);
            c.ch = num(m, "channel-count", 0);
            c.pcm = num(m, "pcm-encoding", 2);
            c.turn = num(m, "rotation-degrees", 0);
            c.inSize = c.video ? Math.max(1 << 20, c.w * c.h / 2) : 1 << 16;
            if (c.encoder) {
                long bitrate = m.get("bit-rate") instanceof Number nb ? nb.longValue() : 0;
                int fps = num(m, "frame-rate", 30);
                int gop = num(m, "i-frame-interval", 0);
                int profile = num(m, "profile", 0);
                if (c.video && (c.w <= 0 || c.h <= 0)) {
                    throw wrong("the picture's size is not set");
                }
                if (!c.video && (c.rate <= 0 || c.ch <= 0)) {
                    throw wrong("the sound's rate or channels are not set");
                }
                c.enc = c.video
                        ? Encoder.openVideo(c.mime, c.w, c.h, bitrate, fps, c.hw, gop, profile)
                        : Encoder.openAudio(c.mime, c.rate, c.ch, bitrate);
                return;
            }
            for (int i = 0; i < 4; i++) {
                Object v = m.get("csd-" + i);
                if (v instanceof ByteBuffer b) {
                    ByteBuffer d = b.duplicate();
                    byte[] bytes = new byte[d.remaining()];
                    d.get(bytes);
                    c.csd.add(bytes);
                }
            }
            c.attach(to);
            c.open();
        }
    }

    private byte[] extra() {
        if (csd.isEmpty()) {
            return new byte[0];
        }
        if (mime.equals("audio/opus")) {
            return csd.get(0);
        }
        if (mime.equals("audio/vorbis")) {
            return vorbis(csd);
        }
        if (mime.equals("audio/flac")) {
            byte[] a = csd.get(0);
            if (a.length > 42) {
                byte[] rest = new byte[a.length - 42];
                System.arraycopy(a, 42, rest, 0, rest.length);
                return rest;
            }
            return new byte[0];
        }
        int total = 0;
        for (byte[] b : csd) {
            total += b.length;
        }
        byte[] all = new byte[total];
        int at = 0;
        for (byte[] b : csd) {
            System.arraycopy(b, 0, all, at, b.length);
            at += b.length;
        }
        return all;
    }

    /**
     * The three headers of a Vorbis stream as the decoder takes them: 2, the lengths of the first two, then
     * all three. An app gives them as csd-0, csd-1 and so on, and as Android's extractor does, without the
     * comments, which say nothing to a decoder: an empty set stands in (T193).
     */
    private static byte[] vorbis(List<byte[]> given) {
        byte[] who = null;
        byte[] comments = {3, 'v', 'o', 'r', 'b', 'i', 's', 0, 0, 0, 0, 0, 0, 0, 0, 1};
        byte[] books = null;
        for (byte[] header : given) {
            // Each header begins with which one it is.
            switch (header.length == 0 ? 0 : header[0]) {
                case 1 -> who = header;
                case 3 -> comments = header;
                case 5 -> books = header;
                default -> { }
            }
        }
        if (who == null || books == null) {
            return new byte[0];
        }
        ByteArrayOutputStream all = new ByteArrayOutputStream();
        all.write(2);
        for (byte[] header : new byte[][] {who, comments}) {
            for (int left = header.length; left >= 0; left -= 255) {
                all.write(Math.min(left, 255));
            }
        }
        for (byte[] header : new byte[][] {who, comments, books}) {
            all.write(header, 0, header.length);
        }
        return all.toByteArray();
    }

    private void open() {
        byte[] e = extra();
        ByteBuffer x = room(Math.max(1, e.length));
        x.put(e);
        x.position(0);
        dec = nativeOpen(mime, x, e.length, video ? w : rate, video ? h : ch, hw ? 1 : 0, pcm);
        if (dec == 0) {
            throw wrong("no decoder for " + mime + ": " + nativeProblem());
        }
    }

    private void attach(Surface to) {
        if (to == surface) {
            return;
        }
        surface = to;
        nativeLeave(dec);
    }

    public static void native_setSurface(Object s, Surface to) {
        Codec c = of(s);
        synchronized (c.pen) {
            c.attach(to);
        }
    }

    public static void native_detachOutputSurface(Object s) {
        Codec c = of(s);
        synchronized (c.pen) {
            c.attach(null);
        }
    }

    public static void native_setCallback(Object s, MediaCodec.Callback cb) {
        of(s).async = cb != null;
    }

    public static void native_enableOnFrameRenderedListener(Object s, boolean on) {
        of(s).tellRendered = on;
    }

    public static MediaCodecInfo getOwnCodecInfo(Object s) {
        return CodecFacts.INFOS.get(of(s).name);
    }

    public static String getCanonicalName(Object s) {
        return of(s).name;
    }

    public static PersistableBundle native_getMetrics(Object s) {
        return new PersistableBundle();
    }

    public static List<Object> native_getSupportedVendorParameters(Object s) {
        return new ArrayList<>();
    }

    public static List<Object> native_getRequiredResources(Object s) {
        return new ArrayList<>();
    }

    public static List<Object> native_getGloballyAvailableResources(Object s) {
        return new ArrayList<>();
    }

    public static void setParameters(Object s, String[] keys, Object[] values) {}

    public static void setVideoScalingMode(Object s, int mode) {}

    public static void native_setAudioPresentation(Object s, int id, int volume) {}

    public static void native_enableOnFirstTunnelFrameReadyListener(Object s, boolean on) {}

    public static MediaCodec.ParameterDescriptor native_getParameterDescriptor(Object s, String n) {
        return null;
    }

    public static void native_subscribeToVendorParameters(Object s, List<String> names) {}

    public static void native_unsubscribeFromVendorParameters(Object s, List<String> names) {}

    public static Image native_mapHardwareBuffer(Object s, android.hardware.HardwareBuffer buffer) {
        return null;
    }

    public static void native_closeMediaImage(Object s, long nativeImage) {}

    public static void native_queueLinearBlock(Object s, int index, MediaCodec.LinearBlock block,
            Object[] infos, Object[] cryptoInfos, ArrayList<String> keys, ArrayList<Object> values) {}

    public static void native_queueHardwareBuffer(Object s, int index,
            android.hardware.HardwareBuffer buffer, long pts, int flags, ArrayList<String> keys,
            ArrayList<Object> values) {}

    public static Surface createInputSurface(Object s) {
        Codec c = of(s);
        synchronized (c) {
            if (!c.encoder || !c.video || c.enc == null) {
                throw wrong("only a picture encoder has an input surface");
            }
            if (c.inputSurface == null) {
                c.inputSurface = c.enc.inputSurface();
            }
            if (c.inputSurface == null) {
                throw wrong("no input surface");
            }
            return c.inputSurface;
        }
    }

    public static void signalEndOfInputStream(Object s) {
        Codec c = of(s);
        synchronized (c) {
            if (!c.encoder || c.enc == null || c.inputEnded) {
                return;
            }
            c.inputEnded = true;
            c.enc.end();
            c.notifyAll();
        }
    }

    public static void native_releasePersistentInputSurface(Object s, Surface surface) {}

    public static void native_setInputSurface(Object s, Surface surface) {}

    public static void native_getOutputFrame(Object s, MediaCodec.OutputFrame frame, int index) {}

    private void post(int arg1, int arg2, Object o) {
        post(EVENT, arg1, arg2, o);
    }

    private void post(int what, int arg1, int arg2, Object o) {
        Object s = self.get();
        if (s != null) {
            try {
                POST.call((MediaCodec) s, what, arg1, arg2, o);
            } catch (RuntimeException error) {
                System.out.println("decoder event: " + error);
            }
        }
    }

    public static void native_start(Object s) {
        Codec c = of(s);
        synchronized (c) {
            if (c.dead) {
                throw new IllegalStateException("released");
            }
            c.running = true;
            if (c.encoder) {
                if (c.enc == null) {
                    throw wrong("the encoder is not set up");
                }
                for (int i = 0; i < c.in.length; i++) {
                    c.in[i] = new Slot();
                    c.in[i].index = i;
                    c.freeIn.add(i);
                }
                for (int i = 0; i < c.out.length; i++) {
                    c.out[i] = new Slot();
                    c.out[i].index = i;
                }
                c.encoderFormatSent = false;
                c.enc.start();
                if (c.async) {
                    while (c.inputSurface == null && !c.freeIn.isEmpty()) {
                        c.post(IN, c.freeIn.poll(), null);
                    }
                    c.worker = new Thread(c::encodeLoop, "encoder-" + ++count);
                    c.worker.setDaemon(true);
                    c.worker.start();
                }
                return;
            }
            if (c.worker == null) {
                for (int i = 0; i < c.in.length; i++) {
                    c.in[i] = new Slot();
                    c.in[i].index = i;
                    c.freeIn.add(i);
                }
                for (int i = 0; i < c.out.length; i++) {
                    c.out[i] = new Slot();
                    c.out[i].index = i;
                }
                c.worker = new Thread(c::loop, "decoder-" + ++count);
                c.worker.setDaemon(true);
                c.worker.start();
            }
            if (c.async) {
                while (!c.freeIn.isEmpty()) {
                    c.post(IN, c.freeIn.poll(), null);
                }
            }
            c.notifyAll();
        }
    }

    private void empty() {
        gen++;
        freeIn.clear();
        work.clear();
        ready.clear();
        for (int i = 0; i < in.length; i++) {
            if (in[i] != null) {
                freeIn.add(i);
            }
        }
        for (Slot o : out) {
            if (o != null) {
                if (o.frame != 0) {
                    nativeFree(dec, o.frame);
                }
                o.frame = 0;
                o.out = false;
            }
        }
        waitingOut = 0;
        ended = false;
        more = false;
        nativeFlush(dec);
    }

    public static void native_flush(Object s) {
        Codec c = of(s);
        if (c.encoder) {
            return;
        }
        synchronized (c.pen) {
            synchronized (c.busy) {
                synchronized (c) {
                    if (c.async) {
                        c.running = false;
                    }
                    c.empty();
                    if (!c.async) {
                        c.notifyAll();
                    }
                }
            }
        }
    }

    public static void native_stop(Object s) {
        Codec c = of(s);
        if (c.encoder) {
            synchronized (c) {
                c.running = false;
                c.notifyAll();
            }
            return;
        }
        c.close(false);
    }

    public static void native_reset(Object s) {
        Codec c = of(s);
        if (c.encoder) {
            c.closeEncoder();
            c.async = false;
            return;
        }
        c.close(false);
        c.async = false;
    }

    private void closeEncoder() {
        synchronized (this) {
            if (enc != null) {
                enc.close();
                enc = null;
            }
            inputSurface = null;
            inputEnded = false;
            encoderFormatSent = false;
            running = false;
            worker = null;
            notifyAll();
            for (int i = 0; i < in.length; i++) {
                in[i] = null;
            }
            for (Slot o : out) {
                if (o != null) {
                    o.out = false;
                }
            }
            freeIn.clear();
            ready.clear();
            waitingOut = 0;
        }
    }

    public static void native_release(Object s) {
        Codec c;
        synchronized (CODECS) {
            c = CODECS.remove(s);
        }
        if (c != null) {
            c.close(true);
        }
    }

    public static void native_finalize(Object s) {
        native_release(s);
    }

    private void close(boolean forever) {
        if (encoder) {
            closeEncoder();
            dead = false;
            return;
        }
        Thread t;
        synchronized (this) {
            dead = true;
            running = false;
            notifyAll();
            t = worker;
            worker = null;
        }
        if (t != null && t != Thread.currentThread()) {
            try {
                t.join(2000);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
            }
        }
        synchronized (pen) {
            synchronized (this) {
                if (dec != 0) {
                    if (tells()) {
                        System.out.println("decoder " + name + " closed: " + frames + " decoded, " + shown
                                + " shown (" + nativeShown(dec, 1) + " by the graphics chip), " + dropped
                                + " skipped by the app, " + late + " more than 20 ms late, worst "
                                + worst / 1000000 + " ms");
                    }
                    empty();
                    nativeClose(dec);
                    dec = 0;
                }
                surface = null;
                for (int i = 0; i < in.length; i++) {
                    in[i] = null;
                }
                freeIn.clear();
                told = null;
                shownFormat = null;
                dead = false;
                frames = 0;
                shown = 0;
                dropped = 0;
                late = 0;
                worst = 0;
            }
        }
    }

    private void loop() {
        try {
            decode();
        } catch (RuntimeException error) {
            fail(error);
        }
    }

    private void decode() {
        ByteBuffer info = room(80);
        while (true) {
            int i;
            int g;
            synchronized (this) {
                while (!dead && !(running && (!work.isEmpty() || more) && waitingOut < (video ? 5 : 12))) {
                    try {
                        wait();
                    } catch (InterruptedException error) {
                        return;
                    }
                }
                if (dead) {
                    return;
                }
                i = work.isEmpty() ? -1 : work.peek();
                g = gen;
                more = false;
            }
            synchronized (busy) {
                synchronized (this) {
                    if (dead) {
                        return;
                    }
                    if (g != gen) {
                        continue;
                    }
                }
                Slot s = i < 0 ? null : in[i];
                boolean end = s != null && (s.flags & EOS) != 0;
                if (end) {
                    lastEnd = s.pts;
                }
                long r;
                if (s == null) {
                    r = -11;
                } else if ((s.flags & CONFIG) != 0 && s.n > 0 && !end) {
                    byte[] b = new byte[s.n];
                    ByteBuffer m = s.mem.duplicate();
                    m.position(0);
                    m.get(b);
                    synchronized (this) {
                        csd.add(b);
                        nativeClose(dec);
                        dec = 0;
                        try {
                            open();
                        } catch (RuntimeException error) {
                            fail(error);
                            return;
                        }
                    }
                    r = 0;
                } else {
                    r = s.n > 0 ? nativeSend(dec, s.mem, s.n, s.pts, 0) : 0;
                    if (r == 0 && end) {
                        r = nativeSend(dec, null, 0, 0, 1);
                    }
                    if (r == -5 && tells()) {
                        System.out.println("decoder: damaged data at " + s.pts);
                    }
                }
                if (r != -11) {
                    synchronized (this) {
                        work.poll();
                        s.n = 0;
                        if (async) {
                            if (running) {
                                post(IN, i, null);
                            }
                        } else {
                            freeIn.add(i);
                            notifyAll();
                        }
                    }
                }
                while (true) {
                    if (!room()) {
                        synchronized (this) {
                            more = true;
                        }
                        break;
                    }
                    long f = nativeGet(dec, info);
                    long k = info.getLong(0);
                    if (k == 0) {
                        take(f, info);
                        continue;
                    }
                    if (k == 2 && !ended) {
                        ended = true;
                        Slot o = slot();
                        o.n = 0;
                        o.flags = EOS;
                        o.pts = lastEnd;
                        give(o);
                    } else if (k == 3) {
                        fail(wrong("the decoder stopped"));
                        return;
                    }
                    break;
                }
            }
        }
    }

    private void fail(RuntimeException error) {
        System.out.println("decoder " + name + ": " + error);
        broken = true;
        if (async) {
            post(ERROR, 0, CODEC_ERROR.call(-1, 0, String.valueOf(error.getMessage())));
        }
        synchronized (this) {
            notifyAll();
        }
    }

    private synchronized boolean room() {
        return waitingOut < (video ? 5 : 12);
    }

    private synchronized Slot slot() {
        for (int i = 0; i < out.length; i++) {
            if (!out[i].out) {
                out[i].out = true;
                waitingOut++;
                return out[i];
            }
        }
        throw wrong("no output buffer");
    }

    private void give(Slot o) {
        synchronized (this) {
            int i = 0;
            while (i < out.length && out[i] != o) {
                i++;
            }
            if (i == out.length) {
                return;
            }
            if (async) {
                // Android's handler wants the change of format on its own, then what the buffer holds.
                if (o.format != null) {
                    shownFormat = o.format;
                    o.format = null;
                    post(FORMAT, 0, new HashMap<>(shownFormat));
                }
                MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
                info.set(0, o.n, o.pts, o.flags);
                post(OUT, i, info);
            } else {
                ready.add(i);
                notifyAll();
            }
        }
    }

    private void take(long f, ByteBuffer v) {
        Slot o = slot();
        o.pts = v.getLong(8);
        o.flags = 0;
        o.format = null;
        int a = (int) v.getLong(16);
        int b = (int) v.getLong(24);
        int n = (int) v.getLong(32);
        frames++;
        Map<String, Object> m = told;
        if (video
                ? m == null || num(m, "width", 0) != a || num(m, "height", 0) != b
                : m == null || num(m, "sample-rate", 0) != a || num(m, "channel-count", 0) != b) {
            m = new HashMap<>();
            m.put("mime", video ? "video/raw" : "audio/raw");
            if (video) {
                w = a;
                h = b;
                m.put("width", a);
                m.put("height", b);
                m.put("stride", even(a));
                m.put("slice-height", even(b));
                m.put("color-format", surface != null ? 0x7F000789 : 21);
                m.put("crop-left", 0);
                m.put("crop-top", 0);
                m.put("crop-right", a - 1);
                m.put("crop-bottom", b - 1);
                m.put("color-range", v.getLong(40) == 1 ? 1 : 2);
                m.put("color-standard", v.getLong(48) == 9 ? 6 : v.getLong(48) == 1 || h >= 720 ? 1 : 4);
                m.put("color-transfer", v.getLong(56) == 16 ? 6 : v.getLong(56) == 18 ? 7 : 3);
                if (turn != 0) {
                    m.put("rotation-degrees", turn);
                }
            } else {
                m.put("sample-rate", a);
                m.put("channel-count", b);
                m.put("pcm-encoding", pcm);
            }
            told = m;
            o.format = m;
        }
        if (video) {
            o.frame = f;
            o.n = surface != null ? 8 : even(a) * even(b) * 3 / 2;
        } else {
            int size = n * b * (pcm == 4 ? 4 : 2);
            o.n = nativeSound(dec, f, outIndex(o), Math.max(size, 8192));
            nativeFree(dec, f);
        }
        give(o);
    }

    private void pause(long us, boolean forOut) {
        long end = us < 0 ? Long.MAX_VALUE : System.nanoTime() + us * 1000;
        while (!dead && running && (forOut ? ready : freeIn).isEmpty()) {
            long left = (end - System.nanoTime()) / 1000000;
            if (us == 0 || us > 0 && left <= 0) {
                return;
            }
            try {
                wait(us < 0 ? 200 : Math.max(1, left));
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
                return;
            }
        }
    }

    public static int native_dequeueInputBuffer(Object s, long us) {
        Codec c = of(s);
        synchronized (c) {
            if (c.broken) {
                throw wrong("the decoder stopped");
            }
            if (c.encoder) {
                if (c.inputSurface != null) {
                    return TRY;
                }
                return c.freeIn.isEmpty() ? TRY : c.freeIn.poll();
            }
            c.pause(us, false);
            return c.freeIn.isEmpty() ? TRY : c.freeIn.poll();
        }
    }

    public static int native_dequeueOutputBuffer(Object s, MediaCodec.BufferInfo b, long us) {
        Codec c = of(s);
        synchronized (c) {
            if (c.broken) {
                throw wrong("the decoder stopped");
            }
            if (c.encoder) {
                if (!c.encoderFormatSent) {
                    c.encoderFormatSent = true;
                    return CHANGED;
                }
                long end = us < 0 ? Long.MAX_VALUE : System.nanoTime() + us * 1000;
                Integer i;
                while ((i = c.nextPacket()) == null) {
                    long left = end - System.nanoTime();
                    if (left <= 0 || !c.running) {
                        return TRY;
                    }
                    try {
                        c.wait(Math.max(1, Math.min(left / 1_000_000, LOOK_MS)));
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        return TRY;
                    }
                }
                Slot o = c.out[i];
                b.set(0, o.n, o.pts, o.flags);
                return i;
            }
            c.pause(us, true);
            Integer i = c.ready.peek();
            if (i == null) {
                return TRY;
            }
            Slot o = c.out[i];
            if (o.format != null) {
                c.shownFormat = o.format;
                o.format = null;
                return CHANGED;
            }
            c.ready.poll();
            b.set(0, o.n, o.pts, o.flags);
            return i;
        }
    }

    /** The next packet of an encoder, or null. */
    private Integer nextPacket() {
        if (ready.isEmpty() && waitingOut < out.length) {
            pollEncoder();
        }
        return ready.poll();
    }

    /** An encoder with callbacks: hands out its packets as they come, until its end. */
    private void encodeLoop() {
        try {
            synchronized (this) {
                while (running && worker == Thread.currentThread()) {
                    Integer i = nextPacket();
                    if (i == null) {
                        // Pictures come to an input surface without a word to us.
                        wait(inputSurface != null ? LOOK_MS : 0);
                        continue;
                    }
                    if (!encoderFormatSent) {
                        encoderFormatSent = true;
                        post(FORMAT, 0, encodedFormat());
                    }
                    Slot o = out[i];
                    MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
                    info.set(0, o.n, o.pts, o.flags);
                    post(OUT, i, info);
                    if ((o.flags & EOS) != 0) {
                        return;
                    }
                }
            }
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        } catch (RuntimeException error) {
            fail(error);
        }
    }

    // Takes one packet from the encoder, if it has one, into a free output slot.
    private void pollEncoder() {
        if (enc == null || broken) {
            return;
        }
        Slot o = slot();
        ByteBuffer info = room(64);
        int cap = 2 * 1024 * 1024;
        int n = enc.get(info, o.index, cap);
        info.position(0);
        long[] v = new long[8];
        info.asLongBuffer().get(v);
        if (n == -12) {
            n = enc.get(info, o.index, (int) Math.max(v[1], 4 * 1024 * 1024));
            info.position(0);
            info.asLongBuffer().get(v);
        }
        if (n < 0) {
            o.out = false;
            waitingOut--;
            return;
        }
        if (v[0] == 0) {
            o.n = n;
            o.pts = v[1];
            o.flags = (v[2] & 1) != 0 ? 1 : 0;
            o.format = null;
            lastEncPts = v[1];
            ready.add(o.index);
        } else if (v[0] == 2) {
            o.n = 0;
            o.pts = lastEncPts;
            o.flags = EOS;
            o.format = null;
            ready.add(o.index);
        } else if (v[0] == 3) {
            o.out = false;
            waitingOut--;
            broken = true;
            throw wrong("the encoder stopped");
        } else {
            o.out = false;
            waitingOut--;
        }
    }

    public static void native_queueInputBuffer(Object s, int i, int off, int n, long pts, int flags) {
        Codec c = of(s);
        synchronized (c) {
            Slot x = c.in[i];
            if (c.encoder) {
                ByteBuffer data = n > 0 ? c.enc.input(i, c.inSize) : null;
                int r = c.enc.send(data, off, n, pts, (flags & EOS) != 0);
                if (r < 0) {
                    throw wrong("the encoder refused a buffer (" + r + ")");
                }
                if (c.async) {
                    if (c.running) {
                        c.post(IN, i, null);
                    }
                } else {
                    c.freeIn.add(i);
                }
                c.notifyAll();
                return;
            }
            if (n > 0) {
                if (x.mem == null || x.mem.capacity() < n) {
                    x.mem = room(Math.max(n, 4096));
                }
                nativeTake(c.dec, i, off, x.mem, n);
            }
            x.n = n;
            x.pts = pts;
            x.flags = flags;
            c.work.add(i);
            c.notifyAll();
        }
    }

    public static void native_queueInputBuffers(Object s, int i, Object[] infos) {
        int from = Integer.MAX_VALUE;
        int to = 0;
        int f = 0;
        long t = 0;
        for (Object o : infos) {
            MediaCodec.BufferInfo b = (MediaCodec.BufferInfo) o;
            if (b.offset < from) {
                from = b.offset;
                t = b.presentationTimeUs;
            }
            to = Math.max(to, b.offset + b.size);
            f |= b.flags;
        }
        native_queueInputBuffer(s, i, from, to - from, t, f);
    }

    public static void native_queueSecureInputBuffer(Object s, int i, int off, MediaCodec.CryptoInfo info,
            long pts, int flags) {
        throw wrong("protected films are not possible");
    }

    public static void native_queueSecureInputBuffers(Object s, int i, Object[] infos, Object[] cryptoInfos) {
        throw wrong("protected films are not possible");
    }

    public static Map<String, Object> getOutputFormatNative(Object s, int i) {
        return getFormatNative(s, false);
    }

    public static Map<String, Object> getFormatNative(Object s, boolean input) {
        Codec c = of(s);
        synchronized (c) {
            if (input) {
                return new HashMap<>(c.asked);
            }
            if (c.encoder) {
                return c.encodedFormat();
            }
            return new HashMap<>(c.shownFormat != null ? c.shownFormat : c.asked);
        }
    }

    /** What an encoder makes, with what a player needs before the first packet. */
    private Map<String, Object> encodedFormat() {
        Map<String, Object> m = new HashMap<>(asked);
        m.put("mime", mime);
        if (video) {
            m.put("width", w);
            m.put("height", h);
        } else {
            m.put("sample-rate", rate);
            m.put("channel-count", ch);
        }
        byte[] extra = enc != null ? enc.extra() : new byte[0];
        if (extra.length > 0) {
            if (mime.equals("video/avc")) {
                // SPS and PPS, each with its start code, as Android's encoders give them.
                int second = startCodeAt(extra, 4);
                if (second > 0) {
                    m.put("csd-0", ByteBuffer.wrap(extra, 0, second).slice());
                    m.put("csd-1", ByteBuffer.wrap(extra, second, extra.length - second).slice());
                } else {
                    m.put("csd-0", ByteBuffer.wrap(extra));
                }
            } else {
                m.put("csd-0", ByteBuffer.wrap(extra));
            }
        }
        return m;
    }

    private static int startCodeAt(byte[] b, int from) {
        for (int i = from; i + 3 < b.length; i++) {
            if (b[i] == 0 && b[i + 1] == 0 && (b[i + 2] == 1 || (b[i + 2] == 0 && b[i + 3] == 1))) {
                return i;
            }
        }
        return -1;
    }

    public static void releaseOutputBuffer(Object s, int i, boolean render, boolean timed, long ns) {
        Codec c = of(s);
        long f;
        long pts;
        int g;
        synchronized (c) {
            Slot o = c.out[i];
            if (!o.out) {
                return;
            }
            f = o.frame;
            pts = o.pts;
            o.frame = 0;
            g = c.gen;
            if (!render || c.surface == null || f == 0) {
                if (f != 0) {
                    nativeFree(c.dec, f);
                    c.dropped++;
                }
                o.out = false;
                c.waitingOut--;
                c.notifyAll();
                return;
            }
            o.out = false;
            c.waitingOut--;
            c.notifyAll();
        }
        long wait = timed ? ns - System.nanoTime() : 0;
        if (wait > 3000000 && wait < 1000000000L) {
            Screen.at(ns, () -> c.show(f, pts, ns, g));
        } else {
            c.show(f, pts, timed ? ns : 0, g);
        }
    }

    private void show(long f, long pts, long ns, int g) {
        synchronized (pen) {
            long now = System.nanoTime();
            if (dec != 0 && surface != null && g == gen) {
                int r = nativeShow(dec, f, surface, w, h);
                if (r == 0) {
                    shown++;
                    if (ns != 0) {
                        long l = now - ns;
                        if (l > 20000000) {
                            late++;
                        }
                        if (l > worst) {
                            worst = l;
                        }
                    }
                    if (tellRendered) {
                        post(RENDERED, 0, 0, rendered(pts, System.nanoTime()));
                    }
                } else if (tells()) {
                    System.out.println("picture not shown: " + r);
                }
            } else if (tells()) {
                System.out.println("picture not shown: dec " + dec + " " + surface + " " + g + "/" + gen);
            }
            nativeFree(dec, f);
        }
    }

    private static Object rendered(long pts, long ns) {
        try {
            Class<?> type = Class.forName("android.media.MediaCodec$FrameRenderedEvent");
            return type.getDeclaredConstructor(long.class, long.class).newInstance(pts, ns);
        } catch (ReflectiveOperationException error) {
            return null;
        }
    }

    public static ByteBuffer getBuffer(Object s, boolean input, int i) {
        Codec c = of(s);
        synchronized (c) {
            if (input) {
                return c.encoder ? c.enc.input(i, c.inSize) : nativeInput(c.dec, i, c.inSize);
            }
            Slot o = c.out[i];
            if (!o.out || !c.encoder && c.video && c.surface != null) {
                return null;
            }
            if (c.encoder) {
                ByteBuffer r = c.enc.output(i, Math.max(1, o.n));
                if (r != null) {
                    r.order(ByteOrder.nativeOrder());
                }
                return r;
            }
            c.plain(o, i);
            ByteBuffer r = nativeOutput(c.dec, i, Math.max(1, o.n));
            if (r != null) {
                r.order(ByteOrder.nativeOrder());
            }
            return r;
        }
    }

    /** The colours come in pairs, so lines and heights in memory are even. */
    private static int even(int size) {
        return (size + 1) & ~1;
    }

    private void plain(Slot o, int i) {
        if (o.frame == 0) {
            return;
        }
        int n = even(w) * even(h) * 3 / 2;
        nativeCopy(dec, o.frame, i, w, h, 0);
        nativeFree(dec, o.frame);
        o.frame = 0;
        o.n = n;
    }

    private static int outIndex(Slot o) {
        return o.index;
    }

    public static ByteBuffer[] getBuffers(Object s, boolean input) {
        Codec c = of(s);
        ByteBuffer[] all = new ByteBuffer[input ? c.in.length : c.out.length];
        for (int i = 0; i < all.length; i++) {
            if (c.encoder) {
                all[i] = input ? c.enc.input(i, c.inSize) : c.enc.output(i, 2 * 1024 * 1024);
            } else {
                all[i] = input
                        ? nativeInput(c.dec, i, c.inSize)
                        : nativeOutput(
                                c.dec, i, c.video ? Math.max(1, even(c.w) * even(c.h) * 3 / 2) : 65536);
            }
        }
        return all;
    }

    public static Image getImage(Object s, boolean input, int i) {
        if (input) {
            return null;
        }
        Codec c = of(s);
        synchronized (c) {
            Slot o = c.out[i];
            if (!o.out || !c.video || c.surface != null) {
                return null;
            }
            c.plain(o, i);
            int line = even(c.w);
            int n = line * even(c.h);
            ByteBuffer all = nativeOutput(c.dec, i, n + n / 2);
            if (all == null) {
                return null;
            }
            all.order(ByteOrder.nativeOrder());
            all.position(0);
            ByteBuffer y = all.slice();
            y.limit(n);
            ByteBuffer u = all.duplicate();
            u.position(n);
            u.limit(n + n / 2 - 1);
            u = u.slice();
            ByteBuffer v = all.duplicate();
            v.position(n + 1);
            v.limit(n + n / 2);
            v = v.slice();
            ByteBuffer[] p = {y, u, v};
            try {
                return (Image) IMAGE_NEW.call(
                        p,
                        new int[] {line, line, line},
                        new int[] {1, 2, 2},
                        c.w,
                        c.h,
                        35,
                        true,
                        o.pts,
                        0,
                        0,
                        new android.graphics.Rect(0, 0, c.w, c.h),
                        0L);
            } catch (RuntimeException error) {
                return null;
            }
        }
    }

    // ---- our own native side (runtime/native/codec.c) ----

    static native long nativeOpen(String mime, ByteBuffer extra, int extraSize, int width, int height,
            int chip, int pcm);

    static native void nativeClose(long dec);

    /** Lets go of the window. */
    private static native void nativeLeave(long dec);

    static native int nativeStart(long dec);

    static native int nativeFlush(long dec);

    static native int nativeSend(long dec, ByteBuffer data, int size, long pts, int end);

    static native long nativeGet(long dec, ByteBuffer info);

    static native void nativeFree(long dec, long frame);

    static native int nativeSound(long dec, long frame, int index, int size);

    static native int nativeCopy(long dec, long frame, int index, int width, int height, int kind);

    static native ByteBuffer nativeInput(long dec, int index, int size);

    static native ByteBuffer nativeOutput(long dec, int index, int size);

    static native int nativeTake(long dec, int index, int offset, ByteBuffer out, int size);

    static native int nativeShow(long dec, long frame, Surface surface, int width, int height);

    static native long nativeShown(long dec, int chip);

    static native int nativeChip(String mime);

    static native String nativeProblem();

    /** Calls at a given time, on a thread of its own: releaseOutputBuffer's time. */
    private static final class Screen {
        private static final PriorityQueue<Object[]> QUEUE =
                new PriorityQueue<>((a, b) -> Long.compare((Long) a[0], (Long) b[0]));
        private static Thread thread;

        private Screen() {}

        static synchronized void at(long ns, Runnable run) {
            QUEUE.add(new Object[] {ns, run});
            if (thread == null) {
                thread = new Thread(Screen::loop, "decoder clock");
                thread.setDaemon(true);
                thread.start();
            }
            Screen.class.notifyAll();
        }

        private static void loop() {
            while (true) {
                Object[] next;
                synchronized (Screen.class) {
                    while (true) {
                        next = QUEUE.peek();
                        long wait = next == null ? 0 : ((Long) next[0] - System.nanoTime()) / 1000000;
                        if (next != null && wait <= 0) {
                            break;
                        }
                        try {
                            Screen.class.wait(next == null ? 0 : Math.max(1, wait));
                        } catch (InterruptedException error) {
                            return;
                        }
                    }
                    QUEUE.poll();
                }
                try {
                    ((Runnable) next[1]).run();
                } catch (RuntimeException error) {
                    System.out.println("decoder clock: " + error);
                }
            }
        }
    }
}
