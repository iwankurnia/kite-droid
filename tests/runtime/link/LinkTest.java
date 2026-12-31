package org.kitedroid.link;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.os.Looper;
import android.system.Os;
import java.io.BufferedReader;
import java.io.File;
import java.io.FileDescriptor;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/** The link to the desktop's side, with this test at the other end. */
public class LinkTest {
    /** Ends Looper.loop, which the main looper has no other way to leave. */
    private static final class Heard extends RuntimeException {}

    private final LocalSocket desktop;
    private final BufferedReader lines;
    private final Link link;
    private boolean lost;

    public LinkTest() throws IOException {
        if (Looper.getMainLooper() == null) {
            Looper.prepareMainLooper();
        }
        File path = File.createTempFile("link", null, new File("/tmp"));
        path.delete();
        LocalSocket bound = new LocalSocket();
        bound.bind(new LocalSocketAddress(path.toString(), LocalSocketAddress.Namespace.FILESYSTEM));
        LocalServerSocket server = new LocalServerSocket(bound.getFileDescriptor());
        link = Link.to(path.toString(), () -> {
            lost = true;
            throw new Heard();
        });
        desktop = server.accept();
        lines = new BufferedReader(
                new InputStreamReader(desktop.getInputStream(), StandardCharsets.UTF_8));
    }

    private void say(String line) throws IOException {
        desktop.getOutputStream().write((line + "\n").getBytes(StandardCharsets.UTF_8));
    }

    private static void runUntilHeard() {
        try {
            Looper.loop();
        } catch (Heard done) {
            return;
        }
    }

    public void testARequestGetsItsAnswer() throws Exception {
        CompletableFuture<JSONObject> first = link.request(Message.request("one"));
        CompletableFuture<JSONObject> second = link.request(Message.request("two"));
        JSONObject asked = new JSONObject(lines.readLine());
        JSONObject then = new JSONObject(lines.readLine());
        assert asked.getString("do").equals("one") : asked;
        // Out of order: each finds its own.
        say(new JSONObject().put("id", then.getLong("id")).put("n", 2).toString());
        say(new JSONObject().put("id", asked.getLong("id")).put("n", 1).toString());
        assert first.get(5, TimeUnit.SECONDS).getInt("n") == 1;
        assert second.get(5, TimeUnit.SECONDS).getInt("n") == 2;
    }

    public void testAnEventReachesItsListenerOnTheMainThread() throws IOException {
        boolean[] onMain = {false};
        link.on("frame", event -> {
            onMain[0] = Looper.getMainLooper().isCurrentThread();
            throw new Heard();
        });
        say("{\"ev\": \"nobody listens\"}");
        say("{\"ev\": \"frame\"}");
        runUntilHeard();
        assert onMain[0];
    }

    public void testFilesGoBesideTheirLine() throws Exception {
        FileDescriptor[] pipe = Os.pipe();
        link.send(Message.event("present").carrying(pipe[1]));
        lines.readLine();
        FileDescriptor[] got = desktop.getAncillaryFileDescriptors();
        assert got != null && got.length == 1;
        Os.write(got[0], new byte[] {7}, 0, 1);
        byte[] read = new byte[1];
        assert Os.read(pipe[0], read, 0, 1) == 1 && read[0] == 7;
    }

    public void testTheEndOfTheDesktopIsTold() throws Exception {
        CompletableFuture<JSONObject> before = link.request(Message.request("one"));
        lines.readLine();
        desktop.shutdownOutput();
        runUntilHeard();
        assert lost;
        ends(before);
        ends(link.request(Message.request("two")));
    }

    /** No answer can come any more, and whoever waits for one is told. */
    private static void ends(CompletableFuture<JSONObject> answer) throws Exception {
        try {
            answer.get(5, TimeUnit.SECONDS);
            throw new AssertionError("an answer out of nowhere");
        } catch (ExecutionException expected) {
            assert expected.getCause() instanceof IOException : expected;
        }
    }
}
