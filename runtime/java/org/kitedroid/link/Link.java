package org.kitedroid.link;

import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.os.Handler;
import android.os.Looper;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.function.Consumer;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * The connection to the desktop's side: requests whose answers come later, events both ways, files out.
 * One thread reads; events reach their listeners on the main thread.
 */
public final class Link {
    private final LocalSocket socket = new LocalSocket();
    // Asynchronous: a view root that waits for a frame holds every ordinary message back until it has come,
    // and the frame comes from here.
    private final Handler main = Handler.createAsync(Looper.getMainLooper());
    /** Guarded by itself. */
    private final Map<Long, CompletableFuture<JSONObject>> waiting = new HashMap<>();
    /** Main thread. */
    private final Map<String, Consumer<JSONObject>> listeners = new HashMap<>();
    private final Runnable lost;
    private long lastRequest;
    /** Guarded by {@code waiting}: the reader has stopped, so no answer can come. */
    private boolean ended;

    private Link(Runnable lost) {
        this.lost = lost;
    }

    /**
     * @param path of the socket the desktop's side listens on
     * @param lost run on the main thread when the desktop's side has gone
     */
    public static Link to(String path, Runnable lost) {
        Link link = new Link(lost);
        try {
            link.socket.connect(new LocalSocketAddress(path, LocalSocketAddress.Namespace.FILESYSTEM));
        } catch (IOException error) {
            throw new UncheckedIOException("cannot reach the desktop's side at " + path, error);
        }
        Thread reader = new Thread(link::read, "kite-droid link");
        reader.setDaemon(true);
        reader.start();
        return link;
    }

    /** Who hears the events of this kind. */
    public void on(String kind, Consumer<JSONObject> listener) {
        listeners.put(kind, listener);
    }

    public CompletableFuture<JSONObject> request(Message message) {
        CompletableFuture<JSONObject> answer = new CompletableFuture<>();
        long number;
        synchronized (waiting) {
            if (ended) {
                answer.completeExceptionally(gone());
                return answer;
            }
            number = ++lastRequest;
            waiting.put(number, answer);
        }
        send(message.with("id", number));
        return answer;
    }

    public synchronized void send(Message message) {
        byte[] line = (message.about() + "\n").getBytes(StandardCharsets.UTF_8);
        try {
            socket.setFileDescriptorsForSend(message.files().length == 0 ? null : message.files());
            socket.getOutputStream().write(line);
            socket.setFileDescriptorsForSend(null);
        } catch (IOException error) {
            // The reader sees the end too, and says so.
            android.util.Log.w("kite-droid", "cannot send to the desktop's side", error);
        }
    }

    private void read() {
        try (BufferedReader lines = new BufferedReader(
                new InputStreamReader(socket.getInputStream(), StandardCharsets.UTF_8))) {
            for (String line = lines.readLine(); line != null; line = lines.readLine()) {
                take(new JSONObject(line));
            }
        } catch (IOException | JSONException error) {
            android.util.Log.w("kite-droid", "the desktop's side is not understood", error);
        }
        end();
        main.post(lost);
    }

    private void end() {
        List<CompletableFuture<JSONObject>> unanswered;
        synchronized (waiting) {
            ended = true;
            unanswered = new ArrayList<>(waiting.values());
            waiting.clear();
        }
        unanswered.forEach(answer -> answer.completeExceptionally(gone()));
    }

    private static IOException gone() {
        return new IOException("the desktop's side has gone");
    }

    private void take(JSONObject about) throws JSONException {
        if (about.has("id")) {
            CompletableFuture<JSONObject> answer;
            synchronized (waiting) {
                answer = waiting.remove(about.getLong("id"));
            }
            if (answer != null) {
                answer.complete(about);
            }
            return;
        }
        String kind = about.getString("ev");
        main.post(() -> {
            Consumer<JSONObject> listener = listeners.get(kind);
            if (listener != null) {
                listener.accept(about);
            }
        });
    }
}
