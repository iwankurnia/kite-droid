package org.kitedroid.media;

import android.media.Image;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.Looper;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * MediaCodec inside Android, called as an app calls it: the list of codecs, a film decoded to memory with the
 * right picture numbers, a sound film decoded to its tone, flush and the end of stream (M5.3, docs/media.md).
 * The films are made by tests/runtime/make_films.py; KD_FILMS says where they are.
 */
public final class CodecTest {
    private static final int W = 160, H = 120, FRAMES = 12, FPS = 10, BARS = 8, BAR_W = 16, BAR_Y = 50;

    static {
        // What an app gets before its own code runs (AppStart's "sound" stage).
        Media.install();
    }

    private static File films() {
        String env = System.getenv("KD_FILMS");
        File dir = new File(env != null ? env : "/src/build/films");
        if (!dir.isDirectory()) {
            throw new AssertionError("no films in " + dir + ": run tools/kd build");
        }
        return dir;
    }

    private static byte[] read(String name) throws IOException {
        File file = new File(films(), name);
        byte[] all = new byte[(int) file.length()];
        try (FileInputStream in = new FileInputStream(file)) {
            int at = 0;
            while (at < all.length) {
                int n = in.read(all, at, all.length - at);
                if (n < 0) {
                    break;
                }
                at += n;
            }
        }
        return all;
    }

    // --- the films' shapes: Annex B H.264 and ADTS AAC ---

    private static int startCode(byte[] data, int from) {
        for (int i = from; i + 2 < data.length; i++) {
            if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1) {
                return i;
            }
        }
        return -1;
    }

    private static List<byte[]> annexb(byte[] data) {
        List<byte[]> nals = new ArrayList<>();
        int i = startCode(data, 0);
        while (i >= 0) {
            int start = i + 3;
            int j = startCode(data, start);
            int end = j >= 0 ? j : data.length;
            while (end > start && data[end - 1] == 0) {
                end--;
            }
            byte[] nal = new byte[end - start];
            System.arraycopy(data, start, nal, 0, nal.length);
            nals.add(nal);
            i = j;
        }
        return nals;
    }

    private static byte[] withStart(byte[] params, byte[] nal) {
        byte[] packet = new byte[params.length + 4 + nal.length];
        System.arraycopy(params, 0, packet, 0, params.length);
        packet[params.length + 3] = 1;
        System.arraycopy(nal, 0, packet, params.length + 4, nal.length);
        return packet;
    }

    private static List<byte[]> h264Packets(byte[] data) {
        List<byte[]> packets = new ArrayList<>();
        byte[] params = new byte[0];
        for (byte[] nal : annexb(data)) {
            int type = nal[0] & 0x1F;
            if (type == 6 || type == 7 || type == 8 || type == 9) {
                params = withStart(params, nal);
                continue;
            }
            packets.add(withStart(params, nal));
        }
        return packets;
    }

    private static List<byte[]> adtsPackets(byte[] data) {
        List<byte[]> packets = new ArrayList<>();
        int i = 0;
        while (i + 7 <= data.length) {
            if ((data[i] & 0xFF) != 0xFF || (data[i + 1] & 0xF0) != 0xF0) {
                throw new AssertionError("not ADTS at " + i);
            }
            int n = ((data[i + 3] & 3) << 11) | ((data[i + 4] & 0xFF) << 3) | ((data[i + 5] & 0xFF) >> 5);
            byte[] packet = new byte[n];
            System.arraycopy(data, i, packet, 0, n);
            packets.add(packet);
            i += n;
        }
        return packets;
    }

    private static int codeOf(Image image) {
        Image.Plane y = image.getPlanes()[0];
        ByteBuffer buf = y.getBuffer();
        int stride = y.getRowStride();
        int code = 0;
        for (int i = 0; i < BARS; i++) {
            int x = i * BAR_W + BAR_W / 2;
            if ((buf.get(BAR_Y * stride + x) & 0xFF) > 128) {
                code |= 1 << i;
            }
        }
        return code;
    }

    private static void send(MediaCodec codec, byte[] data, long pts, int flags) {
        long deadline = System.nanoTime() + 5_000_000_000L;
        while (System.nanoTime() < deadline) {
            int i = codec.dequeueInputBuffer(10000);
            if (i >= 0) {
                ByteBuffer buf = codec.getInputBuffer(i);
                buf.clear();
                if (data.length > 0) {
                    buf.put(data);
                }
                codec.queueInputBuffer(i, 0, data.length, pts, flags);
                return;
            }
        }
        throw new AssertionError("no input buffer came");
    }

    // --- the tests ---

    public void testTheListSaysWhatWeDecode() {
        int count = MediaCodecList.getCodecCount();
        assert count > 0 : count;
        boolean avc = false, aac = false, chip = false;
        Set<String> names = new HashSet<>();
        for (int i = 0; i < count; i++) {
            MediaCodecInfo info = MediaCodecList.getCodecInfoAt(i);
            assert names.add(info.getName()) : "two codecs are called " + info.getName();
            assert info.getSupportedTypes().length == 1 : info.getName();
            for (String type : info.getSupportedTypes()) {
                if (type.equals("video/avc")) {
                    avc = true;
                    chip |= info.isHardwareAccelerated();
                    MediaCodecInfo.CodecCapabilities caps = info.getCapabilitiesForType(type);
                    assert caps.profileLevels.length > 0 : "no profiles for " + info.getName();
                }
                if (type.equals("audio/mp4a-latm")) {
                    aac = true;
                }
            }
        }
        assert avc && aac : "avc=" + avc + " aac=" + aac;
        MediaCodecList list = new MediaCodecList(MediaCodecList.REGULAR_CODECS);
        String name = list.findDecoderForFormat(MediaFormat.createVideoFormat("video/avc", W, H));
        assert name != null && name.contains("avc") : name;
        if (chip) {
            MediaCodecInfo first = MediaCodecList.getCodecInfoAt(0);
            assert first.isHardwareAccelerated() : first.getName();
        }
    }

    // T207: Android's extractor gives two headers, ours three; SoundPool and apps' players use either.
    public void testVorbisDecodesWithTwoHeadersAndWithThree() throws IOException {
        for (boolean two : new boolean[] {true, false}) {
            MediaExtractor film = new MediaExtractor();
            film.setDataSource(new File(films(), "vorbis.ogg").getPath());
            MediaFormat format = film.getTrackFormat(0);
            if (two) {
                format.setByteBuffer("csd-1", format.getByteBuffer("csd-2"));
                format.removeKey("csd-2");
            }
            film.selectTrack(0);
            MediaCodec codec = MediaCodec.createDecoderByType("audio/vorbis");
            codec.configure(format, null, null, 0);
            codec.start();
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            int bytes = 0;
            long deadline = System.nanoTime() + 10_000_000_000L;
            while (bytes < 16384 && System.nanoTime() < deadline) {
                int in = codec.dequeueInputBuffer(1000);
                if (in >= 0) {
                    int size = film.readSampleData(codec.getInputBuffer(in), 0);
                    codec.queueInputBuffer(in, 0, Math.max(size, 0), film.getSampleTime(),
                            size < 0 ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
                    film.advance();
                }
                int out = codec.dequeueOutputBuffer(info, 1000);
                if (out >= 0) {
                    bytes += info.size;
                    codec.releaseOutputBuffer(out, false);
                }
            }
            codec.release();
            film.release();
            assert bytes >= 16384 : (two ? "two" : "three") + " headers: " + bytes + " bytes";
        }
    }

    public void testAFilmDecodesToTheRightPictures() throws IOException {
        List<byte[]> packets = h264Packets(read("h264.h264"));
        assert packets.size() == FRAMES : packets.size();
        MediaCodec codec = MediaCodec.createDecoderByType("video/avc");
        codec.configure(MediaFormat.createVideoFormat("video/avc", W, H), null, null, 0);
        codec.start();
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int sent = 0, got = 0;
        boolean ended = false;
        long deadline = System.nanoTime() + 10_000_000_000L;
        while (got < FRAMES && System.nanoTime() < deadline) {
            if (sent < packets.size()) {
                send(codec, packets.get(sent), sent * 1000000L / FPS, 0);
                sent++;
            } else if (!ended) {
                send(codec, new byte[0], 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                ended = true;
            }
            int out = codec.dequeueOutputBuffer(info, 10000);
            if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat f = codec.getOutputFormat();
                assert f.getInteger("width") == W && f.getInteger("height") == H : f;
                continue;
            }
            if (out < 0) {
                continue;
            }
            if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                codec.releaseOutputBuffer(out, false);
                break;
            }
            Image image = codec.getOutputImage(out);
            assert image != null : "no image for buffer " + out;
            assert image.getWidth() == W && image.getHeight() == H
                    : image.getWidth() + "x" + image.getHeight();
            assert info.presentationTimeUs == got * 1000000L / FPS
                    : "picture " + got + " at " + info.presentationTimeUs;
            assert codeOf(image) == got : "picture " + got + " has the wrong number " + codeOf(image);
            image.close();
            codec.releaseOutputBuffer(out, false);
            got++;
        }
        codec.stop();
        codec.release();
        assert got == FRAMES : got + " pictures of " + FRAMES;
    }

    public void testCallbacksTellOfTheFormatAndThenTheBuffers() throws Exception {
        List<byte[]> packets = h264Packets(read("h264.h264"));
        HandlerThread thread = new HandlerThread("callbacks");
        thread.start();
        // A codec made on a thread with no loop has nothing to hang its callbacks on.
        if (Looper.myLooper() == null) {
            Looper.prepare();
        }
        MediaCodec codec = MediaCodec.createDecoderByType("video/avc");
        List<String> told = new ArrayList<>();
        CountDownLatch done = new CountDownLatch(1);
        int[] sent = {0};
        codec.setCallback(new MediaCodec.Callback() {
            @Override
            public void onInputBufferAvailable(MediaCodec c, int i) {
                if (sent[0] > packets.size()) {
                    return;
                }
                int n = sent[0]++;
                boolean last = n == packets.size();
                byte[] data = last ? new byte[0] : packets.get(n);
                c.getInputBuffer(i).put(data);
                c.queueInputBuffer(i, 0, data.length, n * 1000000L / FPS,
                        last ? MediaCodec.BUFFER_FLAG_END_OF_STREAM : 0);
            }

            @Override
            public void onOutputBufferAvailable(MediaCodec c, int i, MediaCodec.BufferInfo info) {
                boolean end = (info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0;
                if (!end) {
                    told.add(String.valueOf(info.presentationTimeUs));
                }
                c.releaseOutputBuffer(i, false);
                if (end) {
                    done.countDown();
                }
            }

            @Override
            public void onError(MediaCodec c, MediaCodec.CodecException error) {
                told.add("error " + error);
                done.countDown();
            }

            @Override
            public void onOutputFormatChanged(MediaCodec c, MediaFormat f) {
                told.add("format " + f.getInteger("width") + " " + c.getOutputFormat().getInteger("width"));
            }
        }, new Handler(thread.getLooper()));
        codec.configure(MediaFormat.createVideoFormat("video/avc", W, H), null, null, 0);
        codec.start();
        assert done.await(10, TimeUnit.SECONDS) : told;
        codec.stop();
        codec.release();
        thread.quit();
        assert told.get(0).equals("format " + W + " " + W) && told.size() == FRAMES + 1 : told;
    }

    public void testVorbisStartsFromTheHeadersAsAnExtractorOrAnAppGivesThem() throws IOException {
        MediaExtractor from = new MediaExtractor();
        from.setDataSource(new File(films(), "vorbis.ogg").getPath());
        MediaFormat ours = from.getTrackFormat(0);
        // Android's own extractor gives two: who it is, and the code books.
        MediaFormat theirs = MediaFormat.createAudioFormat("audio/vorbis",
                ours.getInteger(MediaFormat.KEY_SAMPLE_RATE), ours.getInteger(MediaFormat.KEY_CHANNEL_COUNT));
        theirs.setByteBuffer("csd-0", ours.getByteBuffer("csd-0").duplicate());
        theirs.setByteBuffer("csd-1", ours.getByteBuffer("csd-2").duplicate());
        for (MediaFormat format : new MediaFormat[] {ours, theirs}) {
            MediaCodec codec = MediaCodec.createDecoderByType("audio/vorbis");
            codec.configure(format, null, null, 0);
            codec.start();
            codec.release();
        }
        from.release();
    }

    public void testFlushThenAKeyframeLandsOnTheRightPicture() throws IOException {
        List<byte[]> packets = h264Packets(read("h264.h264"));
        MediaCodec codec = MediaCodec.createDecoderByType("video/avc");
        codec.configure(MediaFormat.createVideoFormat("video/avc", W, H), null, null, 0);
        codec.start();
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        List<Integer> codes = new ArrayList<>();
        for (int n = 0; n < 6; n++) {
            send(codec, packets.get(n), n * 1000000L / FPS, 0);
            codes.addAll(drain(codec, info, 100_000_000L));
        }
        // The decoder holds pictures back, so some of the first six are still inside it.
        assert codes.size() >= 2 && codes.size() <= 6 : codes;
        for (int i = 0; i < codes.size(); i++) {
            assert codes.get(i) == i : codes;
        }
        codec.flush();
        codes.clear();
        for (int n = 4; n < 8; n++) {
            send(codec, packets.get(n), n * 1000000L / FPS, 0);
            codes.addAll(drain(codec, info, 100_000_000L));
        }
        send(codec, new byte[0], 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
        codes.addAll(drain(codec, info, 2_000_000_000L));
        codec.stop();
        codec.release();
        assert codes.equals(List.of(4, 5, 6, 7)) : codes;
    }

    private static List<Integer> drain(MediaCodec codec, MediaCodec.BufferInfo info, long waitNanos) {
        List<Integer> codes = new ArrayList<>();
        long deadline = System.nanoTime() + waitNanos;
        while (System.nanoTime() < deadline) {
            int out = codec.dequeueOutputBuffer(info, 10000);
            if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                continue;
            }
            if (out < 0) {
                continue;
            }
            if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                codec.releaseOutputBuffer(out, false);
                break;
            }
            Image image = codec.getOutputImage(out);
            assert image != null : "no image for buffer " + out;
            codes.add(codeOf(image));
            image.close();
            codec.releaseOutputBuffer(out, false);
        }
        return codes;
    }

    public void testASoundFilmDecodesToItsTone() throws IOException {
        List<byte[]> packets = adtsPackets(read("aac.aac"));
        MediaCodec codec = MediaCodec.createDecoderByType("audio/mp4a-latm");
        codec.configure(MediaFormat.createAudioFormat("audio/mp4a-latm", 44100, 2), null, null, 0);
        codec.start();
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int sent = 0, rate = 0;
        boolean ended = false;
        List<Short> samples = new ArrayList<>();
        long deadline = System.nanoTime() + 10_000_000_000L;
        while (System.nanoTime() < deadline) {
            if (sent < packets.size()) {
                send(codec, packets.get(sent), sent * 1024L * 1000000L / 44100, 0);
                sent++;
            } else if (!ended) {
                send(codec, new byte[0], 0, MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                ended = true;
            }
            int out = codec.dequeueOutputBuffer(info, 10000);
            if (out == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat f = codec.getOutputFormat();
                rate = f.getInteger("sample-rate");
                assert f.getInteger("channel-count") == 2 : f;
                continue;
            }
            if (out < 0) {
                continue;
            }
            if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                codec.releaseOutputBuffer(out, false);
                break;
            }
            ByteBuffer buf = codec.getOutputBuffer(out);
            assert buf != null : "no sound for buffer " + out;
            buf.order(java.nio.ByteOrder.LITTLE_ENDIAN);
            for (int i = 0; i + 1 < info.size; i += 2) {
                samples.add(buf.getShort(i));
            }
            codec.releaseOutputBuffer(out, false);
        }
        codec.stop();
        codec.release();
        assert rate == 44100 || rate == 48000 : rate;
        int frames = samples.size() / 2;
        assert Math.abs(frames - rate) < rate / 10 : frames + " frames at " + rate;
        // The first and last tenth are the encoder's padding, not the tone.
        int from = frames / 10, to = frames - frames / 10;
        int crossings = 0;
        for (int i = from + 1; i < to; i++) {
            if ((samples.get(2 * i) < 0) != (samples.get(2 * (i - 1)) < 0)) {
                crossings++;
            }
        }
        double hz = crossings / 2.0 * rate / (to - from);
        assert Math.abs(hz - 440) < 20 : hz;
    }
}
