package org.kitedroid.services;

import android.app.IUriGrantsManager;
import android.content.pm.ParceledListSlice;
import android.net.Uri;
import java.util.ArrayList;
import org.kitedroid.files.SharedFiles;

/** {@code takePersistableUriPermission} and its relatives: the app keeps a picked file after a restart. */
final class UriGrantsHandler extends Handler {
    private final SharedFiles files;

    UriGrantsHandler(SharedFiles files) {
        super(IUriGrantsManager.class);
        this.files = files;
    }

    void takePersistableUriPermission(Uri uri, int flags, String toPackage, int userId) {
        files.keep(uri, flags);
    }

    void releasePersistableUriPermission(Uri uri, int flags, String toPackage, int userId) {
        files.release(uri, flags);
    }

    /** The app hands none out, so only what came in is ever listed. */
    ParceledListSlice<?> getUriPermissions(String packageName, boolean incoming, boolean persistedOnly) {
        return new ParceledListSlice<>(incoming ? files.kept() : new ArrayList<>());
    }
}
