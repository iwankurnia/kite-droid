package org.kitedroid.start;

import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.LocalSocket;
import android.os.Binder;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.ParcelFileDescriptor;
import java.io.File;
import java.io.IOException;
import java.util.concurrent.CompletableFuture;
import org.kitedroid.link.Relay;

/**
 * A second process of an app: it runs one service, for the process that asked for it, and ends with the
 * socket between them. For now the service is the web view's drawing process.
 */
public final class ChildProcess {
    /** The one call the parent makes itself; all others go to the service. */
    public static final int BIND = IBinder.FIRST_CALL_TRANSACTION;

    private ChildProcess() {}

    /**
     * Runs the main thread until the other side is gone.
     *
     * @param socket the number of the descriptor to the parent, as the desktop's side passed it on
     */
    public static void run(AppStart start, int socket) throws IOException {
        // Held for as long as this runs: once nothing points to it, its file is closed.
        try (ParcelFileDescriptor held = ParcelFileDescriptor.adoptFd(socket)) {
            serve(start, new LocalSocket(held.getFileDescriptor()));
        }
    }

    private static void serve(AppStart start, LocalSocket link) {
        Relay relay = new Relay(link, () -> System.exit(0));
        relay.offer(new Binder() {
            @Override
            protected boolean onTransact(int code, Parcel data, Parcel reply, int flags) {
                if (code != BIND) {
                    return false;
                }
                String service = data.readString();
                Intent intent = Intent.CREATOR.createFromParcel(data);
                reply.writeStrongBinder(bind(start, service, intent));
                return true;
            }
        });
        relay.start();
        Looper.loop();
    }

    /** Services are made on the main thread; this is asked from one of the relay's. */
    private static IBinder bind(AppStart start, String service, Intent intent) {
        CompletableFuture<IBinder> made = new CompletableFuture<>();
        new Handler(Looper.getMainLooper()).post(() -> {
            try {
                PackageManager packages = start.systemContext().getPackageManager();
                made.complete(start.serve(
                        PackageReader.webView(packages, new File(Features.WEB_VIEW)), service, intent));
            } catch (BadPackage | StartFailed error) {
                made.completeExceptionally(error);
            }
        });
        return made.join();
    }
}
