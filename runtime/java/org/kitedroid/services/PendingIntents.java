package org.kitedroid.services;

import android.app.ActivityManager;
import android.app.ActivityThread;
import android.app.Application;
import android.app.PendingIntent;
import android.app.RemoteInput;
import android.content.IIntentReceiver;
import android.content.IIntentSender;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.RemoteException;
import android.util.Log;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.Objects;

/**
 * Pending intents, all of them the app's own. Two that are asked for alike are the same one: kind, request
 * code, the asking screen, the lasting flags and {@link Intent#filterEquals}. What the sender adds counts
 * only where it was not made immutable.
 */
final class PendingIntents {
    private static final String TAG = "kite-droid";
    /** As messages.py allows, less what the letters add. */
    private static final int BLOB_AT_MOST = 6000;

    /** {@code ActivityManager.INTENT_SENDER_*}. */
    private static final int BROADCAST = 1;
    private static final int ACTIVITY = 2;
    private static final int SERVICE = 4;
    private static final int FOREGROUND_SERVICE = 5;
    /** What a flag says of this one call; the others say what the pending intent is. */
    private static final int OF_THE_CALL = PendingIntent.FLAG_NO_CREATE | PendingIntent.FLAG_CANCEL_CURRENT
            | PendingIntent.FLAG_UPDATE_CURRENT;

    static final class Sender extends IIntentSender.Stub {
        final int type;
        final String resultWho;
        final int requestCode;
        final int flags;
        Intent intent;
        String resolved;
        Bundle options;
        boolean canceled;
        private PendingIntents owner;

        Sender(int type, String resultWho, int requestCode, int flags) {
            this.type = type;
            this.resultWho = resultWho;
            this.requestCode = requestCode;
            this.flags = flags;
        }

        @Override
        public void send(int code, Intent fill, String resolvedType, IBinder allowlist,
                IIntentReceiver finished, String permission, Bundle given) {
            owner.send(this, code, fill, finished);
        }
    }

    private final AppHolder app;
    private final ServiceRunner services;
    private final Broadcasts broadcasts;
    private final List<Sender> senders = new ArrayList<>();

    PendingIntents(AppHolder app, ServiceRunner services, Broadcasts broadcasts) {
        this.app = app;
        this.services = services;
        this.broadcasts = broadcasts;
    }

    /** Null where {@code FLAG_NO_CREATE} found none, and for anybody but the app itself. */
    synchronized IIntentSender get(int type, String packageName, String resultWho, int requestCode,
            Intent[] intents, String[] types, int flags, Bundle options) {
        if (app.called(packageName) == null || intents == null || intents.length == 0) {
            return null;
        }
        Intent intent = new Intent(intents[intents.length - 1]);
        // An immutable one is never answered with a mutable one that was made before.
        int lasting = flags & ~OF_THE_CALL;
        Sender found = senders.stream()
                .filter(one -> one.type == type && one.requestCode == requestCode && one.flags == lasting
                        && Objects.equals(one.resultWho, resultWho) && one.intent.filterEquals(intent))
                .findFirst()
                .orElse(null);
        if (found != null && (flags & PendingIntent.FLAG_CANCEL_CURRENT) != 0) {
            cancel(found);
            found = null;
        }
        if (found != null && (flags & PendingIntent.FLAG_UPDATE_CURRENT) == 0) {
            return found;
        }
        if (found == null) {
            if ((flags & PendingIntent.FLAG_NO_CREATE) != 0) {
                return null;
            }
            found = new Sender(type, resultWho, requestCode, lasting);
            found.owner = this;
            senders.add(found);
        }
        found.intent = intent;
        found.resolved = types == null ? null : types[types.length - 1];
        found.options = options;
        return found;
    }

    synchronized void cancel(IIntentSender sender) {
        if (sender instanceof Sender one) {
            one.canceled = true;
            senders.remove(one);
        }
    }

    /** {@code ActivityManager.START_*}: below 0 and the caller is told that it was cancelled. */
    int send(IIntentSender sender, int code, Intent fill, IIntentReceiver finished) {
        Sender one;
        Intent intent;
        synchronized (this) {
            if (!(sender instanceof Sender held) || held.canceled) {
                return ActivityManager.START_CANCELED;
            }
            one = held;
            intent = new Intent(one.intent);
            if (fill != null && (one.flags & PendingIntent.FLAG_IMMUTABLE) == 0) {
                intent.fillIn(fill, one.flags);
            }
            if ((one.flags & PendingIntent.FLAG_ONE_SHOT) != 0) {
                cancel(one);
            }
        }
        int result = perform(one, code, intent, finished);
        if (finished != null && one.type != BROADCAST) {
            try {
                finished.performReceive(intent, code, null, null, false, false, 0);
            } catch (RemoteException | RuntimeException error) {
                Log.w(TAG, "nobody heard that a pending intent was sent", error);
            }
        }
        return result;
    }

    private int perform(Sender one, int code, Intent intent, IIntentReceiver finished) {
        switch (one.type) {
            case BROADCAST -> broadcasts.send(
                    intent, one.resolved, finished, code, null, null, finished != null, false);
            case SERVICE, FOREGROUND_SERVICE -> services.start(intent);
            case ACTIVITY -> new Handler(Looper.getMainLooper()).post(() -> {
                Application context = ActivityThread.currentApplication();
                context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), one.options);
            });
            // A result for a screen (createPendingResult) has no user here.
            default -> Log.w(TAG, "a pending result for a screen is not sent");
        }
        return ActivityManager.START_SUCCESS;
    }

    synchronized ActivityManager.PendingIntentInfo info(IIntentSender sender) {
        return sender instanceof Sender one
                ? new ActivityManager.PendingIntentInfo(app.get().name(), InstalledApp.UID,
                        (one.flags & PendingIntent.FLAG_IMMUTABLE) != 0, one.type)
                : null;
    }

    /** A sender put together again from what the desktop's side kept, with the inputs for a reply. */
    record Kept(IIntentSender sender, RemoteInput[] inputs) {}

    /**
     * What it means, in bytes that a later process of the app can read; "" where it cannot be written down,
     * as with a file or a binder inside, or where it is too long to send.
     */
    synchronized String kept(IIntentSender sender, RemoteInput[] inputs) {
        return kept(sender, inputs, BLOB_AT_MOST);
    }

    /** The same, up to {@code atMost} bytes: what stays in the app's own folder has no limit of ours. */
    synchronized String kept(IIntentSender sender, RemoteInput[] inputs, int atMost) {
        if (!(sender instanceof Sender one) || one.canceled) {
            return "";
        }
        Parcel parcel = Parcel.obtain();
        try {
            parcel.writeInt(one.type);
            parcel.writeInt(one.flags);
            one.intent.writeToParcel(parcel, 0);
            parcel.writeTypedArray(inputs, 0);
            byte[] bytes = parcel.marshall();
            return bytes.length > atMost ? "" : Base64.getEncoder().encodeToString(bytes);
        } catch (RuntimeException error) {
            Log.i(TAG, "a press on it means nothing once the app has ended: " + error.getMessage());
            return "";
        } finally {
            parcel.recycle();
        }
    }

    /**
     * What makes two pending intents the same one, in any process of the app: what {@code filterEquals}
     * compares, with the request's code. Null for one that is not ours.
     */
    synchronized String key(IIntentSender sender) {
        if (!(sender instanceof Sender one)) {
            return null;
        }
        Intent intent = one.intent;
        return String.join("\0", "" + one.type, "" + one.requestCode, one.resultWho, intent.getAction(),
                intent.getDataString(), intent.getType(), intent.getIdentifier(), intent.getPackage(),
                intent.getComponent() == null ? null : intent.getComponent().flattenToString(),
                intent.getCategories() == null ? null : intent.getCategories().stream().sorted().toList()
                        .toString());
    }

    /** Null where there is nothing to read. The bytes are the app's own, handed back. */
    Kept restored(String blob) {
        if (blob.isEmpty()) {
            return null;
        }
        Parcel parcel = Parcel.obtain();
        try {
            byte[] bytes = Base64.getDecoder().decode(blob);
            parcel.unmarshall(bytes, 0, bytes.length);
            parcel.setDataPosition(0);
            Sender sender = new Sender(parcel.readInt(), null, 0, parcel.readInt());
            sender.owner = this;
            sender.intent = Intent.CREATOR.createFromParcel(parcel);
            return new Kept(sender, parcel.createTypedArray(RemoteInput.CREATOR));
        } catch (RuntimeException error) {
            // Written by an older version of the app, or of Android.
            Log.w(TAG, "what a notification meant cannot be read", error);
            return null;
        } finally {
            parcel.recycle();
        }
    }

    /** Whether what it sends names the package or the part that is to get it. */
    synchronized boolean isTargeted(IIntentSender sender) {
        return sender instanceof Sender one
                && (one.intent.getPackage() != null || one.intent.getComponent() != null);
    }

    boolean isActivity(IIntentSender sender) {
        return sender instanceof Sender one && one.type == ACTIVITY;
    }
}
