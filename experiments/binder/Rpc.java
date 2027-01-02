package org.kitedroid.experiment;

import android.database.CursorWindow;
import android.os.Binder;
import android.os.IBinder;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import android.os.RemoteException;
import com.android.internal.os.BinderInternal;
import java.io.File;
import java.io.FileOutputStream;
import java.util.Arrays;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** What AOSP's RPC binder can do for Java's objects: one line for each thing, whether it works or not. */
public final class Rpc {
    private final IBinder service;

    private Rpc(IBinder service) {
        this.service = service;
    }

    static native int serve(int fd, IBinder root, int threads);

    static native IBinder connect(int fd, int incoming);

    public static void main(String[] words) throws Exception {
        System.load(System.getenv("KD_NATIVE") + "/libkd_rpc.so");
        int fd = Integer.parseInt(System.getenv("KD_BROKER_FD_RPC"));
        if (words[0].equals("owner")) {
            System.out.println(serve(fd, new Ends.Service(), 4) == 0 ? "owner: ready" : "owner: no server");
            System.out.flush();
            new CountDownLatch(1).await();
        }
        IBinder service = connect(fd, 2);
        if (words[0].equals("numbers")) {
            Ends.numbers(service);
        }
        new Rpc(service).all();
        System.out.flush();
        Runtime.getRuntime().halt(0);
    }

    private interface Check {
        boolean works() throws Exception;
    }

    private static void check(String what, Check check) {
        String result;
        try {
            result = check.works() ? "ok " : "NO ";
        } catch (Exception | Error e) {
            result = "NO (" + e.toString().lines().findFirst().orElse("") + ") ";
        }
        System.out.println(result + what);
        System.out.flush();
    }

    private Parcel ask(int code, java.util.function.Consumer<Parcel> put) throws RemoteException {
        Parcel data = Parcel.obtain(service);
        Parcel reply = Parcel.obtain();
        put.accept(data);
        service.transact(code, data, reply, 0);
        return reply;
    }

    private void all() {
        for (int size : new int[] {5, 90_000, 300_000, 1_000_000}) {
            byte[] sent = new byte[size];
            check("echo of " + size, () ->
                    Arrays.equals(sent, ask(Ends.ECHO, p -> p.writeByteArray(sent)).createByteArray()));
        }
        check("a parcel not told who it is for", () -> {
            Parcel data = Parcel.obtain();
            Parcel reply = Parcel.obtain();
            data.writeByteArray(new byte[5]);
            service.transact(Ends.ECHO, data, reply, 0);
            return reply.createByteArray().length == 5;
        });
        Thread here = Thread.currentThread();
        Thread[] ran = new Thread[1];
        Binder back = new Binder() {
            @Override
            protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) {
                ran[0] = Thread.currentThread();
                reply.writeInt(1);
                return true;
            }
        };
        check("call back (its question made for it)", () -> ask(Ends.CALL_BACK, p -> {
            p.writeStrongBinder(back);
            p.writeInt(0);
        }).readInt() == 1);
        check("call back on the waiting thread", () -> ran[0] == here);
        check("file to the owner", () -> {
            File file = new File("/data/caller.txt");
            try (FileOutputStream out = new FileOutputStream(file)) {
                out.write("from the caller".getBytes());
            }
            try (ParcelFileDescriptor open =
                    ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)) {
                return ask(Ends.READ_FILE, p -> p.writeFileDescriptor(open.getFileDescriptor())).readString()
                        .equals("from the caller");
            }
        });
        check("pipe from the owner", () -> {
            try (var in = new ParcelFileDescriptor.AutoCloseInputStream(
                    ask(Ends.GIVE_PIPE, p -> {}).readFileDescriptor())) {
                return new String(in.readAllBytes()).equals("from the owner");
            }
        });
        check("rows of a provider", () -> {
            CursorWindow window = new CursorWindow("rows", 1 << 20);
            window.setNumColumns(1);
            window.allocRow();
            window.putString("a row of a provider", 0, 0);
            String row = ask(Ends.WINDOW, p -> window.writeToParcel(p, 0)).readString();
            return row.equals("a row of a provider");
        });
        check("own object comes back as itself", () -> {
            ask(Ends.KEEP, p -> p.writeStrongBinder(back));
            return ask(Ends.KEPT, p -> {}).readStrongBinder() == back;
        });
        check("an object of a third process handed on", () -> {
            ask(Ends.KEEP, p -> p.writeStrongBinder(BinderInternal.getContextObject()));
            return true;
        });
        check("still there", service::pingBinder);
        CountDownLatch died = new CountDownLatch(1);
        check("linkToDeath taken", () -> {
            service.linkToDeath(died::countDown, 0);
            return true;
        });
        check("who calls (Binder.getCallingUid)", () -> ask(Ends.WHO, p -> {}).readInt() > 0);
        check("still there after asking who calls", service::pingBinder);
        check("call to one that dies fails", () -> {
            try {
                ask(Ends.DIE, p -> {});
                return false;
            } catch (RemoteException e) {
                return true;
            }
        });
        check("linkToDeath tells", () -> died.await(5, TimeUnit.SECONDS));
    }
}
