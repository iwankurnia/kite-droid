package org.kitedroid.media;

import android.media.AudioTrack;
import android.media.AudioRecord;
import android.media.SoundPool;
import android.media.audiofx.AudioEffect;
import java.io.FileDescriptor;
import java.io.IOException;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.json.JSONObject;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;
import org.kitedroid.nativecalls.Replace;

/**
 * Sound: Android's audio classes play through the desktop's PipeWire (docs/sound.md). The native side is
 * runtime/native/sound.c; the door gives the app its connection (PROTOCOL.md, `sound`).
 */
public final class Media {
    private static final int PATIENCE_SECONDS = 10;
    private static Link link;
    private static int connection = -1;
    private static String name = "app";
    private static String icon = "application-x-executable";

    private Media() {}

    /** Puts ours in place, before the app's own code runs. */
    public static void install() {
        Replace.install(AudioTrack.class);
        // These two load a library of their own as they are first used, which would put Android's methods
        // back over ours: made ready first (T192).
        Replace.install(ready(SoundPool.class));
        Replace.install(AudioRecord.class);
        Replace.install(ready(AudioEffect.class));
        Replace.install(android.media.AudioSystem.class);
        Replace.install(android.media.MediaCodec.class);
        Replace.install(android.media.MediaCodecList.class);
        Replace.install(android.media.MediaExtractor.class);
        Replace.install(android.media.MediaPlayer.class);
        Replace.install(android.media.MediaMetadataRetriever.class);
        Replace.install(android.media.MediaMuxer.class);
        Replace.install(android.media.MediaRecorder.class);
        Replace.install(android.media.ImageReader.class);
        Replace.install(Hidden.type("android.media.ImageReader$SurfaceImage").get());
    }

    /** Whether films can be recorded here: only the graphics chip encodes them. */
    public static boolean encodesFilms() {
        return CodecFacts.chipEncode().contains("video/avc");
    }

    private static Class<?> ready(Class<?> type) {
        try {
            return Class.forName(type.getName(), true, type.getClassLoader());
        } catch (ClassNotFoundException error) {
            throw new IllegalStateException("no " + type.getName(), error);
        }
    }

    /** The desktop's side, for the connection to play through. */
    public static void join(Link given) {
        link = given;
    }

    /** After hello: native code (AAudio, OpenSL ES) cannot ask the door, so ask now, in the background. */
    public static void ready() {
        Thread early = new Thread(() -> {
            try {
                connection();
            } catch (IOException error) {
                // No sound: the app plays nothing.
            }
        }, "sound connection");
        early.setDaemon(true);
        early.start();
    }

    /** The app's PipeWire connection, asked of the door once. */
    static synchronized int connection() throws IOException {
        if (connection >= 0) {
            return connection;
        }
        if (link == null) {
            throw new IOException("no desktop");
        }
        try {
            JSONObject answer =
                    link.request(Message.request("sound")).get(PATIENCE_SECONDS, TimeUnit.SECONDS);
            Object file = answer.opt("file");
            if (!answer.optBoolean("ok") || !(file instanceof FileDescriptor descriptor)) {
                throw new IOException(answer.optString("why", "no sound came"));
            }
            connection = (int) Hidden.method(FileDescriptor.class, "getInt$").call(descriptor);
            name = answer.optString("name", "app");
            icon = answer.optString("icon", icon);
            Track.rememberConnection(connection, name, icon);
            return connection;
        } catch (InterruptedException | ExecutionException | TimeoutException error) {
            throw new IOException("the desktop's side did not answer: " + error, error);
        }
    }

    /** The app's name, as the desktop's volume control shows it. */
    static String name() {
        return name;
    }

    /** The name of the app's icon in the desktop's theme, for the volume control. */
    static String icon() {
        return icon;
    }
}
