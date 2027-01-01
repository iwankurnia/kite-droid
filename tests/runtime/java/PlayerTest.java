package org.kitedroid.media;

import android.media.MediaDataSource;
import android.media.MediaPlayer;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;

/**
 * MediaPlayer inside Android, called as an app calls it: a film's length and size after prepare, the
 * sources it takes, reset and release, and a film with no sound playing to its end (M5.4, docs/media.md).
 * Sound needs the desktop, so it is played in tests/desk/test_player.py. The films are made by
 * tests/runtime/make_films.py; KD_FILMS says where they are.
 */
public final class PlayerTest {
    private static final int W = 160, H = 120;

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

    private static String path(String name) {
        return new File(films(), name).getPath();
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

    private static void waitFor(MediaPlayer p, long most) throws InterruptedException {
        long end = System.nanoTime() + most * 1000000L;
        while (p.getDuration() <= 0 && System.nanoTime() < end) {
            Thread.sleep(5);
        }
    }

    public void testAFilmIsPreparedWithItsLengthAndSize() throws IOException {
        MediaPlayer p = new MediaPlayer();
        p.setDataSource(path("film.mp4"));
        p.prepare();
        assert Math.abs(p.getDuration() - 1200) < 100 : p.getDuration();
        assert p.getVideoWidth() == W : p.getVideoWidth();
        assert p.getVideoHeight() == H : p.getVideoHeight();
        assert p.getCurrentPosition() == 0 : p.getCurrentPosition();
        assert !p.isPlaying() : "playing before start";
        p.release();
    }

    public void testASongIsPreparedWithItsLength() throws IOException {
        MediaPlayer p = new MediaPlayer();
        p.setDataSource(path("music.mp3"));
        p.prepare();
        assert Math.abs(p.getDuration() - 1000) < 100 : p.getDuration();
        assert p.getVideoWidth() == 0 && p.getVideoHeight() == 0 : "a song has a picture";
        p.release();
    }

    public void testAFileDescriptorAndAnOffset() throws IOException {
        byte[] data = read("film.mp4");
        File wrapped = File.createTempFile("kite-player-", ".bin");
        wrapped.deleteOnExit();
        try (FileOutputStream w = new FileOutputStream(wrapped)) {
            w.write(new byte[400]);
            w.write(data);
            w.write(new byte[400]);
        }
        try (FileInputStream in = new FileInputStream(wrapped)) {
            MediaPlayer p = new MediaPlayer();
            p.setDataSource(in.getFD(), 400, data.length);
            p.prepare();
            assert Math.abs(p.getDuration() - 1200) < 100 : p.getDuration();
            assert p.getVideoWidth() == W : p.getVideoWidth();
            p.release();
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
        MediaPlayer p = new MediaPlayer();
        p.setDataSource(source);
        p.prepare();
        assert Math.abs(p.getDuration() - 1200) < 100 : p.getDuration();
        p.release();
    }

    public void testPrepareAsyncAnswersWithTheLength() throws IOException, InterruptedException {
        MediaPlayer p = new MediaPlayer();
        p.setDataSource(path("film.mp4"));
        p.prepareAsync();
        waitFor(p, 5000);
        assert Math.abs(p.getDuration() - 1200) < 100 : p.getDuration();
        assert p.getVideoWidth() == W : p.getVideoWidth();
        p.release();
    }

    public void testAFilmWithNoSoundPlaysToItsEnd() throws IOException, InterruptedException {
        MediaPlayer p = new MediaPlayer();
        p.setDataSource(path("silent.mp4"));
        p.prepare();
        assert Math.abs(p.getDuration() - 1200) < 100 : p.getDuration();
        p.start();
        long end = System.nanoTime() + 5000000000L;
        while (p.isPlaying() && System.nanoTime() < end) {
            Thread.sleep(5);
        }
        assert !p.isPlaying() : "still playing after the film";
        assert Math.abs(p.getCurrentPosition() - p.getDuration()) < 50
                : p.getCurrentPosition() + " of " + p.getDuration();
        p.release();
    }

    public void testVolumeLoopingAndReset() throws IOException {
        MediaPlayer p = new MediaPlayer();
        p.setDataSource(path("film.mp4"));
        p.prepare();
        p.setVolume(0.5f, 0.25f);
        p.setLooping(true);
        assert p.isLooping() : "not looping";
        p.setLooping(false);
        assert !p.isLooping() : "still looping";
        p.reset();
        assert p.getDuration() == 0 : "a reset player still knows its length: " + p.getDuration();
        assert p.getVideoWidth() == 0 : "a reset player still knows its size: " + p.getVideoWidth();
        p.release();
    }

    public void testWhatIsNotAFilmSaysWhy() throws IOException {
        File junk = File.createTempFile("kite-junk-", ".bin");
        junk.deleteOnExit();
        try (FileOutputStream w = new FileOutputStream(junk)) {
            w.write(new byte[4096]);
        }
        MediaPlayer p = new MediaPlayer();
        boolean threw = false;
        try {
            p.setDataSource(junk.getPath());
            p.prepare();
        } catch (IOException | RuntimeException error) {
            threw = true;
        }
        assert threw : "junk was taken for a film";
        p.release();
    }
}
