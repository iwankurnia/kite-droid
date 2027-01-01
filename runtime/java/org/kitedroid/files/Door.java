package org.kitedroid.files;

import android.os.Handler;
import android.os.Looper;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Log;
import java.io.FileDescriptor;
import java.io.FileNotFoundException;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.function.Consumer;
import org.json.JSONObject;
import org.kitedroid.link.Link;
import org.kitedroid.link.Message;

/** The file requests of docs/PROTOCOL.md, as the app's side asks them. No path of the person's comes here. */
final class Door {
    private static final String TAG = "kite-droid";
    /** A disk can hang; on a phone a provider that hangs ends the app, and here the call fails. */
    private static final long PATIENCE_SECONDS = 30;
    private static final String GONE = "the desktop's side does not answer";

    private volatile Link link;

    void join(Link joined) {
        link = joined;
    }

    boolean joined() {
        return link != null;
    }

    /** The answer, if the desktop's side did what was asked. */
    JSONObject tell(Message message) throws FileNotFoundException {
        JSONObject answer = waitFor(connected().request(message));
        if (!answer.optBoolean("ok")) {
            throw new FileNotFoundException(answer.optString("why", "refused"));
        }
        return answer;
    }

    /** One open file, which is the caller's to close. */
    FileDescriptor file(Message message) throws FileNotFoundException {
        CompletableFuture<FileDescriptor> coming = connected().requestFile(message);
        try {
            return waitFor(coming);
        } catch (FileNotFoundException error) {
            // One that comes after all is nobody's.
            coming.thenAccept(Door::close);
            throw error;
        }
    }

    /**
     * A question the person may take long over; `answered` runs later on the main thread, with null for no
     * answer. Never on the link's reader, which could then not read the answer to a further question.
     */
    void ask(Message message, Consumer<JSONObject> answered) {
        Handler main = new Handler(Looper.getMainLooper());
        Link joined = link;
        if (joined == null) {
            main.post(() -> answered.accept(null));
            return;
        }
        joined.request(message).whenComplete((answer, error) -> main.post(() -> answered.accept(answer)));
    }

    private Link connected() throws FileNotFoundException {
        Link joined = link;
        if (joined == null) {
            throw new FileNotFoundException(GONE);
        }
        return joined;
    }

    private static <T> T waitFor(CompletableFuture<T> coming) throws FileNotFoundException {
        try {
            return coming.get(PATIENCE_SECONDS, TimeUnit.SECONDS);
        } catch (ExecutionException error) {
            Throwable cause = error.getCause();
            throw new FileNotFoundException(cause == null ? GONE : cause.getMessage());
        } catch (TimeoutException error) {
            throw new FileNotFoundException(GONE);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            throw new FileNotFoundException("interrupted");
        }
    }

    private static void close(FileDescriptor file) {
        try {
            Os.close(file);
        } catch (ErrnoException error) {
            Log.w(TAG, "a late file would not close", error);
        }
    }
}
