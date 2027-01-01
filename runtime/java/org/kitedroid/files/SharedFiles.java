package org.kitedroid.files;

import android.app.ActivityThread;
import android.app.ContentProviderHolder;
import android.content.ContentProvider;
import android.content.Intent;
import android.content.UriPermission;
import android.content.pm.ApplicationInfo;
import android.content.pm.ProviderInfo;
import android.net.Uri;
import java.io.File;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.screens.Elsewhere;

/** The app's side of the person's files: the one thing of this package that the stand-in services know. */
public final class SharedFiles {
    private static final Hidden.Method<ContentProvider, Object> FACE =
            Hidden.method(ContentProvider.class, "getIContentProvider");

    private final Door door = new Door();
    private final UriTable given = new UriTable(door);
    private final Pickers pickers = new Pickers(door, given);
    private final MediaShelf media = new MediaShelf(door);
    private volatile ApplicationInfo app;
    /** Guarded by this; each made when first asked for. */
    private final Map<String, ContentProvider> providers = new HashMap<>();

    public void join(Link link) {
        door.join(link);
        link.on("media", about -> mediaChanged());
    }

    private void mediaChanged() {
        media.changed();
        android.app.Application running = ActivityThread.currentApplication();
        if (running != null) {
            running.getContentResolver().notifyChange(Uri.parse("content://media/external"), null);
        }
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

    /** Of one of our providers, or null for another name and before the app is bound. */
    public ProviderInfo providerInfo(String authority) {
        ApplicationInfo bound = app;
        if (bound == null || authority == null) {
            return null;
        }
        ApplicationInfo copy = new ApplicationInfo(bound);
        return switch (authority) {
            case PickedFiles.AUTHORITY -> PickedFiles.info(copy);
            case MediaShelf.AUTHORITY -> MediaShelf.info(copy, authority, MediaShelf.class);
            case DownloadShelf.AUTHORITY -> MediaShelf.info(copy, authority, DownloadShelf.class);
            default -> null;
        };
    }

    /** One of our providers, in the shape `ActivityThread` takes one from the activity service. */
    public ContentProviderHolder provider(String authority) {
        ProviderInfo info = providerInfo(authority);
        if (info == null) {
            return null;
        }
        ContentProviderHolder holder = new ContentProviderHolder(info);
        holder.provider = (android.content.IContentProvider) FACE.call(made(info));
        holder.noReleaseNeeded = true;
        return holder;
    }

    private synchronized ContentProvider made(ProviderInfo info) {
        return providers.computeIfAbsent(info.authority, authority -> {
            ContentProvider fresh = switch (authority) {
                case MediaShelf.AUTHORITY -> media;
                case DownloadShelf.AUTHORITY -> new DownloadShelf(door);
                default -> new PickedFiles(door);
            };
            fresh.attachInfo(ActivityThread.currentApplication(), info);
            return fresh;
        });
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
