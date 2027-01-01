package org.kitedroid.services;

import android.content.ClipData;
import android.content.ClipDescription;
import android.content.IClipboard;
import android.content.IOnPrimaryClipChangedListener;
import android.os.RemoteException;
import android.util.Log;
import java.util.List;
import java.util.concurrent.CopyOnWriteArrayList;
import org.kitedroid.files.Clips;
import org.kitedroid.files.SharedFiles;

/**
 * The clipboard. Listeners hear of what the app itself puts there and of nothing else: what is copied
 * elsewhere is not the app's to know while it is in the background, and nothing tells it when it comes back.
 */
final class ClipboardHandler extends Handler {
    private final Clips clips;
    private final List<IOnPrimaryClipChangedListener> listeners = new CopyOnWriteArrayList<>();

    ClipboardHandler(SharedFiles files) {
        super(IClipboard.class);
        this.clips = files.clips();
    }

    void setPrimaryClip(ClipData clip) {
        clips.set(clip);
        changed();
    }

    void clearPrimaryClip() {
        clips.clear();
        changed();
    }

    ClipData getPrimaryClip() {
        return clips.get();
    }

    ClipDescription getPrimaryClipDescription() {
        return clips.description();
    }

    boolean hasPrimaryClip() {
        return clips.description() != null;
    }

    boolean hasClipboardText() {
        ClipDescription there = clips.description();
        return there != null && there.hasMimeType("text/*");
    }

    void addPrimaryClipChangedListener(IOnPrimaryClipChangedListener listener) {
        listeners.add(listener);
    }

    void removePrimaryClipChangedListener(IOnPrimaryClipChangedListener listener) {
        listeners.removeIf(one -> one.asBinder() == listener.asBinder());
    }

    private void changed() {
        for (IOnPrimaryClipChangedListener listener : listeners) {
            try {
                listener.dispatchPrimaryClipChanged();
            } catch (RemoteException error) {
                Log.w("kite-droid", "a clipboard listener failed", error);
            }
        }
    }
}
