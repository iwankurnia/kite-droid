package org.kitedroid.services;

import android.content.IContentService;
import android.database.IContentObserver;
import android.net.Uri;
import android.os.IBinder;
import android.os.RemoteException;
import java.util.ArrayList;
import java.util.List;

/** Who waits to hear that content has changed. There is one app, so all of them are in this process. */
final class ContentHandler extends Handler {
    private record Watch(Uri uri, boolean below, IContentObserver observer) {}

    private final List<Watch> watches = new ArrayList<>();

    ContentHandler() {
        super(IContentService.class);
    }

    synchronized void registerContentObserver(Uri uri, boolean below, IContentObserver observer, int user,
            int targetSdk) {
        watches.add(new Watch(uri, below, observer));
    }

    synchronized void unregisterContentObserver(IContentObserver observer) {
        IBinder gone = observer.asBinder();
        watches.removeIf(watch -> watch.observer().asBinder() == gone);
    }

    void notifyChange(Uri[] uris, IContentObserver source, boolean wantsOwn, int flags, int user,
            int targetSdk, String caller) {
        for (Uri uri : uris) {
            List<Watch> heard = new ArrayList<>();
            synchronized (this) {
                for (Watch watch : watches) {
                    if (meets(watch, uri)) {
                        heard.add(watch);
                    }
                }
            }
            for (Watch watch : heard) {
                boolean own = source != null && watch.observer().asBinder() == source.asBinder();
                if (own && !wantsOwn) {
                    continue;
                }
                try {
                    watch.observer().onChangeEtc(own, new Uri[] {uri}, flags, user);
                } catch (RemoteException error) {
                    android.util.Log.w("kite-droid", "an observer has gone", error);
                }
            }
        }
    }

    /** As Android's tree of observers has it: at the address or above it, and below it where asked for. */
    private static boolean meets(Watch watch, Uri changed) {
        String watched = watch.uri().getAuthority() + watch.uri().getPath();
        String told = changed.getAuthority() + changed.getPath();
        return watched.equals(told) || watched.startsWith(told + "/")
                || watch.below() && told.startsWith(watched.replaceFirst("/$", "") + "/");
    }
}
