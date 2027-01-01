package org.kitedroid.files;

import android.app.ActivityThread;
import android.app.ContentProviderHolder;
import android.content.ContentProvider;
import android.content.Intent;
import android.content.UriPermission;
import android.content.pm.ApplicationInfo;
import android.content.pm.ProviderInfo;
import android.net.Uri;
import android.provider.DocumentsContract;
import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kitedroid.Hidden;
import org.kitedroid.link.Link;
import org.kitedroid.screens.Elsewhere;
import org.kitedroid.screens.Outside;

/** The app's side of the person's files: the one thing of this package that the stand-in services know. */
public final class SharedFiles {
    private static final Hidden.Method<ContentProvider, Object> FACE =
            Hidden.method(ContentProvider.class, "getIContentProvider");

    private final Door door = new Door();
    private final UriTable given = new UriTable(door);
    private final Pickers pickers = new Pickers(door, given);
    private final MediaShelf media = new MediaShelf(door);
    private final Clips clips = new Clips(door, given);
    private volatile ApplicationInfo app;
    /** Guarded by this; each made when first asked for. */
    private final Map<String, ContentProvider> providers = new HashMap<>();

    public void join(Link link) {
        door.join(link);
        link.on("media", about -> mediaChanged());
    }

    /**
     * The intent for what the desktop hands the app (`open` of docs/PROTOCOL.md), or null where it holds
     * nothing; the app is given the files' keys as for picked ones.
     */
    public Intent opened(JSONObject about) {
        JSONArray files = about.optJSONArray("files");
        List<Uri> uris = new ArrayList<>();
        Set<String> types = new LinkedHashSet<>();
        boolean write = true;
        for (int i = 0; files != null && i < files.length(); i++) {
            JSONObject file = files.optJSONObject(i);
            String id = PickedFiles.idOf(file);
            uris.add(DocumentsContract.buildDocumentUri(PickedFiles.AUTHORITY, id));
            types.add(PickedFiles.mimeOf(file));
            given.give(PickedFiles.keyOf(id), file.optBoolean("write"), false);
            write &= file.optBoolean("write");
        }
        Intent intent = Outside.received(about, uris, List.copyOf(types));
        if (intent != null && !uris.isEmpty()) {
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                    | (write ? Intent.FLAG_GRANT_WRITE_URI_PERMISSION : 0));
        }
        return intent;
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

    public Clips clips() {
        return clips;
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
