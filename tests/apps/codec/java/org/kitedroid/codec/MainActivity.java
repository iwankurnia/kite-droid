package org.kitedroid.codec;

import android.app.Activity;
import android.media.Image;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.List;

/**
 * Decodes the made-up films with MediaCodec, as an app does: the list of codecs, a film to memory with the
 * right picture numbers, a sound film to its tone, flush and the end of stream (M5.3, docs/media.md).
 * The films are in the app's own folder; the test copies them in.
 */
public class MainActivity extends Activity {
    private static final String TAG = "codec";
    private static final File FILMS = new File("/data/user/0/org.kitedroid.codec/films");
    private static final int W = 160, H = 120, FRAMES = 12, FPS = 10, BARS = 8, BAR_W = 16, BAR_Y = 50;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(new TextView(this));
        Thread decoder = new Thread(this::run, "decoder");
        decoder.start();
    }

    private void run() {
        try {
            list();
            pictures();
            flush();
            sound();
            Log.i(TAG, "done");
        } catch (Throwable error) {
            Log.i(TAG, "failed: " + error, error);
            Log.i(TAG, "done");
        }
    }

    private static byte[] read(String name) throws IOException {
        File file = new File(FILMS, name);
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

    private static int startCode(byte[] data, int from) {
        for (int i = from; i + 2 < data.length; i++) {
            if (data[i] == 0 && data[i + 1] == 0 && data[i + 2] == 1) {
                return i;
            }
        }
        return -1;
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
            int type = nal[0] & 0x1F;
            if (type == 6 || type == 7 || type == 8 || type == 9) {
                params = withStart(params, nal);
            } else {
                packets.add(withStart(params, nal));
            }
            i = j;
        }
        return packets;
    }

    private static List<byte[]> adtsPackets(byte[] data) {
        List<byte[]> packets = new ArrayList<>();
        int i = 0;
        while (i + 7 <= data.length) {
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
        throw new IllegalStateException("no input buffer came");
    }

    private void list() {
        MediaCodecInfo[] infos = new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos();
        Log.i(TAG, "list " + infos.length + " codecs");
        for (MediaCodecInfo info : infos) {
            for (String type : info.getSupportedTypes()) {
                if (type.equals("video/avc")) {
                    Log.i(TAG, "avc " + info.getName() + " chip " + info.isHardwareAccelerated());
                }
            }
        }
    }

    private void pictures() throws IOException {
        List<byte[]> packets = h264Packets(read("h264.h264"));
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
                Log.i(TAG, "format " + f.getInteger("width") + "x" + f.getInteger("height"));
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
            Log.i(TAG, "picture " + got + " code " + codeOf(image) + " at " + info.presentationTimeUs);
            image.close();
            codec.releaseOutputBuffer(out, false);
            got++;
        }
        codec.stop();
        codec.release();
        Log.i(TAG, "pictures " + got);
    }

    private void flush() throws IOException {
        List<byte[]> packets = h264Packets(read("h264.h264"));
        MediaCodec codec = MediaCodec.createDecoderByType("video/avc");
        codec.configure(MediaFormat.createVideoFormat("video/avc", W, H), null, null, 0);
        codec.start();
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        List<Integer> codes = new ArrayList<>();
        for (int n = 0; n < 6; n++) {
            send(codec, packets.get(n), n * 1000000L / FPS, 0);
            codes.addAll(drain(codec, info, 1));
        }
        Log.i(TAG, "before flush " + codes);
        codec.flush();
        codes.clear();
        for (int n = 4; n < 8; n++) {
            send(codec, packets.get(n), n * 1000000L / FPS, 0);
            codes.addAll(drain(codec, info, 1));
        }
        codec.stop();
        codec.release();
        Log.i(TAG, "after flush " + codes);
    }

    private static List<Integer> drain(MediaCodec codec, MediaCodec.BufferInfo info, int want) {
        List<Integer> codes = new ArrayList<>();
        long deadline = System.nanoTime() + 5_000_000_000L;
        while (codes.size() < want && System.nanoTime() < deadline) {
            int out = codec.dequeueOutputBuffer(info, 10000);
            if (out < 0) {
                continue;
            }
            Image image = codec.getOutputImage(out);
            codes.add(codeOf(image));
            image.close();
            codec.releaseOutputBuffer(out, false);
        }
        return codes;
    }

    private void sound() throws IOException {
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
                rate = codec.getOutputFormat().getInteger("sample-rate");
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
            buf.order(java.nio.ByteOrder.LITTLE_ENDIAN);
            for (int i = 0; i + 1 < info.size; i += 2) {
                samples.add(buf.getShort(i));
            }
            codec.releaseOutputBuffer(out, false);
        }
        codec.stop();
        codec.release();
        int frames = samples.size() / 2;
        int from = frames / 10, to = frames - frames / 10;
        int crossings = 0;
        for (int i = from + 1; i < to; i++) {
            if ((samples.get(2 * i) < 0) != (samples.get(2 * (i - 1)) < 0)) {
                crossings++;
            }
        }
        double hz = to > from ? crossings / 2.0 * rate / (to - from) : 0;
        Log.i(TAG, "sound rate " + rate + " frames " + frames + " hz " + Math.round(hz));
    }
}
