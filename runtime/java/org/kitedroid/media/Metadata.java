package org.kitedroid.media;

import android.graphics.Bitmap;
import android.graphics.Matrix;
import android.media.MediaDataSource;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.media.MediaMetadataRetriever;
import android.os.IBinder;
import java.io.FileDescriptor;
import java.io.IOException;
import java.lang.ref.WeakReference;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;

/**
 * MediaMetadataRetriever's native methods (docs/media.md): titles, artist, cover, length and rotation come
 * from the reader (MediaExtractor's own); a picture at a time is decoded with MediaCodec's decoder and
 * turned into a Bitmap.
 */
public final class Metadata {
    private static final int OPTION_PREVIOUS_SYNC = 0;
    private static final int OPTION_NEXT_SYNC = 1;
    private static final int OPTION_CLOSEST_SYNC = 2;
    private static final int OPTION_CLOSEST = 3;
    private static final int MOST_FRAMES = 400;
    private static final Map<Object, Metadata> FACTS = Collections.synchronizedMap(new IdentityHashMap<>());

    private final WeakReference<Object> self;
    private MediaExtractor extractor;
    private int videoTrack = -1;
    private MediaFormat videoFormat;
    private int width;
    private int height;
    private int rotation;
    private int audioTrack = -1;
    private MediaFormat audioFormat;
    private long duration;
    private Map<String, Object> fileFormat;

    private Metadata(Object owner) {
        self = new WeakReference<>(owner);
    }

    private static Metadata of(Object s) {
        Metadata m = FACTS.get(s);
        if (m == null) {
            m = new Metadata(s);
            FACTS.put(s, m);
        }
        return m;
    }

    private static void native_finalize(Object s) {
        release(s);
    }

    private static void release(Object s) {
        Metadata m = FACTS.remove(s);
        if (m == null) return;
        if (m.extractor != null) {
            m.extractor.release();
            m.extractor = null;
        }
    }

    private void open(MediaExtractor x) {
        if (extractor != null) extractor.release();
        extractor = x;
        videoTrack = -1;
        audioTrack = -1;
        videoFormat = null;
        audioFormat = null;
        width = 0;
        height = 0;
        rotation = 0;
        duration = 0;
        fileFormat = null;
        for (int i = 0; i < x.getTrackCount(); i++) {
            MediaFormat f = x.getTrackFormat(i);
            String mime = f.getString(MediaFormat.KEY_MIME);
            if (mime == null) continue;
            if (mime.startsWith("video/") && videoTrack < 0) {
                videoTrack = i;
                videoFormat = f;
                width = f.getInteger(MediaFormat.KEY_WIDTH);
                height = f.getInteger(MediaFormat.KEY_HEIGHT);
                if (f.containsKey("rotation-degrees")) rotation = f.getInteger("rotation-degrees");
            } else if (mime.startsWith("audio/") && audioTrack < 0) {
                audioTrack = i;
                audioFormat = f;
            }
            if (f.containsKey(MediaFormat.KEY_DURATION)) {
                duration = Math.max(duration, f.getLong(MediaFormat.KEY_DURATION));
            }
        }
        if (duration == 0) {
            Object d = Extractor.fileFormat(x).get("durationUs");
            if (d instanceof Long) duration = (Long) d;
        }
    }

    private static void _setDataSource(Object s, FileDescriptor fd, long offset, long length) {
        Metadata m = of(s);
        MediaExtractor x = new MediaExtractor();
        try {
            x.setDataSource(fd, offset, length);
        } catch (IOException error) {
            x.release();
            throw new IllegalArgumentException("setDataSource failed: " + error.getMessage(), error);
        }
        m.open(x);
    }

    private static void _setDataSource(Object s, MediaDataSource source) {
        Metadata m = of(s);
        MediaExtractor x = new MediaExtractor();
        try {
            x.setDataSource(source);
        } catch (IOException error) {
            x.release();
            throw new IllegalArgumentException("setDataSource failed: " + error.getMessage(), error);
        }
        m.open(x);
    }

    private static void _setDataSource(Object s, IBinder http, String path, String[] keys, String[] values) {
        Metadata m = of(s);
        MediaExtractor x = new MediaExtractor();
        try {
            if (keys != null && values != null) {
                Map<String, String> headers = new HashMap<>();
                for (int i = 0; i < keys.length && i < values.length; i++) headers.put(keys[i], values[i]);
                x.setDataSource(path, headers);
            } else {
                x.setDataSource(path);
            }
        } catch (IOException error) {
            x.release();
            throw new IllegalArgumentException("setDataSource failed: " + error.getMessage(), error);
        }
        m.open(x);
    }

    private static String tag(Metadata m, String name) {
        if (m.extractor == null) return null;
        return Extractor.tag(m.extractor, name);
    }

    private static String nativeExtractMetadata(Object s, int key) {
        Metadata m = of(s);
        if (m.extractor == null) throw new IllegalStateException("no source");
        switch (key) {
            case MediaMetadataRetriever.METADATA_KEY_CD_TRACK_NUMBER:
                return tag(m, "track");
            case MediaMetadataRetriever.METADATA_KEY_ALBUM:
                return tag(m, "album");
            case MediaMetadataRetriever.METADATA_KEY_ARTIST:
                return tag(m, "artist");
            case MediaMetadataRetriever.METADATA_KEY_COMPOSER:
                return tag(m, "composer");
            case MediaMetadataRetriever.METADATA_KEY_DATE:
            case MediaMetadataRetriever.METADATA_KEY_YEAR:
                return tag(m, "date");
            case MediaMetadataRetriever.METADATA_KEY_GENRE:
                return tag(m, "genre");
            case MediaMetadataRetriever.METADATA_KEY_TITLE:
                return tag(m, "title");
            case MediaMetadataRetriever.METADATA_KEY_WRITER:
                return tag(m, "writer");
            case MediaMetadataRetriever.METADATA_KEY_ALBUMARTIST:
                return tag(m, "album_artist");
            case MediaMetadataRetriever.METADATA_KEY_DISC_NUMBER:
                return tag(m, "disc");
            case MediaMetadataRetriever.METADATA_KEY_DURATION:
                return m.duration > 0 ? Long.toString(m.duration / 1000) : null;
            case MediaMetadataRetriever.METADATA_KEY_NUM_TRACKS:
                return Integer.toString(m.extractor.getTrackCount());
            case MediaMetadataRetriever.METADATA_KEY_MIMETYPE:
                return mime(m);
            case MediaMetadataRetriever.METADATA_KEY_HAS_AUDIO:
                return m.audioTrack >= 0 ? "yes" : null;
            case MediaMetadataRetriever.METADATA_KEY_HAS_VIDEO:
                return m.videoTrack >= 0 ? "yes" : null;
            case MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH:
                return m.videoTrack >= 0 ? Integer.toString(m.width) : null;
            case MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT:
                return m.videoTrack >= 0 ? Integer.toString(m.height) : null;
            case MediaMetadataRetriever.METADATA_KEY_VIDEO_ROTATION:
                return m.videoTrack >= 0 ? Integer.toString(m.rotation) : null;
            case MediaMetadataRetriever.METADATA_KEY_BITRATE:
                if (m.videoFormat != null && m.videoFormat.containsKey(MediaFormat.KEY_BIT_RATE)) {
                    return Integer.toString(m.videoFormat.getInteger(MediaFormat.KEY_BIT_RATE));
                }
                if (m.audioFormat != null && m.audioFormat.containsKey(MediaFormat.KEY_BIT_RATE)) {
                    return Integer.toString(m.audioFormat.getInteger(MediaFormat.KEY_BIT_RATE));
                }
                return null;
            case MediaMetadataRetriever.METADATA_KEY_CAPTURE_FRAMERATE:
                if (m.videoFormat != null && m.videoFormat.containsKey(MediaFormat.KEY_FRAME_RATE)) {
                    return Integer.toString(m.videoFormat.getInteger(MediaFormat.KEY_FRAME_RATE));
                }
                return null;
            case MediaMetadataRetriever.METADATA_KEY_VIDEO_FRAME_COUNT:
                if (m.videoFormat != null && m.videoFormat.containsKey(MediaFormat.KEY_FRAME_RATE)
                        && m.duration > 0) {
                    long fps = m.videoFormat.getInteger(MediaFormat.KEY_FRAME_RATE);
                    return Long.toString(m.duration * fps / 1000000);
                }
                return null;
            case MediaMetadataRetriever.METADATA_KEY_SAMPLERATE:
                if (m.audioFormat != null && m.audioFormat.containsKey(MediaFormat.KEY_SAMPLE_RATE)) {
                    return Integer.toString(m.audioFormat.getInteger(MediaFormat.KEY_SAMPLE_RATE));
                }
                return null;
            case MediaMetadataRetriever.METADATA_KEY_VIDEO_CODEC_MIME_TYPE:
                return m.videoFormat != null ? m.videoFormat.getString(MediaFormat.KEY_MIME) : null;
            case MediaMetadataRetriever.METADATA_KEY_IS_DRM:
                return "0";
            default:
                return null;
        }
    }

    private static String mime(Metadata m) {
        if (m.fileFormat == null) m.fileFormat = Extractor.fileFormat(m.extractor);
        Object mime = m.fileFormat.get("mime");
        return mime instanceof String ? (String) mime : null;
    }

    private static byte[] getEmbeddedPicture(Object s, int kind) {
        Metadata m = of(s);
        if (m.extractor == null) return null;
        return Extractor.cover(m.extractor);
    }

    private static Bitmap _getFrameAtTime(Object s, long us, int option, int maxW, int maxH,
            MediaMetadataRetriever.BitmapParams params) {
        Metadata m = of(s);
        if (m.extractor == null) throw new IllegalStateException("no source");
        if (m.videoTrack < 0) return null;
        if (option < OPTION_PREVIOUS_SYNC || option > OPTION_CLOSEST) {
            throw new IllegalArgumentException("Unsupported option: " + option);
        }
        int mode = option == OPTION_NEXT_SYNC ? 1 : option == OPTION_PREVIOUS_SYNC ? 0 : 2;
        return frame(m, us, mode, option == OPTION_CLOSEST, maxW, maxH);
    }

    private static Bitmap frame(Metadata m, long us, int mode, boolean closest, int maxW, int maxH) {
        MediaFormat f = m.videoFormat;
        String mime = f.getString(MediaFormat.KEY_MIME);
        byte[] extra = new byte[0];
        if (f.containsKey("csd-0")) {
            ByteBuffer csd = f.getByteBuffer("csd-0");
            extra = new byte[csd.remaining()];
            csd.duplicate().get(extra);
        }
        int w = m.width;
        int h = m.height;
        ByteBuffer x = ByteBuffer.allocateDirect(Math.max(1, extra.length)).order(ByteOrder.nativeOrder());
        x.put(extra);
        x.position(0);
        long dec = Codec.nativeOpen(mime, x, extra.length, w, h, 0, 0);
        if (dec == 0) return null;
        ByteBuffer info = ByteBuffer.allocateDirect(10 * 8).order(ByteOrder.nativeOrder());
        try {
            m.extractor.selectTrack(m.videoTrack);
            m.extractor.seekTo(us, mode);
            long got = 0;
            long best = 0;
            long bestPts = Long.MIN_VALUE;
            for (int n = 0; n < MOST_FRAMES && got == 0; n++) {
                int size = m.extractor.readSampleData(ByteBuffer.allocateDirect(1 << 20), 0);
                boolean end = size < 0;
                if (!end) {
                    ByteBuffer data = ByteBuffer.allocateDirect(size);
                    m.extractor.readSampleData(data, 0);
                    Codec.nativeSend(dec, data, size, m.extractor.getSampleTime(), 0);
                    m.extractor.advance();
                } else {
                    Codec.nativeSend(dec, null, 0, 0, 1);
                }
                while (true) {
                    long frame = Codec.nativeGet(dec, info);
                    long kind = info.getLong(0);
                    if (kind == 1) break;
                    if (kind != 0) break;
                    long pts = info.getLong(8);
                    if (closest) {
                        if (Math.abs(pts - us) < Math.abs(bestPts - us) || best == 0) {
                            if (best != 0) Codec.nativeFree(dec, best);
                            best = frame;
                            bestPts = pts;
                        } else {
                            Codec.nativeFree(dec, frame);
                        }
                        if (pts >= us) break;
                    } else {
                        got = frame;
                        break;
                    }
                }
                if (end) break;
            }
            if (got == 0) got = best;
            else if (best != 0) Codec.nativeFree(dec, best);
            if (got == 0) return null;
            int fw = (int) info.getLong(16);
            int fh = (int) info.getLong(24);
            if (fw <= 0) {
                fw = w;
                fh = h;
            }
            int slot = 0;
            Codec.nativeCopy(dec, got, slot, fw, fh, 1);
            Codec.nativeFree(dec, got);
            ByteBuffer rgba = Codec.nativeOutput(dec, slot, fw * fh * 4);
            Bitmap picture = Bitmap.createBitmap(fw, fh, Bitmap.Config.ARGB_8888);
            picture.copyPixelsFromBuffer(rgba);
            if (m.rotation != 0) {
                Matrix turn = new Matrix();
                turn.postRotate(m.rotation);
                picture = Bitmap.createBitmap(picture, 0, 0, fw, fh, turn, true);
            }
            if (maxW > 0 && maxH > 0) {
                double k = Math.min(1.0, Math.min((double) maxW / picture.getWidth(),
                        (double) maxH / picture.getHeight()));
                if (k < 1.0) {
                    int sw = Math.max(1, (int) Math.round(picture.getWidth() * k));
                    int sh = Math.max(1, (int) Math.round(picture.getHeight() * k));
                    picture = Bitmap.createScaledBitmap(picture, sw, sh, true);
                }
            }
            return picture;
        } finally {
            m.extractor.unselectTrack(m.videoTrack);
            Codec.nativeClose(dec);
        }
    }

    private static List<Bitmap> _getFrameAtIndex(Object s, int index, int count,
            MediaMetadataRetriever.BitmapParams params) {
        return frames(of(s), index, count, 0, 0);
    }

    private static Bitmap _getImageAtIndex(Object s, int index, MediaMetadataRetriever.BitmapParams params) {
        List<Bitmap> got = frames(of(s), index, 1, 0, 0);
        return got.isEmpty() ? null : got.get(0);
    }

    private static Bitmap getThumbnailImageAtIndex(Object s, int index,
            MediaMetadataRetriever.BitmapParams params, int maxW, int maxH) {
        List<Bitmap> got = frames(of(s), index, 1, maxW, maxH);
        return got.isEmpty() ? null : got.get(0);
    }

    private static List<Bitmap> frames(Metadata m, int index, int count, int maxW, int maxH) {
        List<Bitmap> got = new ArrayList<>();
        if (m.extractor == null) throw new IllegalStateException("no source");
        if (m.videoTrack < 0 || count <= 0 || index < 0) return got;
        MediaFormat f = m.videoFormat;
        String mime = f.getString(MediaFormat.KEY_MIME);
        byte[] extra = new byte[0];
        if (f.containsKey("csd-0")) {
            ByteBuffer csd = f.getByteBuffer("csd-0");
            extra = new byte[csd.remaining()];
            csd.duplicate().get(extra);
        }
        ByteBuffer x = ByteBuffer.allocateDirect(Math.max(1, extra.length)).order(ByteOrder.nativeOrder());
        x.put(extra);
        x.position(0);
        long dec = Codec.nativeOpen(mime, x, extra.length, m.width, m.height, 0, 0);
        if (dec == 0) return got;
        ByteBuffer info = ByteBuffer.allocateDirect(10 * 8).order(ByteOrder.nativeOrder());
        try {
            m.extractor.selectTrack(m.videoTrack);
            m.extractor.seekTo(0, OPTION_PREVIOUS_SYNC);
            int seen = 0;
            boolean end = false;
            while (!end && seen < index + count) {
                int size = m.extractor.readSampleData(ByteBuffer.allocateDirect(1 << 20), 0);
                end = size < 0;
                if (!end) {
                    ByteBuffer data = ByteBuffer.allocateDirect(size);
                    m.extractor.readSampleData(data, 0);
                    Codec.nativeSend(dec, data, size, m.extractor.getSampleTime(), 0);
                    m.extractor.advance();
                } else {
                    Codec.nativeSend(dec, null, 0, 0, 1);
                }
                while (true) {
                    long frame = Codec.nativeGet(dec, info);
                    long kind = info.getLong(0);
                    if (kind != 0) break;
                    if (seen >= index) {
                        int fw = (int) info.getLong(16);
                        int fh = (int) info.getLong(24);
                        if (fw <= 0) {
                            fw = m.width;
                            fh = m.height;
                        }
                        Codec.nativeCopy(dec, frame, 0, fw, fh, 1);
                        ByteBuffer rgba = Codec.nativeOutput(dec, 0, fw * fh * 4);
                        Bitmap picture = Bitmap.createBitmap(fw, fh, Bitmap.Config.ARGB_8888);
                        picture.copyPixelsFromBuffer(rgba);
                        got.add(turn(picture, m.rotation, maxW, maxH));
                    }
                    Codec.nativeFree(dec, frame);
                    seen++;
                }
            }
            return got;
        } finally {
            m.extractor.unselectTrack(m.videoTrack);
            Codec.nativeClose(dec);
        }
    }

    private static Bitmap turn(Bitmap picture, int rotation, int maxW, int maxH) {
        if (rotation != 0) {
            Matrix turn = new Matrix();
            turn.postRotate(rotation);
            picture = Bitmap.createBitmap(picture, 0, 0, picture.getWidth(), picture.getHeight(), turn, true);
        }
        if (maxW > 0 && maxH > 0) {
            double k = Math.min(1.0, Math.min((double) maxW / picture.getWidth(),
                    (double) maxH / picture.getHeight()));
            if (k < 1.0) {
                int sw = Math.max(1, (int) Math.round(picture.getWidth() * k));
                int sh = Math.max(1, (int) Math.round(picture.getHeight() * k));
                picture = Bitmap.createScaledBitmap(picture, sw, sh, true);
            }
        }
        return picture;
    }
}
