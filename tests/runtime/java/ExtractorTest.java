package org.kitedroid.media;

import android.media.MediaDataSource;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.kitedroid.Hidden;

/**
 * MediaExtractor inside Android, called as an app calls it: the tracks of a film, its samples, seeking to a
 * key picture, a file inside a file, a MediaDataSource, an internet address and a playlist (M5.4,
 * docs/media.md). The films are made by tests/runtime/make_films.py; KD_FILMS says where they are.
 */
public final class ExtractorTest {
    private static final int W = 160, H = 120, FRAMES = 12, FPS = 10;

    static {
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

    private static byte[] read(File file) throws IOException {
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

    private static byte[] read(String name) throws IOException {
        return read(new File(films(), name));
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> fileFormat(MediaExtractor e) {
        return (Map<String, Object>) Hidden.method(MediaExtractor.class, "getFileFormatNative").call(e);
    }

    private static int videoTrack(MediaExtractor e) {
        for (int t = 0; t < e.getTrackCount(); t++) {
            String mime = e.getTrackFormat(t).getString(MediaFormat.KEY_MIME);
            if (mime != null && mime.startsWith("video/")) {
                return t;
            }
        }
        return -1;
    }

    private static int audioTrack(MediaExtractor e) {
        for (int t = 0; t < e.getTrackCount(); t++) {
            String mime = e.getTrackFormat(t).getString(MediaFormat.KEY_MIME);
            if (mime != null && mime.startsWith("audio/")) {
                return t;
            }
        }
        return -1;
    }

    private static final class Sample {
        int track;
        long time;
        int size;
        int flags;
        byte[] data;
    }

    private static List<Sample> samples(MediaExtractor e, int most) {
        List<Sample> got = new ArrayList<>();
        ByteBuffer buffer = ByteBuffer.allocateDirect(1 << 20);
        while (got.size() < most) {
            int size = e.readSampleData(buffer, 0);
            if (size < 0) {
                break;
            }
            Sample s = new Sample();
            s.track = e.getSampleTrackIndex();
            s.time = e.getSampleTime();
            s.size = size;
            s.flags = e.getSampleFlags();
            s.data = new byte[size];
            buffer.position(0);
            buffer.get(s.data);
            got.add(s);
            if (!e.advance()) {
                break;
            }
        }
        return got;
    }

    public void testAFilmHasItsTracksAndSamples() throws IOException {
        MediaExtractor e = new MediaExtractor();
        e.setDataSource(new File(films(), "film.mp4").getPath());
        assert e.getTrackCount() == 2 : e.getTrackCount();
        int video = videoTrack(e);
        int audio = audioTrack(e);
        assert video >= 0 && audio >= 0 : video + " " + audio;
        MediaFormat vf = e.getTrackFormat(video);
        assert "video/avc".equals(vf.getString(MediaFormat.KEY_MIME)) : vf;
        assert vf.getInteger(MediaFormat.KEY_WIDTH) == W : vf;
        assert vf.getInteger(MediaFormat.KEY_HEIGHT) == H : vf;
        assert vf.getInteger(MediaFormat.KEY_FRAME_RATE) == FPS : vf;
        assert vf.getLong(MediaFormat.KEY_DURATION) > 800000 : vf;
        ByteBuffer csd = vf.getByteBuffer("csd-0");
        assert csd != null && csd.remaining() > 0 : "no codec data";
        MediaFormat af = e.getTrackFormat(audio);
        assert "audio/mp4a-latm".equals(af.getString(MediaFormat.KEY_MIME)) : af;
        assert af.getInteger(MediaFormat.KEY_SAMPLE_RATE) == 44100 : af;
        assert af.getInteger(MediaFormat.KEY_CHANNEL_COUNT) == 2 : af;
        assert af.getByteBuffer("csd-0") != null : "no codec data for the sound";
        Map<String, Object> file = fileFormat(e);
        assert "video/mp4".equals(file.get("mime")) : file;
        e.selectTrack(video);
        e.selectTrack(audio);
        List<Sample> got = samples(e, 200);
        List<Sample> pictures = new ArrayList<>();
        List<Sample> sounds = new ArrayList<>();
        for (Sample s : got) {
            if (s.track == video) {
                pictures.add(s);
            } else if (s.track == audio) {
                sounds.add(s);
            }
        }
        assert pictures.size() == FRAMES : pictures.size();
        for (int n = 0; n < FRAMES; n++) {
            Sample s = pictures.get(n);
            assert s.time == n * 1000000L / FPS : n + ": " + s.time;
            assert (s.flags & MediaExtractor.SAMPLE_FLAG_SYNC) != 0 == (n % 4 == 0) : n + ": " + s.flags;
            assert s.size > 0 : n;
        }
        assert sounds.size() >= 40 : sounds.size();
        assert sounds.get(0).time >= 0 && sounds.get(0).time < 50000 : sounds.get(0).time;
        e.release();
    }

    public void testSeekingLandsOnAKeyPicture() throws IOException {
        MediaExtractor e = new MediaExtractor();
        e.setDataSource(new File(films(), "film.mp4").getPath());
        int video = videoTrack(e);
        e.selectTrack(video);
        e.seekTo(500000, MediaExtractor.SEEK_TO_PREVIOUS_SYNC);
        assert e.getSampleTrackIndex() == video : e.getSampleTrackIndex();
        assert (e.getSampleFlags() & MediaExtractor.SAMPLE_FLAG_SYNC) != 0 : "not a key picture";
        assert e.getSampleTime() <= 500000 && e.getSampleTime() >= 300000 : e.getSampleTime();
        e.seekTo(500000, MediaExtractor.SEEK_TO_NEXT_SYNC);
        assert (e.getSampleFlags() & MediaExtractor.SAMPLE_FLAG_SYNC) != 0 : "not a key picture";
        assert e.getSampleTime() >= 500000 : e.getSampleTime();
        e.seekTo(0, MediaExtractor.SEEK_TO_CLOSEST_SYNC);
        assert e.getSampleTime() == 0 : e.getSampleTime();
        e.release();
    }

    public void testSelectingTheSoundKeepsTheFirstPicture() throws IOException {
        MediaExtractor e = new MediaExtractor();
        e.setDataSource(new File(films(), "film.mp4").getPath());
        int video = videoTrack(e);
        int audio = audioTrack(e);
        e.selectTrack(video);
        e.selectTrack(audio);
        List<Sample> got = samples(e, 200);
        Sample firstPicture = null;
        for (Sample s : got) {
            if (s.track == video) {
                firstPicture = s;
                break;
            }
        }
        assert firstPicture != null && firstPicture.time == 0 : "the first picture was skipped";
        e.release();
    }

    public void testAFileDescriptorAndAnOffset() throws IOException {
        File film = new File(films(), "film.mp4");
        byte[] data = read(film);
        File wrapped = File.createTempFile("kite-wrapped-", ".bin");
        wrapped.deleteOnExit();
        try (FileOutputStream w = new FileOutputStream(wrapped)) {
            byte[] junk = new byte[400];
            w.write(junk);
            w.write(data);
            w.write(junk);
        }
        try (FileInputStream in = new FileInputStream(wrapped)) {
            MediaExtractor e = new MediaExtractor();
            e.setDataSource(in.getFD(), 400, data.length);
            assert e.getTrackCount() == 2 : e.getTrackCount();
            e.selectTrack(videoTrack(e));
            List<Sample> got = samples(e, 20);
            assert got.size() == FRAMES : got.size();
            e.release();
        }
        try (FileInputStream in = new FileInputStream(film)) {
            MediaExtractor e = new MediaExtractor();
            e.setDataSource(in.getFD(), 0, film.length());
            assert e.getTrackCount() == 2 : e.getTrackCount();
            e.release();
        }
    }

    public void testAMediaDataSourceIsRead() throws IOException {
        byte[] data = read("film.mp4");
        MediaDataSource source = new MediaDataSource() {
            @Override
            public int readAt(long position, byte[] buffer, int offset, int size) {
                if (position >= data.length) {
                    return -1;
                }
                int n = (int) Math.min(size, data.length - position);
                System.arraycopy(data, (int) position, buffer, offset, n);
                return n;
            }

            @Override
            public long getSize() {
                return data.length;
            }

            @Override
            public void close() {}
        };
        MediaExtractor e = new MediaExtractor();
        e.setDataSource(source);
        assert e.getTrackCount() == 2 : e.getTrackCount();
        e.selectTrack(videoTrack(e));
        assert samples(e, 20).size() == FRAMES;
        e.release();
    }

    public void testASongIsOneTrackWithItsFormat() throws IOException {
        MediaExtractor e = new MediaExtractor();
        e.setDataSource(new File(films(), "music.mp3").getPath());
        assert e.getTrackCount() == 1 : e.getTrackCount();
        MediaFormat f = e.getTrackFormat(0);
        assert "audio/mpeg".equals(f.getString(MediaFormat.KEY_MIME)) : f;
        assert f.getInteger(MediaFormat.KEY_SAMPLE_RATE) == 44100 : f;
        assert f.getInteger(MediaFormat.KEY_CHANNEL_COUNT) == 2 : f;
        assert f.getLong(MediaFormat.KEY_DURATION) > 900000 : f;
        assert "audio/mpeg".equals(fileFormat(e).get("mime")) : fileFormat(e);
        e.release();
    }

    private static final class Server implements AutoCloseable {
        private final ServerSocket socket;
        private final File dir;
        private final Thread thread;
        private volatile boolean stop;

        Server(File dir) throws IOException {
            this.dir = dir;
            socket = new ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"));
            thread = new Thread(this::serve, "test http");
            thread.setDaemon(true);
            thread.start();
        }

        String url(String path) {
            return "http://127.0.0.1:" + socket.getLocalPort() + "/" + path;
        }

        private void serve() {
            while (!stop) {
                try (Socket s = socket.accept()) {
                    BufferedReader r = new BufferedReader(
                            new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
                    String line = r.readLine();
                    while (true) {
                        String h = r.readLine();
                        if (h == null || h.isEmpty()) {
                            break;
                        }
                    }
                    OutputStream out = s.getOutputStream();
                    String path = line == null ? "" : line.split(" ")[1];
                    File f = new File(dir, path.startsWith("/") ? path.substring(1) : path);
                    if (!f.isFile()) {
                        out.write("HTTP/1.0 404 Not Found\r\n\r\n".getBytes(StandardCharsets.UTF_8));
                    } else {
                        byte[] data = read(f);
                        out.write(("HTTP/1.0 200 OK\r\nContent-Length: " + data.length
                                + "\r\nConnection: close\r\n\r\n").getBytes(StandardCharsets.UTF_8));
                        out.write(data);
                    }
                    out.flush();
                } catch (IOException error) {
                    if (stop) {
                        return;
                    }
                }
            }
        }

        @Override
        public void close() throws IOException {
            stop = true;
            socket.close();
        }
    }

    public void testAnInternetAddressAndAPlaylist() throws IOException {
        try (Server server = new Server(films())) {
            MediaExtractor e = new MediaExtractor();
            e.setDataSource(server.url("film.mp4"));
            assert e.getTrackCount() == 2 : e.getTrackCount();
            e.selectTrack(videoTrack(e));
            assert samples(e, 20).size() == FRAMES;
            e.release();

            MediaExtractor hls = new MediaExtractor();
            hls.setDataSource(server.url("hls/index.m3u8"));
            assert hls.getTrackCount() == 2 : hls.getTrackCount();
            int video = videoTrack(hls);
            hls.selectTrack(video);
            List<Sample> got = samples(hls, 40);
            assert got.size() == FRAMES : got.size();
            hls.release();
        }
    }

    public void testAPlaylistOnDisk() throws IOException {
        MediaExtractor e = new MediaExtractor();
        e.setDataSource(new File(films(), "hls/index.m3u8").getPath());
        assert e.getTrackCount() == 2 : e.getTrackCount();
        e.selectTrack(videoTrack(e));
        assert samples(e, 40).size() == FRAMES;
        e.release();
    }

    public void testWhatIsNotAFilmSaysWhy() throws IOException {
        File junk = File.createTempFile("kite-junk-", ".bin");
        junk.deleteOnExit();
        try (FileOutputStream w = new FileOutputStream(junk)) {
            byte[] data = new byte[4096];
            for (int i = 0; i < data.length; i++) {
                data[i] = (byte) (i * 7);
            }
            w.write(data);
        }
        MediaExtractor e = new MediaExtractor();
        try {
            e.setDataSource(junk.getPath());
            throw new AssertionError("junk opened");
        } catch (IOException expected) {
            assert expected.getMessage() != null && !expected.getMessage().isEmpty() : expected;
        }
        e.release();
    }
}
