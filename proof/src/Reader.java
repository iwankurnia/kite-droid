import android.media.*; import java.io.*; import java.nio.*; import java.util.*;
/** Android's MediaExtractor: takes films and music files apart. */
public class Reader {
    long in; int tracks; final Set<Integer> picked = new TreeSet<>(); final ByteBuffer v = Media.room(96); boolean end = true, moved;
    static Reader of(Object s) { Reader r = (Reader) Media.mine(s); if (r == null) Media.mine(s, r = new Reader()); return r; }
    static int number(FileDescriptor f) { try { return (Integer) App.call(f, "getInt$"); } catch (Throwable t) { return -1; } }
    boolean open(FileDescriptor f, long off, long len) { close(); in = Media.kite("km_in_open", number(f), off, len > 0x7000000000000000L ? 0 : len); if (in == 0) return false; Media.kite("km_in_track", in, -1, Media.at(v), Media.at(name), 0); tracks = (int) v.getLong(0); return true; }
    void close() { if (in != 0) Media.kite("km_in_close", in); in = 0; picked.clear(); end = true; moved = false; } final ByteBuffer name = Media.room(64);
    /** A source that only answers questions (MediaDataSource) becomes a file in memory first. */
    static File copy(Object source) throws IOException { try { File t = File.createTempFile("media", null, new File("/data/local/tmp").isDirectory() ? new File("/data/local/tmp") : new File("/data")); try (FileOutputStream o = new FileOutputStream(t)) { byte[] b = new byte[65536]; long p = 0; int n; while ((n = (Integer) App.call(source, "readAt", p, b, 0, b.length)) > 0) { o.write(b, 0, n); p += n; } } return t; } catch (IOException e) { throw e; } catch (Throwable e) { throw new IOException(e); } }
    /** Track facts in Android's words; null for tracks nobody can play. */
    Map<String, Object> format(int t) {
        if (Media.kite("km_in_track", in, t, Media.at(v), Media.at(name), 0) != 0) throw new IllegalArgumentException(); Map<String, Object> m = new HashMap<>(); String k = Media.text(name); int kind = (int) v.getLong(0), n = (int) v.getLong(56); m.put("mime", k); m.put("track-id", t + 1); if (v.getLong(24) > 0) m.put("durationUs", v.getLong(24)); if (v.getLong(48) > 0) m.put("bitrate", (int) v.getLong(48));
        if (kind == 1) { m.put("width", (int) v.getLong(8)); m.put("height", (int) v.getLong(16)); if (v.getLong(40) > 0) m.put("frame-rate", (int) (v.getLong(40) + 500) / 1000); if (v.getLong(32) != 0) m.put("rotation-degrees", (int) v.getLong(32)); m.put("max-input-size", Math.max(65536, (int) (v.getLong(8) * v.getLong(16) * 3 / 4))); } else if (kind == 2) { m.put("sample-rate", (int) v.getLong(8)); m.put("channel-count", (int) v.getLong(16)); }
        if (n > 0) { byte[] e = new byte[n]; ByteBuffer x = Media.room(n); Media.kite("km_in_track", in, t, Media.at(v), Media.at(name), Media.at(x)); x.get(e); if (k.equals("audio/vorbis") && e.length > 3 && e[0] == 2) { int i = 1, a = 0, b = 0; while (e[i] == (byte) 255) { a += 255; i++; } a += e[i++] & 255; while (e[i] == (byte) 255) { b += 255; i++; } b += e[i++] & 255; m.put("csd-0", ByteBuffer.wrap(Arrays.copyOfRange(e, i, i + a))); m.put("csd-1", ByteBuffer.wrap(Arrays.copyOfRange(e, i + a + b, e.length))); } else if (k.equals("audio/flac") && e.length == 34) { byte[] f = new byte[42]; System.arraycopy(new byte[] {'f', 'L', 'a', 'C', (byte) 0x80, 0, 0, 34}, 0, f, 0, 8); System.arraycopy(e, 0, f, 8, 34); m.put("csd-0", ByteBuffer.wrap(f)); } else m.put("csd-0", ByteBuffer.wrap(e)); }
        return m;
    }
    static void setDataSource(Object s, FileDescriptor f, long off, long len) throws IOException { if (!of(s).open(f, off, len)) throw new IOException("Failed to instantiate extractor."); }
    static void setDataSource(Object s, MediaDataSource d) throws IOException { File t = copy(d); try (FileInputStream i = new FileInputStream(t)) { setDataSource(s, i.getFD(), 0, 0); } finally { t.delete(); } }
    static void nativeSetDataSource(Object s, Object http, String path, String[] k, String[] v) throws IOException { if (path.startsWith("file://")) path = path.substring(7); if (path.contains("://")) throw new IOException("only files yet: " + path.replaceAll("[?].*", "")); try (FileInputStream i = new FileInputStream(path)) { setDataSource(s, i.getFD(), 0, 0); } }
    static int getTrackCount(Object s) { return of(s).tracks; }
    static Object getTrackFormatNative(Object s, int t) { return of(s).format(t); }
    static Object getFileFormatNative(Object s) { Reader r = of(s); Map<String, Object> m = new HashMap<>(); Media.kite("km_in_track", r.in, -1, Media.at(r.v), Media.at(r.name), 0); String n = Media.text(r.name); m.put("mime", n.contains("mp4") ? "video/mp4" : n.contains("matroska") ? "video/x-matroska" : n.contains("ogg") ? "application/ogg" : n.contains("mp3") ? "audio/mpeg" : "application/" + n); return m; }
    void next() { end = Media.kite("km_in_next", in, Media.at(v)) != 0; }
    static void selectTrack(Object s, int t) { Reader r = of(s); if (t < 0 || t >= r.tracks) throw new IllegalArgumentException(); if (r.picked.add(t)) { Media.kite("km_in_pick", r.in, t, 1); if (!r.moved) { Media.kite("km_in_seek", r.in, 0, 0); r.next(); } } }
    static void unselectTrack(Object s, int t) { Reader r = of(s); r.picked.remove(t); Media.kite("km_in_pick", r.in, t, 0); }
    static void seekTo(Object s, long us, int how) { Reader r = of(s); r.moved = true; Media.kite("km_in_seek", r.in, us, how); r.next(); }
    static boolean advance(Object s) { Reader r = of(s); r.moved = true; if (!r.end) r.next(); return !r.end; }
    static int readSampleData(Object s, ByteBuffer b, int off) { Reader r = of(s); if (r.end) return -1; int n = (int) r.v.getLong(24); if (b.isDirect()) { if (b.capacity() - off < n) throw new IllegalArgumentException("buffer too small"); Media.kite("km_in_data", r.in, Media.at(b) + off, n); } else { ByteBuffer t = Media.room(n); Media.kite("km_in_data", r.in, Media.at(t), n); System.arraycopy(bytes(t, n), 0, b.array(), b.arrayOffset() + off, n); } b.position(off).limit(off + n); return n; }
    static byte[] bytes(ByteBuffer t, int n) { byte[] a = new byte[n]; t.position(0); t.get(a); return a; }
    static int getSampleTrackIndex(Object s) { Reader r = of(s); return r.end ? -1 : (int) r.v.getLong(0); }
    static long getSampleTime(Object s) { Reader r = of(s); return r.end ? -1 : r.v.getLong(8); }
    static long getSampleSize(Object s) { Reader r = of(s); return r.end ? -1 : r.v.getLong(24); }
    static int getSampleFlags(Object s) { Reader r = of(s); return r.end ? -1 : r.v.getLong(16) != 0 ? 1 : 0; }
    static boolean getSampleCryptoInfo(Object s, Object i) { return false; } static long getCachedDuration(Object s) { return -1; } static boolean hasCacheReachedEndOfStream(Object s) { return true; } static Object native_getMetrics(Object s) { return new android.os.PersistableBundle(); }
    static void release(Object s) { Reader r = (Reader) Media.drop(s); if (r != null) r.close(); } static void native_finalize(Object s) { release(s); }
}
