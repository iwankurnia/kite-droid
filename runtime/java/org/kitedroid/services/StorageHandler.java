package org.kitedroid.services;

import android.os.Environment;
import android.os.UserHandle;
import android.os.storage.IStorageManager;
import android.os.storage.StorageVolume;
import java.io.File;

/** One volume, the phone's own shared storage. Without it pickers and players fail on a null. */
final class StorageHandler extends Handler {
    private final File folder;

    StorageHandler(File folder) {
        super(IStorageManager.class);
        this.folder = folder;
    }

    StorageVolume[] getVolumeList() {
        // Only the folder's name is promised here; who may read and write in it is the box's matter.
        folder.mkdirs();
        boolean primary = true;
        boolean removable = false;
        boolean emulated = true;
        boolean externallyManaged = false;
        boolean massStorage = false;
        long largestFile = 0;  // no limit of its own
        return new StorageVolume[] {
            new StorageVolume("emulated;0", folder, folder, "Internal storage", primary, removable, emulated,
                    externallyManaged, massStorage, largestFile, UserHandle.SYSTEM, null, null,
                    Environment.MEDIA_MOUNTED)
        };
    }
}
