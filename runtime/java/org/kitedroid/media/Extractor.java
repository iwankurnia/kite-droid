package org.kitedroid.media;

import android.media.AudioPresentation;
import android.media.MediaCodec;
import android.media.MediaDataSource;
import android.media.MediaFormat;
import android.os.IBinder;
import android.os.IHwBinder;
import android.os.PersistableBundle;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.lang.ref.WeakReference;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import org.kitedroid.Hidden;

/**
 * MediaExtractor's native methods, answered by runtime/native/extractor.c and the desktop's libkd_media.so
 * (docs/media.md). FFmpeg's demuxers take the file apart; the bytes come from a file descriptor, and an
 * internet address or a playlist is fetched first by the app's own HTTP client into a file of its own.
 */
public final class Extractor {
    private static final String LIBRARY = System.getenv("KD_NATIVE") + "/libkd_extractor.so";

    static {
        System.load(LIBRARY);
    }

    private static final int SEEK_TO_PREVIOUS_SYNC = 0;
    private static final int SEEK_TO_NEXT_SYNC = 1;
    private static final int SEEK_TO_CLOSEST_SYNC = 2;
    private static final Map<Object, Extractor> READERS =
            Collections.synchronizedMap(new IdentityHashMap<>());
    private static final Hidden.Method<FileDescriptor, Integer> FD_INT = Hidden.method(
            FileDescriptor.class, "getInt$");

    private static final int MOST_PLAYLIST = 4 << 20;

    private final WeakReference<Object> self;
    private long handle;
    private int tracks;
    private long duration;
    private long bitrate;
    private long start;
    private boolean moved;
    private boolean any;
    private final boolean[] picked = new boolean[64];
    private boolean have;
    private int current = -1;
    private long currentTime;
    private long currentSize;
    private int currentFlags;
    private final Map<String, Object> fileFormat = new HashMap<>();
    private final Map<Integer, Map<String, Object>> formats = new HashMap<>();
    private final ByteBuffer out = ByteBuffer.allocateDirect(10 * 8).order(ByteOrder.nativeOrder());
    private final ByteBuffer sample = ByteBuffer.allocateDirect(5 * 8).order(ByteOrder.nativeOrder());
    private final ByteBuffer mime = ByteBuffer.allocateDirect(64);
    private final ByteBuffer extra = ByteBuffer.allocateDirect(1 << 16);
    private final ByteBuffer text = ByteBuffer.allocateDirect(4096);
    private final ByteBuffer bytes = ByteBuffer.allocateDirect(1 << 16);
    private final List<File> temps = new ArrayList<>();
    private Source source;
    private boolean cancelled;

    private Extractor(Object owner) {
        self = new WeakReference<>(owner);
    }

    private static Extractor of(Object s) {
        Extractor e = READERS.get(s);
        if (e == null) throw new IllegalStateException("the extractor is not set up");
        return e;
    }

    private static void native_init() {}

    private static void native_setup(Object s) {
        READERS.put(s, new Extractor(s));
    }

    private static void native_finalize(Object s) {
        Extractor e = READERS.remove(s);
        if (e != null) e.close();
    }

    private static void release(Object s) {
        Extractor e = READERS.remove(s);
        if (e != null) e.close();
    }

    private void close() {
        if (handle != 0) {
            nativeClose(handle);
            handle = 0;
        }
        for (File f : temps) f.delete();
        temps.clear();
        have = false;
        current = -1;
    }

    private void open(int kind, String path, int fd, long offset, long length) throws IOException {
        if (handle != 0) {
            nativeClose(handle);
            handle = 0;
        }
        handle = nativeOpen(kind, path, fd, offset, length);
        if (handle == 0) throw new IOException(nativeProblem());
        nativeInfo(handle, out);
        tracks = (int) out.getLong(0);
        duration = out.getLong(8);
        bitrate = out.getLong(16);
        start = out.getLong(24);
        fileFormat.clear();
        formats.clear();
        moved = false;
        any = false;
        have = false;
        current = -1;
        for (int i = 0; i < picked.length; i++) picked[i] = false;
    }

    private static void setDataSource(Object s, FileDescriptor fd, long offset, long length)
            throws IOException {
        int number = FD_INT.call(fd);
        of(s).open(1, null, number, offset, length);
    }

    private static void setDataSource(Object s, MediaDataSource source) throws IOException {
        of(s).open(Source.of(source));
    }

    private void open(Source.Bytes bytes) throws IOException {
        long size = bytes.size();
        Source made = new Source(bytes);
        synchronized (this) {
            if (cancelled) made.cancel();
            source = made;
        }
        try {
            open(2, null, FD_INT.call(made.end()), bytes.seekable() ? 1 : 0, size);
        } finally {
            made.handedOver();
        }
    }

    /** From any thread, before the release: whoever waits for the network in this reader goes on at once. */
    static void cancel(Object s) {
        Extractor e = READERS.get(s);
        if (e == null) return;
        synchronized (e) {
            e.cancelled = true;
            if (e.source != null) e.source.cancel();
        }
    }

    /** On a thread of its own: Android's reader runs in a service, so an app may call it on its main one. */
    private static <T> T away(Callable<T> work) throws IOException {
        FutureTask<T> task = new FutureTask<>(work);
        new Thread(task, "media-open").start();
        try {
            return task.get();
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            throw new IOException(error);
        } catch (ExecutionException error) {
            throw new IOException(error.getCause().getMessage(), error.getCause());
        }
    }

    private void fetched(URL url, Map<String, String> headers) throws IOException {
        Source.Http http = new Source.Http(url, headers);
        boolean kept = false;
        try {
            byte[] head = http.head(64);
            if (isPlaylist(head)) {
                ByteArrayOutputStream all = new ByteArrayOutputStream();
                all.write(head);
                all.write(http.rest().readNBytes(MOST_PLAYLIST));
                open(0, hls(url.toString(), all.toByteArray(), headers).getPath(), 0, 0, 0);
            } else if (http.seekable() || http.size() < 0) {
                kept = true;
                open(http);
            } else {
                // It has an end but is sent only from its start: a film may have its index at the end.
                File file = temp(".bin");
                try (FileOutputStream w = new FileOutputStream(file)) {
                    w.write(head);
                    http.rest().transferTo(w);
                }
                open(0, file.getPath(), 0, 0, 0);
            }
        } finally {
            if (!kept) http.close();
        }
    }

    private static void nativeSetDataSource(Object s, IBinder http, String path, String[] keys,
            String[] values)
            throws IOException {
        Extractor e = of(s);
        Map<String, String> headers = new HashMap<>();
        if (keys != null && values != null) {
            for (int i = 0; i < keys.length && i < values.length; i++) headers.put(keys[i], values[i]);
        }
        if (path == null) throw new IOException("no path");
        String lower = path.toLowerCase();
        if (lower.startsWith("http://") || lower.startsWith("https://")) {
            away(() -> {
                e.fetched(new URL(path), headers);
                return null;
            });
            return;
        }
        String local = path;
        if (lower.startsWith("file://")) local = new URL(path).getPath();
        File file = new File(local);
        if (local.toLowerCase().endsWith(".m3u8") || local.toLowerCase().endsWith(".m3u")) {
            byte[] data;
            try (FileInputStream in = new FileInputStream(file)) {
                data = in.readAllBytes();
            }
            if (isPlaylist(data)) {
                e.open(0, away(() -> e.hls(file.toURI().toString(), data, headers)).getPath(), 0, 0, 0);
                return;
            }
        }
        e.open(0, local, 0, 0, 0);
    }

    private static boolean isPlaylist(byte[] data) {
        String head = new String(data, 0, Math.min(data.length, 64), StandardCharsets.UTF_8).trim();
        return head.startsWith("#EXTM3U");
    }

    // A playlist of segments is fetched whole into one file: FFmpeg's demuxer then reads the stream of
    // segments as one. Android's own HTTP client does the fetching.
    private File hls(String playlistUrl, byte[] playlist, Map<String, String> headers) throws IOException {
        URL base = new URL(playlistUrl);
        File file = temp(".ts");
        try (FileOutputStream w = new FileOutputStream(file)) {
            for (String raw : new String(playlist, StandardCharsets.UTF_8).split("\n")) {
                String line = raw.trim();
                if (line.isEmpty()) continue;
                if (line.startsWith("#EXT-X-MAP:")) {
                    String uri = between(line, "URI=\"", "\"");
                    if (uri != null) copy(new URL(base, uri), headers, w);
                    continue;
                }
                if (line.startsWith("#")) continue;
                copy(new URL(base, line), headers, w);
            }
        }
        return file;
    }

    private static String between(String text, String open, String close) {
        int a = text.indexOf(open);
        if (a < 0) return null;
        int b = text.indexOf(close, a + open.length());
        if (b < 0) return null;
        return text.substring(a + open.length(), b);
    }

    private static void copy(URL url, Map<String, String> headers, FileOutputStream w) throws IOException {
        if ("file".equals(url.getProtocol())) {
            try (InputStream in = new FileInputStream(url.getPath())) {
                in.transferTo(w);
            }
            return;
        }
        Source.Http http = new Source.Http(url, headers);
        try {
            http.rest().transferTo(w);
        } finally {
            http.close();
        }
    }

    private File temp(String suffix) throws IOException {
        String[] places = {System.getProperty("java.io.tmpdir"), "/data/local/tmp", "/data"};
        for (String place : places) {
            if (place == null) continue;
            File dir = new File(place);
            if (!dir.isDirectory()) dir.mkdirs();
            if (!dir.isDirectory() || !dir.canWrite()) continue;
            File file = File.createTempFile("kite-media-", suffix, dir);
            temps.add(file);
            return file;
        }
        throw new IOException("no place for a temporary file");
    }

    private static int getTrackCount(Object s) {
        return of(s).tracks;
    }

    private static Map<String, Object> getFileFormatNative(Object s) {
        Extractor e = of(s);
        if (e.fileFormat.isEmpty()) {
            int n = nativeFormat(e.handle, e.text);
            byte[] raw = new byte[Math.max(0, Math.min(n, e.text.capacity()))];
            e.text.position(0);
            e.text.get(raw);
            String name = new String(raw, StandardCharsets.UTF_8);
            e.fileFormat.put("mime", containerMime(name));
            e.fileFormat.put("durationUs", e.duration);
        }
        return new HashMap<>(e.fileFormat);
    }

    private static String containerMime(String name) {
        if (name.contains("mp4") || name.contains("mov")) return "video/mp4";
        if (name.contains("matroska")) return "video/x-matroska";
        if (name.contains("webm")) return "video/webm";
        if (name.contains("ogg")) return "application/ogg";
        if (name.contains("mp3")) return "audio/mpeg";
        if (name.contains("flac")) return "audio/flac";
        if (name.contains("wav")) return "audio/x-wav";
        if (name.contains("mpegts")) return "video/mp2t";
        if (name.contains("aac")) return "audio/aac";
        if (name.contains("avi")) return "video/avi";
        return "application/octet-stream";
    }

    private static Map<String, Object> getTrackFormatNative(Object s, int t) {
        Extractor e = of(s);
        if (t < 0 || t >= e.tracks) throw new IllegalArgumentException("no track " + t);
        Map<String, Object> cached = e.formats.get(t);
        if (cached != null) return new HashMap<>(cached);
        Map<String, Object> m = new HashMap<>();
        nativeTrack(e.handle, t, e.out, e.mime, e.extra);
        int kind = (int) e.out.getLong(0);
        long first = e.out.getLong(8);
        long second = e.out.getLong(16);
        long rotation = e.out.getLong(24);
        long frameRate = e.out.getLong(32);
        long length = e.out.getLong(40);
        long rate = e.out.getLong(48);
        long extraSize = e.out.getLong(56);
        long headers = e.out.getLong(64);
        long pcm = e.out.getLong(72);
        byte[] raw = new byte[64];
        e.mime.position(0);
        e.mime.get(raw);
        String type = new String(raw, StandardCharsets.UTF_8);
        int end = type.indexOf(0);
        if (end >= 0) type = type.substring(0, end);
        m.put("mime", type);
        if (kind == 1) {
            m.put("width", (int) first);
            m.put("height", (int) second);
            if (frameRate > 0) m.put("frame-rate", (int) ((frameRate + 500) / 1000));
            if (rotation != 0) m.put("rotation-degrees", (int) rotation);
        } else if (kind == 2) {
            m.put("sample-rate", (int) first);
            m.put("channel-count", (int) second);
            if (pcm != 0) m.put("pcm-encoding", (int) pcm);
        }
        if (length > 0) m.put("durationUs", length);
        if (rate > 0) m.put("bitrate", (int) rate);
        if (extraSize > 0) {
            int total = (int) Math.min(extraSize, e.extra.capacity());
            if (type.equals("audio/vorbis") && headers != 0) {
                int a = (int) ((headers >> 32) & 0xffff);
                int b = (int) ((headers >> 16) & 0xffff);
                int c = (int) (headers & 0xffff);
                m.put("csd-0", slice(e.extra, 0, a));
                m.put("csd-1", slice(e.extra, a, b));
                m.put("csd-2", slice(e.extra, a + b, c));
            } else {
                m.put("csd-0", slice(e.extra, 0, total));
            }
        }
        e.formats.put(t, m);
        return new HashMap<>(m);
    }

    private static ByteBuffer slice(ByteBuffer from, int at, int size) {
        byte[] data = new byte[size];
        ByteBuffer d = from.duplicate();
        d.position(at);
        d.get(data, 0, size);
        return ByteBuffer.wrap(data);
    }

    private static void selectTrack(Object s, int t) {
        Extractor e = of(s);
        if (t < 0 || t >= e.tracks) throw new IllegalArgumentException("no track " + t);
        if (e.picked[t]) return;
        e.picked[t] = true;
        nativePick(e.handle, t, 1);
        if (!e.any) {
            e.any = true;
            nativeSeek(e.handle, 0, SEEK_TO_CLOSEST_SYNC);
            e.moved = true;
            e.readNext();
        }
    }

    private static void unselectTrack(Object s, int t) {
        Extractor e = of(s);
        if (t < 0 || t >= e.tracks) throw new IllegalArgumentException("no track " + t);
        if (!e.picked[t]) return;
        e.picked[t] = false;
        nativePick(e.handle, t, 0);
        if (e.current == t) {
            e.have = false;
            e.current = -1;
        }
    }

    private static void seekTo(Object s, long us, int mode) {
        Extractor e = of(s);
        if (e.handle == 0) throw new IllegalStateException("no source");
        if (mode != SEEK_TO_PREVIOUS_SYNC && mode != SEEK_TO_NEXT_SYNC && mode != SEEK_TO_CLOSEST_SYNC) {
            throw new IllegalArgumentException("no such seek mode: " + mode);
        }
        if (nativeSeek(e.handle, us, mode) != 0) throw new IllegalStateException("cannot seek");
        e.moved = true;
        e.have = false;
        e.current = -1;
        e.readNext();
    }

    private boolean readNext() {
        if (handle == 0) throw new IllegalStateException("no source");
        if (!any) {
            have = false;
            current = -1;
            return false;
        }
        if (nativeNext(handle, sample) == 0) {
            have = false;
            current = -1;
            return false;
        }
        current = (int) sample.getLong(0);
        currentTime = sample.getLong(8);
        currentSize = sample.getLong(16);
        currentFlags = (int) sample.getLong(24);
        have = true;
        moved = true;
        return true;
    }

    private static boolean advance(Object s) {
        return of(s).readNext();
    }

    private static int readSampleData(Object s, ByteBuffer buffer, int offset) {
        Extractor e = of(s);
        if (!e.have) return -1;
        int size = (int) e.currentSize;
        if (size <= 0) return 0;
        if (buffer.isDirect()) {
            nativeData(e.handle, buffer, offset, size);
        } else {
            if (size > e.bytes.capacity()) {
                throw new IllegalArgumentException("the sample is larger than " + e.bytes.capacity());
            }
            nativeData(e.handle, e.bytes, 0, size);
            ByteBuffer d = e.bytes.duplicate();
            d.position(0);
            d.limit(size);
            buffer.position(offset);
            buffer.put(d);
        }
        return size;
    }

    private static int getSampleTrackIndex(Object s) {
        Extractor e = of(s);
        return e.have ? e.current : -1;
    }

    private static long getSampleTime(Object s) {
        Extractor e = of(s);
        return e.have ? e.currentTime : -1;
    }

    private static long getSampleSize(Object s) {
        Extractor e = of(s);
        return e.have ? e.currentSize : -1;
    }

    private static int getSampleFlags(Object s) {
        Extractor e = of(s);
        return e.have ? e.currentFlags : 0;
    }

    private static boolean getSampleCryptoInfo(Object s, MediaCodec.CryptoInfo info) {
        return false;
    }

    private static long getCachedDuration(Object s) {
        return -1;
    }

    private static boolean hasCacheReachedEndOfStream(Object s) {
        return true;
    }

    private static void nativeSetMediaCas(Object s, IHwBinder cas) {}

    private static void native_setLogSessionId(Object s, String id) {}

    private static PersistableBundle native_getMetrics(Object s) {
        return new PersistableBundle();
    }

    private static List<AudioPresentation> native_getAudioPresentations(Object s, int t) {
        return new ArrayList<>();
    }

    // For MediaMetadataRetriever: the tags and the picture of the file this extractor has open.
    static String tag(Object s, String name) {
        Extractor e = of(s);
        if (e.handle == 0) return null;
        int n = nativeTag(e.handle, name, e.text);
        if (n < 0) return null;
        int k = Math.min(n, e.text.capacity());
        byte[] raw = new byte[k];
        e.text.position(0);
        e.text.get(raw);
        return new String(raw, StandardCharsets.UTF_8);
    }

    static byte[] cover(Object s) {
        Extractor e = of(s);
        if (e.handle == 0) return null;
        int n = nativeCover(e.handle, null, 0);
        if (n <= 0) return null;
        ByteBuffer buf = ByteBuffer.allocateDirect(n);
        nativeCover(e.handle, buf, n);
        byte[] raw = new byte[n];
        buf.position(0);
        buf.get(raw);
        return raw;
    }

    static Map<String, Object> fileFormat(Object s) {
        return getFileFormatNative(s);
    }

    static Map<String, Object> trackFormat(Object s, int t) {
        return getTrackFormatNative(s, t);
    }

    private static native String nativeProblem();

    private static native long nativeOpen(int kind, String path, int fd, long offset, long length);

    private static native void nativeClose(long handle);

    private static native void nativeInfo(long handle, ByteBuffer out);

    private static native void nativeTrack(long handle, int t, ByteBuffer out, ByteBuffer mime,
            ByteBuffer extra);

    private static native void nativePick(long handle, int t, int on);

    private static native int nativeSeek(long handle, long us, int mode);

    private static native int nativeNext(long handle, ByteBuffer out);

    private static native int nativeData(long handle, ByteBuffer out, int offset, int size);

    private static native int nativeTag(long handle, String name, ByteBuffer out);

    private static native int nativeCover(long handle, ByteBuffer out, int size);

    private static native int nativeFormat(long handle, ByteBuffer out);
}
