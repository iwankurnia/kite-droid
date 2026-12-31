package org.kitedroid.link;

import android.net.LocalServerSocket;
import android.net.LocalSocket;
import android.net.LocalSocketAddress;
import android.os.Binder;
import android.os.IBinder;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import android.os.RemoteException;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;

/** Calls over two relays joined by a socket, both in this process: what arrives is what was sent. */
public final class RelayTest {
    private static int made;

    /** Answers with what it was sent, and calls the object it was given, if any. */
    private static final class Echo extends Binder {
        final BlockingQueue<String> heard = new LinkedBlockingQueue<>();

        @Override
        protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) throws RemoteException {
            int number = data.readInt();
            long nought = data.readLong();
            String text = data.readString();
            IBinder none = data.readStrongBinder();
            IBinder back = data.readStrongBinder();
            ParcelFileDescriptor file = data.readInt() == 1 ? data.readFileDescriptor() : null;
            int last = data.readInt();
            String read = "";
            if (file != null) {
                try (FileInputStream in = new ParcelFileDescriptor.AutoCloseInputStream(file)) {
                    read = new String(in.readAllBytes());
                } catch (IOException error) {
                    throw new AssertionError(error);
                }
            }
            heard.add(code + " " + number + " " + nought + " " + text + " " + none + " " + read + " " + last);
            if (back != null) {
                Parcel word = Parcel.obtain();
                word.writeString("and back");
                back.transact(2, word, null, IBinder.FLAG_ONEWAY);
            }
            if (reply != null) {
                reply.writeString(text);
                reply.writeInt(0);
                reply.writeStrongBinder(back);
            }
            return code != 9;
        }
    }

    private static synchronized LocalSocket[] joined() throws IOException {
        String name = "kite-droid relay test " + android.os.Process.myPid() + " " + made++;
        try (LocalServerSocket server = new LocalServerSocket(name)) {
            LocalSocket one = new LocalSocket();
            one.connect(new LocalSocketAddress(name));
            return new LocalSocket[] {one, server.accept()};
        }
    }

    private static int open() {
        return new java.io.File("/proc/self/fd").list().length;
    }

    public void testNoFileStaysOpen() throws Exception {
        LocalSocket[] sockets = joined();
        Relay there = new Relay(sockets[1], () -> {});
        Relay here = new Relay(sockets[0], () -> {});
        Echo echo = new Echo();
        there.offer(echo);
        there.start();
        here.start();
        ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
        Runtime.getRuntime().gc();
        int before = open();
        for (int call = 0; call < 50; call++) {
            Parcel data = Parcel.obtain();
            // A file that nobody reads: the call is of a code and shape the other does not look into.
            data.writeInt(0);
            data.writeLong(0);
            data.writeString("");
            data.writeStrongBinder(null);
            data.writeStrongBinder(null);
            data.writeInt(0);
            data.writeInt(0);
            data.writeFileDescriptor(pipe[0].getFileDescriptor());
            assert here.first().transact(1, data, Parcel.obtain(), 0);
            data.recycle();
        }
        int after = open();
        assert after < before + 10 : before + " open before, " + after + " after";
        here.close();
        pipe[0].close();
        pipe[1].close();
    }

    /** What a hostile process can send in place of a call: the relay ends, not the process that has it. */
    public void testAStrangersFramesEndTheRelay() throws Exception {
        int longest = 6 * ParcelWords.LONGEST;
        int[][] frames = {
            // The first number is the frame's length.
            {longest + 1}, {-1},
            // A call (1, and a number of eight bytes) of an object that nobody handed over, then of none.
            call(2, 0), call(0, 0),
            // A parcel longer than any, then one whose words are missing.
            call(1, ParcelWords.LONGEST + 1), call(1, 8),
        };
        for (int[] frame : frames) {
            LocalSocket[] sockets = joined();
            BlockingQueue<String> ended = new LinkedBlockingQueue<>();
            Echo echo = new Echo();
            Relay relay = new Relay(sockets[1], () -> ended.add("ended"));
            relay.offer(echo);
            relay.start();
            java.nio.ByteBuffer bytes = java.nio.ByteBuffer.allocate(64);
            bytes.putInt(frame[0]);
            if (frame.length > 1) {
                bytes.put((byte) 1).putLong(1);
                bytes.putInt(frame[1]).putInt(1).putInt(0).putInt(frame[2]);
            }
            sockets[0].getOutputStream().write(bytes.array(), 0, bytes.position());
            assert "ended".equals(ended.poll(5, TimeUnit.SECONDS)) : java.util.Arrays.toString(frame);
            assert echo.heard.isEmpty();
            sockets[0].close();
        }
    }

    /** The length of the frame, the object that is called, and how long the parcel says it is. */
    private static int[] call(int object, int size) {
        return new int[] {1 + 8 + 4 * 4, object, size};
    }

    public void testACallArrivesAsItWasSent() throws Exception {
        LocalSocket[] sockets = joined();
        Echo echo = new Echo();
        BlockingQueue<String> ended = new LinkedBlockingQueue<>();
        Relay there = new Relay(sockets[1], () -> ended.add("there"));
        Relay here = new Relay(sockets[0], () -> ended.add("here"));
        there.offer(echo);
        there.start();
        here.start();
        BlockingQueue<String> returned = new LinkedBlockingQueue<>();
        Binder mine = new Binder() {
            @Override
            protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) {
                returned.add(code + " " + data.readString());
                return true;
            }
        };
        ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
        try (OutputStream out = new ParcelFileDescriptor.AutoCloseOutputStream(pipe[1])) {
            out.write("through the pipe".getBytes());
        }
        Parcel data = Parcel.obtain();
        data.writeInt(7);
        data.writeLong(0);
        data.writeString("héllo");
        data.writeStrongBinder(null);
        data.writeStrongBinder(mine);
        data.writeInt(1);
        data.writeFileDescriptor(pipe[0].getFileDescriptor());
        data.writeInt(42);
        Parcel reply = Parcel.obtain();
        assert here.first().transact(1, data, reply, 0);
        String got = echo.heard.poll(2, TimeUnit.SECONDS);
        assert got.equals("1 7 0 héllo null through the pipe 42") : got;
        assert "2 and back".equals(returned.poll(2, TimeUnit.SECONDS));
        reply.setDataPosition(0);
        assert "héllo".equals(reply.readString()) && reply.readInt() == 0;
        // Ours came home as itself.
        assert reply.readStrongBinder() == mine;

        here.close();
        assert ended.poll(2, TimeUnit.SECONDS) != null && ended.poll(2, TimeUnit.SECONDS) != null;
        try {
            here.first().transact(1, Parcel.obtain(), Parcel.obtain(), 0);
            assert false : "nobody is there";
        } catch (RemoteException expected) {
            // As from a process that died.
        }
    }
}
