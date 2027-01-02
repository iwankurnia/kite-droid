package org.kitedroid.camera;

import android.os.ParcelFileDescriptor;
import android.os.ServiceSpecificException;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import android.util.Log;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.LongBuffer;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.json.JSONObject;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;
import org.kitedroid.nativecalls.Replace;

/**
 * The computer's cameras, through the desktop's side (docs/camera.md). It is asked at the app's first call,
 * and then one thread waits for what it says. That thread draws the pictures too.
 */
public final class Cameras {
    private static final String TAG = "kite-droid";
    private static final int PATIENCE_SECONDS = 10;
    /** ICameraService.ERROR_DISCONNECTED */
    private static final int NO_CAMERA = 4;
    private static final int POLL_ERROR = OsConstants.POLLHUP | OsConstants.POLLERR;

    private static Link link;
    private static Cameras joined;
    private static final List<Runnable> LISTENERS = new CopyOnWriteArrayList<>();

    /** What happens to one stream of pictures. All on the cameras' thread. */
    interface Receiver {
        /** The picture is there until this returns. */
        void picture(Picture picture);

        /** No more come. {@code error} is an errno, never 0: whoever closes a stream hears nothing. */
        void closed(int error);
    }

    private final long connection;
    private final FileDescriptor socket;
    private final Map<Integer, Receiver> streams = new HashMap<>();
    private final Map<Integer, Eye> eyes = new HashMap<>();
    private final Map<Integer, Eye> heard = new HashMap<>();
    private List<Eye> present;
    private int lastStream;
    private boolean gone;

    private Cameras(FileDescriptor socket) throws IOException {
        this.socket = socket;
        try {
            // The desktop's library closes its own copy.
            int own = ParcelFileDescriptor.dup(socket).detachFd();
            connection = Pictures.FOUND ? Pictures.nativeConnect(own) : 0;
        } catch (IOException error) {
            throw new IOException("the cameras' socket cannot be used: " + error, error);
        }
        if (connection == 0) {
            throw new IOException("the cameras' socket cannot be used");
        }
        Thread thread = new Thread(this::listen, "cameras");
        thread.setDaemon(true);
        thread.start();
    }

    /** Puts ours in place, before the app's own code runs. */
    @SuppressWarnings("deprecation")
    public static void install() {
        Replace.install(android.hardware.Camera.class);
        Replace.install(android.hardware.camera2.impl.CameraDeviceImpl.class);
        Replace.install(android.media.CamcorderProfile.class);
        Replace.cameraService();
    }

    /** The desktop's side, for the connection. */
    public static void join(Link given) {
        link = given;
    }

    /** Called when a camera comes or goes, on the cameras' thread. */
    public static void whenChanged(Runnable listener) {
        LISTENERS.add(listener);
    }

    private static synchronized Cameras joined() throws IOException {
        if (joined != null && !joined.isGone()) {
            return joined;
        }
        if (link == null) {
            throw new IOException("no desktop");
        }
        try {
            JSONObject answer =
                    link.request(Message.request("camera")).get(PATIENCE_SECONDS, TimeUnit.SECONDS);
            if (!answer.optBoolean("ok") || !(answer.opt("file") instanceof FileDescriptor file)) {
                throw new IOException(answer.optString("why", "no cameras came"));
            }
            joined = new Cameras(file);
            return joined;
        } catch (InterruptedException | ExecutionException | TimeoutException error) {
            throw new IOException("the desktop's side did not answer: " + error, error);
        }
    }

    /** The cameras there are, in the order of their ids. */
    static List<Eye> all() {
        try {
            return joined().present();
        } catch (IOException error) {
            Log.w(TAG, "no cameras: " + error.getMessage());
            return List.of();
        }
    }

    public static List<String> ids() {
        return all().stream().map(Eye::id).toList();
    }

    /** Throws where it has just been taken away. */
    static Eye called(String id) {
        return all().stream().filter(eye -> eye.id().equals(id)).findFirst()
                .orElseThrow(() -> new ServiceSpecificException(NO_CAMERA, "there is no camera " + id));
    }

    /** A stream of pictures. {@link Receiver#closed} says so if none come. */
    static Stream open(Eye eye, Eye.Mode mode, int rate, Receiver receiver) throws IOException {
        Cameras cameras = joined();
        int number;
        synchronized (cameras) {
            number = ++cameras.lastStream;
            cameras.streams.put(number, receiver);
        }
        int error = Pictures.nativeAsk(cameras.connection, Pictures.OPEN, number, eye.number(),
                mode.width(), mode.height(), Math.min(rate, mode.rate()));
        if (error != 0) {
            cameras.forget(number);
            throw new IOException("the camera cannot be asked for: " + Os.strerror(error));
        }
        return cameras.new Stream(number);
    }

    /** For tests: how many pictures the chip drew, and how many the processor. */
    public static long drawn(boolean chip) {
        try {
            return Pictures.nativeDrawn(joined().connection, chip ? 1 : 0);
        } catch (IOException error) {
            return 0;
        }
    }

    final class Stream {
        private final int number;

        private Stream(int number) {
            this.number = number;
        }

        /**
         * The camera's light goes out. The receiver hears nothing from now on, but a call may be under way.
         */
        void close() {
            if (forget(number) != null) {
                Pictures.nativeAsk(connection, Pictures.CLOSE, number, 0, 0, 0, 0);
            }
        }
    }

    private synchronized boolean isGone() {
        return gone;
    }

    private synchronized Receiver forget(int number) {
        return streams.remove(number);
    }

    private synchronized Receiver receiver(int number) {
        return streams.get(number);
    }

    private synchronized List<Eye> present() throws IOException {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(PATIENCE_SECONDS);
        try {
            while (present == null && !gone) {
                long left = TimeUnit.NANOSECONDS.toMillis(until - System.nanoTime());
                if (left <= 0) {
                    throw new IOException("the desktop's side does not say which cameras there are");
                }
                wait(left);
            }
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            throw new IOException("interrupted", error);
        }
        return present == null ? List.of() : present;
    }

    private void listen() {
        StructPollfd wait = new StructPollfd();
        wait.fd = socket;
        wait.events = (short) OsConstants.POLLIN;
        LongBuffer words = Pictures.words();
        int got = 0;
        while (got >= 0) {
            try {
                Os.poll(new StructPollfd[] {wait}, -1);
            } catch (ErrnoException error) {
                if (error.errno != OsConstants.EINTR) {
                    Log.w(TAG, "the cameras' socket cannot be waited for", error);
                    break;
                }
            }
            while ((got = Pictures.nativeNext(connection, words)) > 0) {
                hear(words);
            }
            if (got == 0 && (wait.revents & POLL_ERROR) != 0) {
                break;
            }
        }
        end();
    }

    private void end() {
        Log.i(TAG, "the cameras' connection has ended");
        List<Receiver> left;
        synchronized (this) {
            gone = true;
            present = List.of();
            left = List.copyOf(streams.values());
            streams.clear();
            notifyAll();
        }
        left.forEach(receiver -> receiver.closed(OsConstants.EPIPE));
        // The native side is kept: another thread may be asking something of it. It is a socket that is shut.
        LISTENERS.forEach(Runnable::run);
    }

    private void hear(LongBuffer words) {
        int stream = (int) words.get(1);
        int error = (int) words.get(2);
        switch ((int) words.get(0)) {
            case Pictures.TOLD_CAMERA -> hearOfCamera(words);
            case Pictures.TOLD_LIST -> {
                synchronized (this) {
                    eyes.clear();
                    eyes.putAll(heard);
                    heard.clear();
                    present = eyes.values().stream()
                            .sorted((one, other) -> Integer.compare(slot(one), slot(other))).toList();
                    notifyAll();
                }
                LISTENERS.forEach(Runnable::run);
            }
            case Pictures.TOLD_PICTURE -> {
                long picture = words.get(9);
                Receiver receiver = receiver(stream);
                try {
                    if (receiver != null && picture != 0) {
                        receiver.picture(new Picture(
                                picture, (int) words.get(5), (int) words.get(6), words.get(8)));
                    }
                } finally {
                    if (picture != 0) {
                        Pictures.nativeFree(picture);
                    }
                }
            }
            case Pictures.TOLD_OPEN, Pictures.TOLD_CLOSED -> {
                boolean over = (int) words.get(0) == Pictures.TOLD_CLOSED || error != 0;
                Receiver receiver = over ? forget(stream) : null;
                if (receiver != null) {
                    receiver.closed(error == 0 ? OsConstants.EIO : error);
                }
            }
            default -> Log.w(TAG, "the cameras say something unknown: " + words.get(0));
        }
    }

    private static int slot(Eye eye) {
        return Integer.parseInt(eye.id());
    }

    private synchronized void hearOfCamera(LongBuffer words) {
        int number = (int) words.get(3);
        List<Eye.Mode> modes = new ArrayList<>();
        int count = Math.min((int) words.get(7), (Pictures.WORDS - Pictures.FIRST_MODE) / 3);
        for (int i = 0; i < count; i++) {
            int at = Pictures.FIRST_MODE + 3 * i;
            modes.add(new Eye.Mode((int) words.get(at), (int) words.get(at + 1), (int) words.get(at + 2)));
        }
        if (modes.isEmpty()) {
            return;
        }
        heard.put(number, new Eye(idFor(number), number, (int) words.get(4), modes));
    }

    /** The one it has, or the lowest that no camera has. */
    private String idFor(int number) {
        Eye known = eyes.get(number);
        if (known != null) {
            return known.id();
        }
        for (int slot = 0; ; slot++) {
            String id = Integer.toString(slot);
            if (eyes.values().stream().noneMatch(eye -> eye.id().equals(id))
                    && heard.values().stream().noneMatch(eye -> eye.id().equals(id))) {
                return id;
            }
        }
    }
}
