package org.kitedroid.camera;

import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import android.util.Log;
import android.util.Size;
import android.view.Surface;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.LongBuffer;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Consumer;
import org.json.JSONObject;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/**
 * One share of the screen (docs/screen.md): pictures of what the person picked, over a socket to the
 * desktop's side, drawn into one surface of the app's. It speaks as a camera does (view_shared.h), and its
 * end of the socket shuts when the share is over, whoever ended it.
 */
public final class Share {
    private static final String TAG = "kite-droid";
    private static final int PATIENCE_SECONDS = 10;
    private static final int POLL_ERROR = OsConstants.POLLHUP | OsConstants.POLLERR;

    private static Link link;

    private final FileDescriptor socket;
    private final long connection;
    private final Consumer<Share> over;
    /** The stream that is open, or 0. */
    private int stream;
    private int lastStream;
    private Surface surface;
    private Size size;
    private Target target;
    private boolean closed;

    private Share(FileDescriptor socket, Consumer<Share> over) throws IOException {
        this.socket = socket;
        this.over = over;
        int own = ParcelFileDescriptor.dup(socket).detachFd();
        connection = Pictures.FOUND ? Pictures.nativeConnect(own) : 0;
        if (connection == 0) {
            throw new IOException("the screen's socket cannot be used");
        }
    }

    /** The desktop's side, for the connection. */
    public static void join(Link given) {
        link = given;
    }

    /**
     * Has the person asked, which may take as long as they like. {@code answered} gets the share, or null for
     * a no; {@code over} hears once when it ends, on a thread of its own.
     */
    public static void ask(Consumer<Share> answered, Consumer<Share> over) {
        Thread thread = new Thread(() -> {
            Share share = asked(over);
            answered.accept(share);
            if (share != null) {
                share.listen();
            }
        }, "screen");
        thread.setDaemon(true);
        thread.start();
    }

    private static Share asked(Consumer<Share> over) {
        if (link == null) {
            return null;
        }
        try {
            JSONObject answer = link.request(Message.request("screen").with("what", "start")).get();
            if (answer.optBoolean("ok") && answer.opt("file") instanceof FileDescriptor file) {
                return new Share(file, over);
            }
            Log.i(TAG, "the screen is not shared: " + answer.optString("why"));
        } catch (InterruptedException | ExecutionException | IOException error) {
            Log.w(TAG, "the screen cannot be shared", error);
        }
        return null;
    }

    /**
     * Says that pictures are to come, which the desktop's side allows only while a foreground service for it
     * runs. False where it does not.
     */
    public boolean start() {
        try {
            JSONObject answer = link.request(Message.request("screen").with("what", "show"))
                    .get(PATIENCE_SECONDS, TimeUnit.SECONDS);
            return answer.optBoolean("ok");
        } catch (InterruptedException | ExecutionException | TimeoutException error) {
            Log.w(TAG, "the desktop's side did not answer", error);
            return false;
        }
    }

    /**
     * Where the pictures go from now on, at this size; a null surface for nowhere. Each time the stream is
     * opened anew, so that a screen on which nothing moves is shown at once.
     */
    public synchronized void into(Surface wanted, int width, int height) {
        stop();
        surface = wanted;
        size = new Size(width, height);
        if (closed || surface == null || !surface.isValid() || width < 16 || height < 16) {
            return;
        }
        target = Target.open(surface, size);
        if (target == null) {
            Log.w(TAG, "the screen cannot be drawn into this surface");
            return;
        }
        stream = ++lastStream;
        int error = Pictures.nativeAsk(connection, Pictures.OPEN, stream, 0, width, height, 30);
        if (error != 0) {
            Log.w(TAG, "the screen cannot be asked for: " + Os.strerror(error));
        }
    }

    public synchronized void resize(int width, int height) {
        into(surface, width, height);
    }

    public synchronized void to(Surface wanted) {
        if (size != null) {
            into(wanted, size.getWidth(), size.getHeight());
        } else {
            surface = wanted;
        }
    }

    private synchronized void stop() {
        if (stream != 0) {
            Pictures.nativeAsk(connection, Pictures.CLOSE, stream, 0, 0, 0, 0);
            stream = 0;
        }
        if (target != null) {
            target.leave();
            target = null;
        }
    }

    /** Ends it for good. The desktop's side hears the socket shut. */
    public synchronized void close() {
        if (closed) {
            return;
        }
        stop();
        closed = true;
        try {
            Os.shutdown(socket, OsConstants.SHUT_RDWR);
        } catch (ErrnoException error) {
            Log.w(TAG, "the screen's socket cannot be shut", error);
        }
    }

    private synchronized void show(Picture picture) {
        if (target != null) {
            target.showWhole(picture);
        }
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
                    Log.w(TAG, "the screen's socket cannot be waited for", error);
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
        close();
        over.accept(this);
    }

    private void hear(LongBuffer words) {
        int what = (int) words.get(0);
        if (what == Pictures.TOLD_PICTURE) {
            long picture = words.get(9);
            if (picture != 0) {
                try {
                    show(new Picture(picture, (int) words.get(5), (int) words.get(6), words.get(8)));
                } finally {
                    Pictures.nativeFree(picture);
                }
            }
        } else if (what == Pictures.TOLD_OPEN && words.get(2) != 0) {
            Log.w(TAG, "no pictures of the screen: " + Os.strerror((int) words.get(2)));
        }
    }
}
