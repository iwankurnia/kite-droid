package org.kitedroid.files;

import android.app.ActivityThread;
import android.app.ContentProviderHolder;
import android.content.Intent;
import android.content.UriPermission;
import android.content.pm.ApplicationInfo;
import android.content.pm.ProviderInfo;
import android.net.Uri;
import java.io.File;
import java.util.List;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.screens.Elsewhere;

/** The app's side of the person's files: the one thing of this package that the stand-in services know. */
public final class SharedFiles {
    private static final Hidden.Method<android.content.ContentProvider, Object> FACE =
            Hidden.method(android.content.ContentProvider.class, "getIContentProvider");

    private final Door door = new Door();
    private final UriTable given = new UriTable(door);
    private final Pickers pickers = new Pickers(door, given);
    private volatile ApplicationInfo app;
    /** Guarded by this; made when first asked for. */
    private PickedFiles provider;

    public void join(Link link) {
        door.join(link);
    }

    public void installed(ApplicationInfo info) {
        app = info;
        given.in(new File(info.dataDir));
    }

    public Elsewhere pickers() {
        return pickers;
    }

    /** Whether the desktop's window answers this intent and no activity of the app's. */
    public static boolean answers(Intent intent, String ownPackage) {
        return Pickers.outside(intent, ownPackage) != null;
    }

    /** Of our provider, or null before the app is bound. */
    public ProviderInfo providerInfo() {
        ApplicationInfo bound = app;
        return bound == null ? null : PickedFiles.info(new ApplicationInfo(bound));
    }

    /** Our provider, in the shape `ActivityThread` takes one from the activity service. */
    public ContentProviderHolder provider() {
        ProviderInfo info = providerInfo();
        if (info == null) {
            return null;
        }
        ContentProviderHolder holder = new ContentProviderHolder(info);
        holder.provider = (android.content.IContentProvider) FACE.call(made(info));
        holder.noReleaseNeeded = true;
        return holder;
    }

    private synchronized PickedFiles made(ProviderInfo info) {
        if (provider == null) {
            PickedFiles fresh = new PickedFiles(door);
            fresh.attachInfo(ActivityThread.currentApplication(), info);
            provider = fresh;
        }
        return provider;
    }

    public boolean allows(Uri uri, int modes) {
        return given.allows(uri, modes);
    }

    public void keep(Uri uri, int flags) {
        given.keep(uri, flags);
    }

    public void release(Uri uri, int flags) {
        given.release(uri, flags);
    }

    public List<UriPermission> kept() {
        return given.kept();
    }
}
