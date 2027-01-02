package org.kitedroid.experiment;

import android.database.CursorWindow;
import android.os.Binder;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Message;
import android.os.Messenger;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import android.os.Process;
import android.os.RemoteException;
import com.android.internal.os.BinderInternal;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.util.Arrays;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** The two ends of M11.1: `owner` has the objects, `caller` checks or measures calls to them. */
public final class Ends {
    static final int OFFER = 0x4b444f;
    static final int FIND = 0x4b4446;
    static final int SERVICE = 1;
    static final int HIDDEN = 2;
    static final int MESSENGER = 3;

    static final int ECHO = 1;
    static final int CALL_BACK = 2;
    static final int READ_FILE = 3;
    static final int GIVE_PIPE = 4;
    static final int WHO = 5;
    static final int NOTE = 6;
    static final int NOTES = 7;
    static final int DIE = 8;
    static final int THROW = 9;
    static final int KEEP = 10;
    static final int KEPT = 11;
    static final int WINDOW = 12;
    static final int DEEPER = 13;

    private Ends() {}

    public static void main(String[] words) throws Exception {
        switch (words[0]) {
            case "owner" -> owner();
            case "caller" -> new Checks().all();
            case "numbers" -> numbers(find(SERVICE));
            default -> throw new IllegalArgumentException(words[0]);
        }
        System.out.flush();
        // As an app ends: with no word to anybody.
        Runtime.getRuntime().halt(0);
    }

    static void offer(int part, IBinder object) throws RemoteException {
        Parcel data = Parcel.obtain();
        data.writeInt(part);
        data.writeStrongBinder(object);
        BinderInternal.getContextObject().transact(OFFER, data, null, 0);
        data.recycle();
    }

    static IBinder find(int part) throws RemoteException {
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        data.writeInt(part);
        BinderInternal.getContextObject().transact(FIND, data, reply, 0);
        IBinder found = reply.dataSize() == 0 ? null : reply.readStrongBinder();
        reply.recycle();
        data.recycle();
        return found;
    }

    private static void owner() throws Exception {
        HandlerThread thread = new HandlerThread("messages");
        thread.start();
        Messenger messenger = new Messenger(new Handler(thread.getLooper(), message -> {
            try {
                message.replyTo.send(Message.obtain(null, message.what, message.arg1 * 2, 0));
            } catch (RemoteException e) {
                System.out.println("owner: no reply: " + e);
            }
            return true;
        }));
        Service service = new Service();
        offer(SERVICE, service);
        offer(HIDDEN, new Binder());
        offer(MESSENGER, messenger.getBinder());
        System.out.println("owner: ready");
        System.out.flush();
        new CountDownLatch(1).await();
    }

    /** What a service of an app might do. */
    static final class Service extends Binder {
        private final StringBuilder notes = new StringBuilder();
        private IBinder kept;

        @Override
        protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) throws RemoteException {
            switch (code) {
                case ECHO -> reply.writeByteArray(data.createByteArray());
                case CALL_BACK -> {
                    IBinder other = data.readStrongBinder();
                    Parcel question = Parcel.obtain(other); // as what aidl writes does; RPC binder needs it
                    Parcel answer = Parcel.obtain();
                    question.writeStrongBinder(this);
                    question.writeInt(data.readInt());
                    other.transact(DEEPER, question, answer, 0);
                    reply.writeInt(answer.readInt());
                    question.recycle();
                    answer.recycle();
                }
                case READ_FILE -> {
                    try (ParcelFileDescriptor file = data.readFileDescriptor();
                            FileInputStream in = new FileInputStream(file.getFileDescriptor())) {
                        reply.writeString(new String(in.readAllBytes()));
                    } catch (java.io.IOException e) {
                        reply.writeString(e.toString());
                    }
                }
                case GIVE_PIPE -> {
                    try {
                        ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
                        reply.writeFileDescriptor(pipe[0].getFileDescriptor());
                        try (var out = new ParcelFileDescriptor.AutoCloseOutputStream(pipe[1])) {
                            out.write("from the owner".getBytes());
                        }
                        pipe[0].close();
                    } catch (java.io.IOException e) {
                        throw new IllegalStateException(e);
                    }
                }
                case WHO -> {
                    reply.writeInt(getCallingUid());
                    reply.writeInt(getCallingPid());
                }
                case NOTE -> {
                    synchronized (notes) {
                        notes.append(data.readInt()).append(' ');
                    }
                }
                case NOTES -> {
                    synchronized (notes) {
                        reply.writeString(notes.toString());
                    }
                }
                case DIE -> Runtime.getRuntime().halt(1);
                case THROW -> throw new IllegalStateException("thrown by the owner");
                case KEEP -> {
                    kept = data.readStrongBinder();
                    reply.writeInt(kept == this ? 1 : 0);
                }
                case KEPT -> {
                    reply.writeStrongBinder(kept);
                    kept = null;
                }
                case WINDOW -> {
                    CursorWindow window = CursorWindow.CREATOR.createFromParcel(data);
                    reply.writeString(window.getString(0, 0));
                    window.close();
                }
                default -> {
                    return super.onTransact(code, data, reply, flags);
                }
            }
            return true;
        }
    }

    /** One line for each thing that works; the first that does not ends it. */
    static final class Checks {
        private final IBinder service;

        Checks() throws RemoteException {
            service = find(SERVICE);
            check("found", service != null && service.pingBinder());
        }

        private static void check(String what, boolean right) {
            System.out.println((right ? "ok " : "WRONG ") + what);
            if (!right) {
                System.out.flush();
                Runtime.getRuntime().halt(1);
            }
        }

        /** What to put in, and what to do with what comes back. */
        private interface Use<T> {
            T with(Parcel parcel) throws Exception;
        }

        private <T> T call(int code, Use<?> put, Use<T> take) throws Exception {
            Parcel data = Parcel.obtain();
            Parcel reply = Parcel.obtain();
            try {
                put.with(data);
                service.transact(code, data, reply, 0);
                return take.with(reply);
            } finally {
                data.recycle();
                reply.recycle();
            }
        }

        void all() throws Exception {
            for (int size : new int[] {0, 5, 8_000, 9_000, 300_000, 1_000_000}) {
                byte[] sent = new byte[size];
                new java.util.Random(size).nextBytes(sent);
                byte[] back = call(ECHO, p -> write(() -> p.writeByteArray(sent)), Parcel::createByteArray);
                check("echo of " + size, Arrays.equals(sent, back));
            }
            check("caller known", call(WHO, p -> null, p -> p.readInt() == Process.myUid() + 1
                    && p.readInt() > 0));
            callBack();
            files();
            order();
            identity();
            boolean thrown = false;
            try {
                call(THROW, p -> null, p -> {
                    p.readException();
                    return null;
                });
            } catch (IllegalStateException e) {
                thrown = "thrown by the owner".equals(e.getMessage());
            }
            check("exception", thrown);
            messenger();
            many();
            check("hidden part not found", find(HIDDEN) == null);
            death();
        }

        private static Object write(Runnable what) {
            what.run();
            return null;
        }

        private void callBack() throws Exception {
            Thread here = Thread.currentThread();
            Thread[] ran = new Thread[1];
            Binder back = new Binder() {
                @Override
                protected boolean onTransact(int code, Parcel data, Parcel reply, int flags)
                        throws RemoteException {
                    ran[0] = Thread.currentThread();
                    IBinder owner = data.readStrongBinder();
                    int left = data.readInt();
                    if (left == 0) {
                        reply.writeInt(1);
                        return true;
                    }
                    Parcel question = Parcel.obtain();
                    Parcel answer = Parcel.obtain();
                    question.writeStrongBinder(this);
                    question.writeInt(left - 1);
                    owner.transact(CALL_BACK, question, answer, 0);
                    reply.writeInt(answer.readInt() + 1);
                    return true;
                }
            };
            int depth = call(CALL_BACK, p -> write(() -> {
                p.writeStrongBinder(back);
                p.writeInt(5);
            }), Parcel::readInt);
            check("call back, six deep", depth == 6);
            check("call back on the waiting thread", ran[0] == here);
        }

        private void files() throws Exception {
            File file = new File("/data/caller.txt");
            try (FileOutputStream out = new FileOutputStream(file)) {
                out.write("from the caller".getBytes());
            }
            try (ParcelFileDescriptor open =
                    ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)) {
                String read = call(READ_FILE, p -> write(() ->
                        p.writeFileDescriptor(open.getFileDescriptor())), Parcel::readString);
                check("file to the owner", "from the caller".equals(read));
            }
            String read = call(GIVE_PIPE, p -> null, p -> {
                try (var in = new ParcelFileDescriptor.AutoCloseInputStream(p.readFileDescriptor())) {
                    return new String(in.readAllBytes());
                }
            });
            check("pipe from the owner", "from the owner".equals(read));
            CursorWindow window = new CursorWindow("rows", 1 << 20);
            window.setNumColumns(1);
            window.allocRow();
            window.putString("a row of a provider", 0, 0);
            String row = call(WINDOW, p -> write(() -> window.writeToParcel(p, 0)), Parcel::readString);
            check("rows of a provider", "a row of a provider".equals(row));
        }

        private void order() throws Exception {
            StringBuilder right = new StringBuilder();
            for (int i = 0; i < 500; i++) {
                Parcel data = Parcel.obtain();
                data.writeInt(i);
                service.transact(NOTE, data, null, IBinder.FLAG_ONEWAY);
                data.recycle();
                right.append(i).append(' ');
            }
            String notes = "";
            for (int i = 0; i < 100 && notes.length() < right.length(); i++) {
                Thread.sleep(20);
                notes = call(NOTES, p -> null, Parcel::readString);
            }
            check("500 one-way calls in order", right.toString().equals(notes));
        }

        private void identity() throws Exception {
            Binder mine = new Binder();
            call(KEEP, p -> write(() -> p.writeStrongBinder(mine)), p -> null);
            check("own object comes back as itself", call(KEPT, p -> null, Parcel::readStrongBinder) == mine);
            check("owner gets its own as itself",
                    call(KEEP, p -> write(() -> p.writeStrongBinder(service)), Parcel::readInt) == 1);
            check("same proxy for the same object", find(SERVICE) == service);
        }

        private void messenger() throws Exception {
            HandlerThread thread = new HandlerThread("replies");
            thread.start();
            CountDownLatch done = new CountDownLatch(1);
            int[] answer = new int[1];
            Message message = Message.obtain(null, 7, 21, 0);
            message.replyTo = new Messenger(new Handler(thread.getLooper(), reply -> {
                answer[0] = reply.arg1;
                done.countDown();
                return true;
            }));
            new Messenger(find(MESSENGER)).send(message);
            check("Messenger and its reply", done.await(5, TimeUnit.SECONDS) && answer[0] == 42);
        }

        private void many() throws Exception {
            Thread[] threads = new Thread[8];
            int[] right = new int[threads.length];
            for (int i = 0; i < threads.length; i++) {
                int mine = i;
                threads[i] = new Thread(() -> {
                    try {
                        for (int j = 0; j < 500; j++) {
                            byte[] sent = {(byte) mine, (byte) j};
                            byte[] back = call(ECHO, p -> write(() -> p.writeByteArray(sent)),
                                    Parcel::createByteArray);
                            right[mine] += Arrays.equals(sent, back) ? 1 : 0;
                        }
                    } catch (Exception e) {
                        System.out.println(e);
                    }
                });
                threads[i].start();
            }
            for (Thread thread : threads) {
                thread.join();
            }
            check("eight threads at once", Arrays.stream(right).sum() == 500 * threads.length);
            // Objects that are dropped must be let go of at the other side, or this fills the table.
            for (int i = 0; i < 10_000; i++) {
                call(KEEP, p -> write(() -> p.writeStrongBinder(new Binder())), p -> null);
                if (i % 1000 == 0) {
                    System.gc();
                    call(GIVE_PIPE, p -> null, p -> {
                        p.readFileDescriptor().close();
                        return null;
                    });
                }
            }
            check("10,000 objects handed over", service.pingBinder());
        }

        private void death() throws Exception {
            CountDownLatch died = new CountDownLatch(1);
            service.linkToDeath(died::countDown, 0);
            boolean failed = false;
            try {
                call(DIE, p -> null, p -> null);
            } catch (RemoteException e) {
                failed = true;
            }
            check("call to one that dies fails: DeadObjectException", failed);
            check("linkToDeath", died.await(5, TimeUnit.SECONDS));
            check("dead afterwards", !service.isBinderAlive() && !service.pingBinder());
            boolean refused = false;
            try {
                service.linkToDeath(() -> {}, 0);
            } catch (RemoteException e) {
                refused = true;
            }
            check("linkToDeath of a dead one is refused", refused);
        }
    }

    static void numbers(IBinder service) throws Exception {
        for (int size : new int[] {16, 4096, 65536, 300_000}) {
            measure(service, size, size < 65536 ? 30_000 : 2_000);
        }
        measureOneWay(service);
        System.out.println("caller: idle");
        System.out.flush();
        new CountDownLatch(1).await();
    }

    private static void measure(IBinder service, int size, int calls) throws Exception {
        byte[] sent = new byte[size];
        long[] each = new long[calls];
        for (int round = 0; round < 2; round++) { // the first warms the runtime up
            long start = System.nanoTime();
            for (int i = 0; i < calls; i++) {
                long before = System.nanoTime();
                Parcel data = Parcel.obtain(service);
                Parcel reply = Parcel.obtain();
                data.writeByteArray(sent);
                service.transact(ECHO, data, reply, 0);
                reply.createByteArray();
                data.recycle();
                reply.recycle();
                each[i] = System.nanoTime() - before;
            }
            if (round == 1) {
                long took = System.nanoTime() - start;
                Arrays.sort(each);
                System.out.printf(
                        "%d bytes there and back: %d calls a second, half within %d us, 99 %% in %d us%n",
                        size, calls * 1_000_000_000L / took, each[calls / 2] / 1000,
                        each[calls * 99 / 100] / 1000);
            }
        }
    }

    private static void measureOneWay(IBinder service) throws Exception {
        long start = System.nanoTime();
        int sent = 0;
        for (int i = 0; i < 20_000; i++) {
            // A new one each time: RPC binder ends the process when a parcel is sent twice.
            Parcel data = Parcel.obtain(service);
            data.writeInt(1);
            sent += service.transact(NOTE, data, null, IBinder.FLAG_ONEWAY) ? 1 : 0;
            data.recycle();
        }
        service.pingBinder();
        long took = System.nanoTime() - start;
        long rate = sent * 1_000_000_000L / took;
        System.out.printf("one-way: %d of %d taken, %d a second%n", sent, 20_000, rate);
    }
}
