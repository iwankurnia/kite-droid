package org.kitedroid.link;

import android.net.LocalSocket;
import android.os.Binder;
import android.os.IBinder;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import android.os.RemoteException;
import android.system.ErrnoException;
import android.system.Os;
import android.util.Log;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.FileDescriptor;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * Binder calls between two processes of one app, over a socket of their own. Each side has stand-ins for the
 * other's objects; an object met in a call gets one on the way. Android's binder driver is not there, and the
 * stand-in for it reaches nobody.
 *
 * <p>The other side is not trusted more than the socket: it can call only objects that were handed to it.
 * One-way calls run one after another, in the order sent; the others on a few threads. Who sends more than
 * can wait for them loses the relay. Nothing counts references: an object handed over is kept until the relay
 * ends.
 */
public final class Relay implements ParcelWords.Objects {
    private static final String TAG = "kite-droid";
    private static final int CALL = 1;
    private static final int REPLY = 2;
    private static final int FRAME_LONGEST = 6 * ParcelWords.LONGEST;
    /** A call that is not answered by then has a dead or a hung process at the other end. */
    private static final int SECONDS = 20;
    /** The most objects of the other's, or of ours, that a relay holds. */
    private static final int OBJECTS = 256;
    /** The most calls that run at once, and that wait to run. */
    private static final int THREADS = 8;
    private static final int WAITING = 256;

    private final LocalSocket socket;
    private final Runnable ended;
    private final ExecutorService inOrder = pool(1);
    private final ExecutorService calls = pool(THREADS);
    private final Map<Long, CompletableFuture<Answer>> waiting = new ConcurrentHashMap<>();
    /** Guarded by {@code this}: ours, by the positive name the other knows them by, and back. */
    private final List<IBinder> ours = new ArrayList<>();
    private final Map<IBinder, Integer> names = new HashMap<>();
    /** Guarded by {@code this}: stand-ins for the other's, by the other's name. */
    private final Map<Integer, Stand> theirs = new HashMap<>();
    private long last;
    private volatile boolean closed;

    private static ExecutorService pool(int threads) {
        ThreadPoolExecutor pool = new ThreadPoolExecutor(threads, threads, 10, TimeUnit.SECONDS,
                new LinkedBlockingQueue<>(WAITING));
        pool.allowCoreThreadTimeOut(true);
        return pool;
    }

    private record Answer(boolean known, byte[] body, List<FileDescriptor> files) {}

    /** @param ended run once, on the reader's thread, when the other side is gone */
    public Relay(LocalSocket socket, Runnable ended) {
        this.socket = socket;
        this.ended = ended;
    }

    /** Hands out an object before the first call; the other side gets it from {@code first()}. */
    public synchronized void offer(IBinder object) {
        name(object);
    }

    public void start() {
        Thread reader = new Thread(this::read, "kite-droid relay");
        reader.setDaemon(true);
        reader.start();
    }

    /** The stand-in for the object the other side offered first. */
    public IBinder first() {
        return named(1);
    }

    /** In our words: a positive name for an object of ours, the negated one for a stand-in going home. */
    @Override
    public synchronized int name(IBinder object) {
        if (object instanceof Stand stand && stand.relay() == this) {
            return -stand.number;
        }
        Integer known = names.get(object);
        if (known == null) {
            if (ours.size() >= OBJECTS) {
                throw new IllegalStateException("too many objects handed over");
            }
            ours.add(object);
            known = ours.size();
            names.put(object, known);
        }
        return known;
    }

    /** In the other's words: its positive names are its objects, the negated ones ours. */
    @Override
    public synchronized IBinder named(int name) {
        if (name < 0 && -name >= 1 && -name <= ours.size()) {
            return ours.get(-name - 1);
        }
        if (name > 0 && (theirs.containsKey(name) || theirs.size() < OBJECTS)) {
            return theirs.computeIfAbsent(name, Stand::new);
        }
        throw new IllegalStateException("no object " + name);
    }

    /** Stands for an object of the other side. */
    private final class Stand extends Binder {
        private final int number;

        private Stand(int number) {
            this.number = number;
        }

        private Relay relay() {
            return Relay.this;
        }

        @Override
        protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) throws RemoteException {
            return call(number, code, data, reply, flags);
        }
    }

    private boolean call(int target, int code, Parcel data, Parcel reply, int flags) throws RemoteException {
        boolean oneWay = (flags & IBinder.FLAG_ONEWAY) != 0;
        long serial;
        CompletableFuture<Answer> answer = new CompletableFuture<>();
        synchronized (waiting) {
            serial = ++last;
            if (!oneWay) {
                waiting.put(serial, answer);
            }
        }
        try {
            send(CALL, serial, data, out -> {
                out.writeInt(target);
                out.writeInt(code);
                out.writeInt(flags);
            });
            if (oneWay) {
                return true;
            }
            if (closed) {
                throw new RemoteException("the other process has gone");
            }
            Answer got = answer.get(SECONDS, TimeUnit.SECONDS);
            if (reply != null) {
                DataInputStream in = new DataInputStream(new ByteArrayInputStream(got.body()));
                ParcelWords.read(in, reply, got.files(), this);
                close(got.files());
            }
            return got.known();
        } catch (IOException | InterruptedException | ExecutionException | TimeoutException error) {
            throw new RemoteException("a call to the other process failed: " + error);
        } finally {
            waiting.remove(serial);
        }
    }

    private interface Head {
        void write(DataOutputStream out) throws IOException;
    }

    private void send(int kind, long serial, Parcel parcel, Head head) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        DataOutputStream out = new DataOutputStream(bytes);
        out.writeByte(kind);
        out.writeLong(serial);
        head.write(out);
        List<ParcelFileDescriptor> files = new ArrayList<>();
        try {
            ParcelWords.write(parcel, out, files, this);
            byte[] frame = bytes.toByteArray();
            synchronized (socket) {
                DataOutputStream to = new DataOutputStream(socket.getOutputStream());
                socket.setFileDescriptorsForSend(files.isEmpty() ? null
                        : files.stream().map(ParcelFileDescriptor::getFileDescriptor)
                                .toArray(FileDescriptor[]::new));
                // In one write: each one carries the files again, and `writeInt` makes four.
                to.write(ByteBuffer.allocate(Integer.BYTES).putInt(frame.length).array());
                socket.setFileDescriptorsForSend(null);
                to.write(frame);
                to.flush();
            }
        } finally {
            for (ParcelFileDescriptor file : files) {
                file.close();
            }
        }
    }

    /** What came over the socket is ours; the parcels have their own copies. */
    private static void close(List<FileDescriptor> files) {
        for (FileDescriptor file : files) {
            try {
                Os.close(file);
            } catch (ErrnoException ignored) {
                // Closed already.
            }
        }
        files.clear();
    }

    private void read() {
        try {
            DataInputStream in = new DataInputStream(socket.getInputStream());
            while (true) {
                int length = in.readInt();
                // Files travel with a frame's first bytes.
                FileDescriptor[] came = socket.getAncillaryFileDescriptors();
                if (length < 0 || length > FRAME_LONGEST) {
                    throw new IOException("a frame of " + length + " bytes");
                }
                byte[] frame = new byte[length];
                in.readFully(frame);
                List<FileDescriptor> files = new ArrayList<>();
                if (came != null) {
                    files.addAll(Arrays.asList(came));
                }
                take(frame, files);
            }
        } catch (IOException | RuntimeException error) {
            Log.i(TAG, "the other process's relay ended: " + error);
        }
        closed = true;
        waiting.values().forEach(one -> one.completeExceptionally(new IOException("gone")));
        inOrder.shutdown();
        calls.shutdown();
        ended.run();
    }

    private void take(byte[] frame, List<FileDescriptor> files) throws IOException {
        DataInputStream in = new DataInputStream(new ByteArrayInputStream(frame));
        int kind = in.readByte();
        long serial = in.readLong();
        if (kind == REPLY) {
            boolean known = in.readBoolean();
            CompletableFuture<Answer> one = waiting.get(serial);
            if (one != null) {
                one.complete(new Answer(known, in.readAllBytes(), files));
            } else {
                close(files);
            }
            return;
        }
        if (kind != CALL) {
            throw new IOException("a frame of an unknown kind");
        }
        int target = in.readInt();
        int code = in.readInt();
        int flags = in.readInt();
        IBinder object = named(-target);
        Parcel data = Parcel.obtain();
        try {
            ParcelWords.read(in, data, files, this);
        } finally {
            close(files);
        }
        boolean oneWay = (flags & IBinder.FLAG_ONEWAY) != 0;
        (oneWay ? inOrder : calls).execute(() -> run(object, serial, code, data, flags, oneWay));
    }

    private void run(IBinder object, long serial, int code, Parcel data, int flags, boolean oneWay) {
        Parcel reply = oneWay ? null : Parcel.obtain();
        boolean known = false;
        try {
            known = object.transact(code, data, reply, flags);
        } catch (RemoteException | RuntimeException error) {
            Log.w(TAG, "a call from the other process failed", error);
        }
        data.recycle();
        if (oneWay) {
            return;
        }
        boolean answered = known;
        try {
            send(REPLY, serial, reply, out -> out.writeBoolean(answered));
        } catch (IOException error) {
            Log.w(TAG, "cannot answer the other process", error);
        } finally {
            reply.recycle();
        }
    }

    public void close() {
        try {
            socket.shutdownInput();
            socket.shutdownOutput();
            socket.close();
        } catch (IOException ignored) {
            // It is gone already.
        }
    }
}
