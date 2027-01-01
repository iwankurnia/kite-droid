package org.kitedroid.media;

import android.graphics.Bitmap;
import android.media.MediaMetadataRetriever;
import java.io.File;
import java.io.IOException;
import java.util.List;

/**
 * MediaMetadataRetriever inside Android, called as an app calls it: a song's title, artist, album, length
 * and cover; a film's size and a picture at a time with the right number (M5.4, docs/media.md). The films
 * are made by tests/runtime/make_films.py; KD_FILMS says where they are.
 */
public final class MetadataTest {
    private static final int W = 160, H = 120, BARS = 8, BAR_W = 16, BAR_Y = 50;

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

    private static int codeOf(Bitmap picture) {
        int code = 0;
        for (int i = 0; i < BARS; i++) {
            int p = picture.getPixel(i * BAR_W + BAR_W / 2, BAR_Y);
            int r = (p >> 16) & 0xff, g = (p >> 8) & 0xff, b = p & 0xff;
            if (r + g + b >= 3 * 128) {
                code |= 1 << i;
            }
        }
        return code;
    }

    private static void assertSong(String name) throws IOException {
        MediaMetadataRetriever r = new MediaMetadataRetriever();
        r.setDataSource(path(name));
        assert "Kite Tone".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE))
                : name + ": title " + r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_TITLE);
        assert "Kite Test".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST))
                : name + ": artist " + r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ARTIST);
        assert "Made Up".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM))
                : name + ": album " + r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_ALBUM);
        String length = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
        assert length != null && Math.abs(Integer.parseInt(length) - 1000) < 100 : name + ": " + length;
        assert "yes".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_AUDIO))
                : name + ": no audio";
        assert r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO) == null
                : name + ": has video";
        byte[] cover = r.getEmbeddedPicture();
        assert cover != null && cover.length > 8 : name + ": no cover";
        assert (cover[0] & 0xff) == 0x89 && cover[1] == 'P' && cover[2] == 'N' && cover[3] == 'G'
                : name + ": cover is not a PNG";
        r.release();
    }

    public void testASongHasItsTitleArtistAndCover() throws IOException {
        assertSong("music.mp3");
        assertSong("music.flac");
        assertSong("music.m4a");
    }

    public void testAFilmHasItsSizeAndLength() throws IOException {
        MediaMetadataRetriever r = new MediaMetadataRetriever();
        r.setDataSource(path("film.mp4"));
        assert "yes".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO)) : "no video";
        assert "yes".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_HAS_AUDIO)) : "no audio";
        assert Integer.toString(W).equals(
                r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH)) : "width";
        assert Integer.toString(H).equals(
                r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)) : "height";
        assert "0".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION))
                : "rotation";
        assert "video/mp4".equals(r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_MIMETYPE))
                : r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_MIMETYPE);
        String length = r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
        assert length != null && Math.abs(Integer.parseInt(length) - 1200) < 100 : length;
        assert r.getEmbeddedPicture() == null : "a film has no cover";
        r.release();
    }

    public void testAPictureAtATimeHasTheRightNumber() throws IOException {
        MediaMetadataRetriever r = new MediaMetadataRetriever();
        r.setDataSource(path("film.mp4"));
        Bitmap first = r.getFrameAtTime(0);
        assert first != null && first.getWidth() == W && first.getHeight() == H
                : first == null ? "no picture" : first.getWidth() + "x" + first.getHeight();
        assert codeOf(first) == 0 : "picture at 0 has number " + codeOf(first);
        Bitmap key = r.getFrameAtTime(500000, MediaMetadataRetriever.OPTION_CLOSEST_SYNC);
        assert key != null && codeOf(key) == 4
                : "key picture at 0.5 s is " + (key == null ? -1 : codeOf(key));
        Bitmap near = r.getFrameAtTime(500000, MediaMetadataRetriever.OPTION_CLOSEST);
        assert near != null && codeOf(near) == 5 : "nearest picture to 0.5 s is "
                + (near == null ? -1 : codeOf(near));
        Bitmap at = r.getFrameAtIndex(2);
        assert at != null && codeOf(at) == 2 : "picture 2 is " + (at == null ? -1 : codeOf(at));
        List<Bitmap> some = r.getFramesAtIndex(1, 3);
        assert some.size() == 3 : some.size();
        for (int i = 0; i < 3; i++) {
            assert codeOf(some.get(i)) == 1 + i : "picture " + (1 + i) + " is " + codeOf(some.get(i));
        }
        Bitmap small = r.getScaledFrameAtTime(0, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 80, 60);
        assert small != null && small.getWidth() == 80 && small.getHeight() == 60
                : small == null ? "no small picture" : small.getWidth() + "x" + small.getHeight();
        Bitmap thumb = r.getThumbnailImageAtIndex(0, null, 80, 60);
        assert thumb != null && thumb.getWidth() == 80 && thumb.getHeight() == 60
                : thumb == null ? "no thumbnail" : thumb.getWidth() + "x" + thumb.getHeight();
        r.release();
    }

    public void testASongHasNoPicture() throws IOException {
        MediaMetadataRetriever r = new MediaMetadataRetriever();
        r.setDataSource(path("music.mp3"));
        assert r.getFrameAtTime(0) == null : "a song has a picture";
        r.release();
    }

    public void testWhatIsNotAFilmSaysWhy() throws IOException {
        File junk = File.createTempFile("kite-junk-", ".bin");
        junk.deleteOnExit();
        try (java.io.FileOutputStream w = new java.io.FileOutputStream(junk)) {
            w.write(new byte[4096]);
        }
        MediaMetadataRetriever r = new MediaMetadataRetriever();
        boolean threw = false;
        try {
            r.setDataSource(junk.getPath());
        } catch (IllegalArgumentException error) {
            threw = true;
        }
        assert threw : "junk was taken for a film";
        r.release();
    }
}
