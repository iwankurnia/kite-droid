import android.media.*; import java.nio.*; import java.util.*;
/** Android's native decoder calls, answered with the same decoders as the Java ones. */
public class Ndk {
    static class One { MediaCodec c; long cb; ByteBuffer id = Media.room(16); final Map<Integer, ByteBuffer> in = new HashMap<>(), out = new HashMap<>(); final Set<Integer> old = new HashSet<>(); } static final Map<Long, One> all = new java.util.concurrent.ConcurrentHashMap<>();
    static final String LIB = "libmediandk.so"; static final Map<String, Long> fns = new HashMap<>(); static final String[] INTS = {"width", "height", "sample-rate", "channel-count", "max-input-size", "rotation-degrees", "pcm-encoding", "is-adts", "color-format", "stride", "slice-height", "crop-left", "crop-top", "crop-right", "crop-bottom", "color-range", "color-standard", "color-transfer", "frame-rate", "low-latency", "priority", "bitrate"};
    static long real(String n, long... a) { Long f = fns.get(n); if (f == null) fns.put(n, f = Gl.near(LIB, n)); return Gl.go(f, a[0], a.length > 1 ? a[1] : 0, a.length > 2 ? a[2] : 0, a.length > 3 ? a[3] : 0, 0, 0); }
    static String text(long at) { if (at == 0) return null; ByteBuffer b = Gl.buffer(at, 4096); byte[] r = new byte[4096]; int n = 0; while (n < 4095 && (r[n] = b.get(n)) != 0) n++; return new String(r, 0, n); }
    static MediaFormat from(long f) throws Exception {
        ByteBuffer o = Media.room(16); long at = Media.at(o); String mime = (real("AMediaFormat_getString", f, Media.at(Media.text("mime")), at) & 255) != 0 ? text(o.getLong(0)) : null; MediaFormat m = new MediaFormat(); if (mime != null) m.setString("mime", mime);
        for (String k : INTS) { ByteBuffer t = Media.text(k); if ((real("AMediaFormat_getInt32", f, Media.at(t), at) & 255) != 0) m.setInteger(k, o.getInt(0)); } for (int i = 0; i < 3; i++) { ByteBuffer t = Media.text("csd-" + i); if ((real("AMediaFormat_getBuffer", f, Media.at(t), at, at + 8) & 255) != 0 && o.getLong(8) > 0) { byte[] d = new byte[(int) o.getLong(8)]; Gl.buffer(o.getLong(0), d.length).get(d); m.setByteBuffer("csd-" + i, ByteBuffer.wrap(d)); } } return m;
    }
    static long to(MediaFormat m) { long f = real("AMediaFormat_new", 0); ByteBuffer k = Media.text("mime"), v = Media.text(m.getString("mime")); real("AMediaFormat_setString", f, Media.at(k), Media.at(v)); for (String i : INTS) if (m.containsKey(i)) try { int n = m.getInteger(i); ByteBuffer t = Media.text(i); real("AMediaFormat_setInt32", f, Media.at(t), n); } catch (ClassCastException e) { } return f; }
    static void info(long at, MediaCodec.BufferInfo b) { ByteBuffer o = Gl.buffer(at, 24).order(ByteOrder.nativeOrder()); o.putInt(0, b.offset); o.putInt(4, b.size); o.putLong(8, b.presentationTimeUs); o.putInt(16, b.flags); }
    static long call(int op, long h, long a, long b, long c, long d, long e) {
        try {
            if (op == 0) { One o = new One(); String n = text(a); o.c = b == 1 ? MediaCodec.createDecoderByType(n) : MediaCodec.createByCodecName(n); long at = Media.at(o.id); all.put(at, o); return at; }
            One o = all.get(h); if (o == null) return -10004; MediaCodec x = o.c;
            switch (op) {
                case 1: { if (o.cb != 0) listen(h, o); x.configure(from(a), b == 0 ? null : Gl.fromWindow(b), null, (int) c); return 0; } case 2: x.start(); return 0; case 3: x.stop(); o.in.clear(); o.out.clear(); return 0; case 4: x.flush(); o.in.clear(); o.out.clear(); return 0; case 5: all.remove(h); x.release(); return 0;
                case 6: { ByteBuffer m = c == 1 ? x.getInputBuffer((int) a) : x.getOutputBuffer((int) a); ByteBuffer n = Gl.buffer(b, 8).order(ByteOrder.nativeOrder()); if (m == null) { n.putLong(0, 0); return 0; } n.putLong(0, m.capacity()); (c == 1 ? o.in : o.out).put((int) a, m); return Media.at(m); }
                case 7: return x.dequeueInputBuffer(a); case 8: x.queueInputBuffer((int) a, (int) b, (int) c, d, (int) e); return 0; case 9: { MediaCodec.BufferInfo i = new MediaCodec.BufferInfo(); int r = x.dequeueOutputBuffer(i, b); if (r >= 0) info(a, i); return r; } case 10: return to(a == 1 ? x.getInputFormat() : x.getOutputFormat());
                case 11: if (b == 2) x.releaseOutputBuffer((int) a, c); else x.releaseOutputBuffer((int) a, b != 0); return 0; case 12: x.setOutputSurface(Gl.fromWindow(a)); return 0; case 13: { byte[] n = x.getName().getBytes(); ByteBuffer t = Gl.buffer(a, 128); t.put(n).put((byte) 0); return 0; } case 14: o.cb = a; return 0; default: return -10002;
            }
        } catch (Throwable t) { System.out.println("native decoder, call " + op + ": " + t); return op == 0 || op == 6 || op == 10 ? 0 : -10000; }
    }
    static void listen(long h, One o) {
        ByteBuffer k = Gl.buffer(o.cb, 48).order(ByteOrder.nativeOrder()); long in = k.getLong(0), out = k.getLong(8), format = k.getLong(16), error = k.getLong(24), user = k.getLong(32); android.os.HandlerThread t = new android.os.HandlerThread("native-decoder"); t.start();
        o.c.setCallback(new MediaCodec.Callback() {
            @Override public void onInputBufferAvailable(MediaCodec c, int i) { if (in != 0) Gl.go(in, h, user, i, 0, 0, 0); } @Override public void onOutputBufferAvailable(MediaCodec c, int i, MediaCodec.BufferInfo b) { ByteBuffer m = Media.room(24); info(Media.at(m), b); if (out != 0) Gl.go(out, h, user, i, Media.at(m), 0, 0); }
            @Override public void onError(MediaCodec c, MediaCodec.CodecException e) { if (error != 0) Gl.go(error, h, user, -10000, 0, Media.at(Media.text("decoder stopped")), 0); } @Override public void onOutputFormatChanged(MediaCodec c, MediaFormat f) { if (format != 0) Gl.go(format, h, user, to(f), 0, 0, 0); }
        }, new android.os.Handler(t.getLooper()));
    }
}
