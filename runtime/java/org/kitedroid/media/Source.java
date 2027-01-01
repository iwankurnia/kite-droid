package org.kitedroid.media;

import android.media.MediaDataSource;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.Arrays;
import java.util.Map;

/**
 * Bytes that are not in a file: an internet address or an app's {@link MediaDataSource}. The reader on the
 * desktop's side (bridge/media/demux.c) asks for them one piece at a time over a socket and a thread of ours
 * answers, so that nothing is fetched before it is needed and a stream without an end plays too.
 */
final class Source {
    /** Where the bytes come from. Used by one thread at a time. */
    interface Bytes {
        /** All of them, or -1 if nobody knows. */
        long size() throws IOException;

        boolean seekable();

        /** Up to {@code most} bytes from {@code at}; 0 or less at the end. */
        int read(long at, byte[] into, int most) throws IOException;

        void close() throws IOException;
    }

    private static final int MOST = 1 << 16;
    private static final int PATIENCE_MS = 15000;

    private final Bytes bytes;
    private final FileDescriptor ours;
    private FileDescriptor theirs;

    /** Starts to answer. The reader takes a copy of {@link #end}; then {@link #handedOver} is called. */
    Source(Bytes bytes) throws IOException {
        this.bytes = bytes;
        ours = new FileDescriptor();
        theirs = new FileDescriptor();
        try {
            Os.socketpair(OsConstants.AF_UNIX, OsConstants.SOCK_STREAM, 0, ours, theirs);
        } catch (ErrnoException error) {
            throw new IOException(error);
        }
        Thread thread = new Thread(this::answer, "media-source");
        thread.setDaemon(true);
        thread.start();
    }

    FileDescriptor end() {
        return theirs;
    }

    void handedOver() {
        close(theirs);
        theirs = null;
    }

    /** From any thread: a reader that waits for bytes gets the end of them, now and from then on. */
    void cancel() {
        try {
            Os.shutdown(ours, OsConstants.SHUT_RDWR);
        } catch (ErrnoException error) {
            // It has ended by itself.
        }
    }

    private static void close(FileDescriptor file) {
        try {
            Os.close(file);
        } catch (ErrnoException error) {
            // Nothing is left to close.
        }
    }

    private void answer() {
        // It asks with the place (8 bytes) and how many (4); the answer is how many come (4) and those.
        byte[] asked = new byte[12];
        byte[] data = new byte[4 + MOST];
        byte[] piece = new byte[MOST];
        try (FileInputStream from = new FileInputStream(ours);
                FileOutputStream to = new FileOutputStream(ours)) {
            DataInputStream all = new DataInputStream(from);
            while (true) {
                all.readFully(asked);
                ByteBuffer words = ByteBuffer.wrap(asked).order(ByteOrder.nativeOrder());
                int got;
                try {
                    got = bytes.read(words.getLong(0), piece, Math.min(MOST, words.getInt(8)));
                } catch (IOException | RuntimeException error) {
                    System.out.println("media source: " + error);
                    got = -1;
                }
                ByteBuffer.wrap(data).order(ByteOrder.nativeOrder()).putInt(0, got);
                System.arraycopy(piece, 0, data, 4, Math.max(0, got));
                to.write(data, 0, 4 + Math.max(0, got));
            }
        } catch (EOFException closed) {
            // The reader has closed its end.
        } catch (IOException error) {
            // Cancelled.
        } finally {
            try {
                bytes.close();
            } catch (IOException | RuntimeException error) {
                System.out.println("media source: " + error);
            }
            close(ours);
        }
    }

    static Bytes of(MediaDataSource source) {
        return new Bytes() {
            @Override
            public long size() throws IOException {
                return source.getSize();
            }

            @Override
            public boolean seekable() {
                return true;
            }

            @Override
            public int read(long at, byte[] into, int most) throws IOException {
                return source.readAt(at, into, 0, most);
            }

            @Override
            public void close() throws IOException {
                source.close();
            }
        };
    }

    /** An internet address, through the app's own HTTP client. */
    static final class Http implements Bytes {
        // Closer than this, what lies between is read and dropped: cheaper than asking anew.
        private static final int NEAR = 1 << 17;

        private final URL url;
        private final Map<String, String> headers;
        private HttpURLConnection connection;
        private InputStream in;
        private long at;
        private long size = -1;
        private boolean ranges;
        private byte[] head = new byte[0];

        Http(URL url, Map<String, String> headers) throws IOException {
            this.url = url;
            this.headers = headers;
            connect(0);
        }

        /** The first bytes, which stay readable: what kind of thing this is. */
        byte[] head(int most) throws IOException {
            byte[] first = new byte[most];
            int n = 0;
            while (n < most) {
                int got = in.read(first, n, most - n);
                if (got < 0) break;
                n += got;
            }
            at += n;
            head = Arrays.copyOf(first, n);
            return head;
        }

        private void connect(long from) throws IOException {
            close();
            int code = ask(from, true);
            if (from == 0 && code != HttpURLConnection.HTTP_OK && code != HttpURLConnection.HTTP_PARTIAL) {
                // Some servers of live streams refuse the question for a part.
                close();
                code = ask(0, false);
            }
            if (code == HttpURLConnection.HTTP_PARTIAL) {
                String range = connection.getHeaderField("Content-Range");
                int slash = range == null ? -1 : range.lastIndexOf('/');
                ranges = true;
                try {
                    if (slash >= 0) size = Long.parseLong(range.substring(slash + 1).trim());
                } catch (NumberFormatException unknown) {
                    // "*": the server does not know either.
                }
            } else if (code == HttpURLConnection.HTTP_OK && from == 0) {
                size = connection.getContentLengthLong();
            } else {
                throw new IOException("HTTP " + code + " for " + url);
            }
            in = connection.getInputStream();
            at = from;
        }

        private int ask(long from, boolean part) throws IOException {
            connection = (HttpURLConnection) url.openConnection();
            connection.setConnectTimeout(PATIENCE_MS);
            connection.setReadTimeout(PATIENCE_MS);
            for (Map.Entry<String, String> one : headers.entrySet()) {
                connection.setRequestProperty(one.getKey(), one.getValue());
            }
            // A packed answer has other places than the file.
            connection.setRequestProperty("Accept-Encoding", "identity");
            if (part) connection.setRequestProperty("Range", "bytes=" + from + "-");
            return connection.getResponseCode();
        }

        @Override
        public long size() {
            return size;
        }

        @Override
        public boolean seekable() {
            return ranges && size > 0;
        }

        /** All that is left, for a playlist or a file whose server sends no parts of it. */
        InputStream rest() {
            return in;
        }

        @Override
        public int read(long from, byte[] into, int most) throws IOException {
            if (from < head.length) {
                int n = (int) Math.min(most, head.length - from);
                System.arraycopy(head, (int) from, into, 0, n);
                return n;
            }
            if (size >= 0 && from >= size) return 0;
            if (in == null || from < at || from - at > NEAR) {
                if (!ranges) throw new IOException("the server sends no parts of " + url);
                connect(from);
            }
            while (at < from) {
                long gone = in.skip(from - at);
                if (gone <= 0) {
                    if (in.read() < 0) return 0;
                    gone = 1;
                }
                at += gone;
            }
            int n;
            try {
                n = in.read(into, 0, most);
            } catch (IOException error) {
                // A connection that broke: once more from here, where that can be.
                if (!ranges) throw error;
                connect(from);
                n = in.read(into, 0, most);
            }
            if (n > 0) at += n;
            return n;
        }

        @Override
        public void close() {
            if (connection != null) connection.disconnect();
            connection = null;
            in = null;
        }
    }
}
