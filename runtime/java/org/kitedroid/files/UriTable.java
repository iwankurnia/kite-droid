package org.kitedroid.files;

import android.content.Intent;
import android.content.UriPermission;
import android.net.Uri;
import android.provider.DocumentsContract;
import android.util.AtomicFile;
import android.util.Log;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/**
 * What the app was given: which keys it may read or write, and which addresses it keeps after a restart, as
 * Android's uri grants. The checks that protect the person are the desktop side's; these make the app's own
 * questions come out as on a phone.
 */
final class UriTable {
    private static final String TAG = "kite-droid";
    private static final int ACCESS =
            Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION;

    /** @param persistable whether the app may ask to keep it */
    private record Given(int modes, boolean persistable) {}

    private record Kept(int modes, long time) {}

    private final Door door;
    /** Guarded by this. By key. */
    private final Map<String, Given> given = new HashMap<>();
    private final Map<Uri, Kept> kept = new LinkedHashMap<>();
    private AtomicFile notes;
    private boolean read;

    UriTable(Door door) {
        this.door = door;
    }

    /** Where the kept addresses are noted: the app's own data folder. */
    synchronized void in(File folder) {
        notes = new AtomicFile(new File(folder, "kite-droid-uri-grants.json"));
    }

    /** The key in an address of ours, or null for any other address. */
    static String keyOf(Uri uri) {
        if (!PickedFiles.AUTHORITY.equals(uri.getAuthority())) {
            return null;
        }
        try {
            String id = DocumentsContract.isTreeUri(uri)
                    ? DocumentsContract.getTreeDocumentId(uri)
                    : DocumentsContract.getDocumentId(uri);
            return PickedFiles.keyOf(id);
        } catch (IllegalArgumentException error) {
            return null;
        }
    }

    /** Asks nothing of the desktop's side: what was kept is added to this when it is first needed. */
    synchronized void give(String key, boolean write, boolean persistable) {
        Given had = given.getOrDefault(key, new Given(0, false));
        int modes = write ? ACCESS : Intent.FLAG_GRANT_READ_URI_PERMISSION;
        given.put(key, new Given(had.modes() | modes, had.persistable() || persistable));
    }

    synchronized boolean allows(Uri uri, int modes) {
        String key = keyOf(uri);
        if (key == null) {
            return false;
        }
        load();
        Given held = given.get(key);
        int wanted = modes & ACCESS;
        return held != null && (held.modes() & wanted) == wanted;
    }

    synchronized void keep(Uri uri, int flags) {
        String key = keyOf(uri);
        load();
        Given held = key == null ? null : given.get(key);
        int wanted = flags & ACCESS;
        if (held == null || !held.persistable() || wanted == 0 || (held.modes() & wanted) != wanted) {
            throw new SecurityException("No persistable permission grants found for " + uri);
        }
        if (!read && noted()) {
            // Writing now would forget all that was kept before.
            throw new SecurityException("cannot keep " + uri + ": what was kept before is not known yet");
        }
        try {
            door.tell(Message.request("keep").with("key", key));
        } catch (FileNotFoundException error) {
            throw new SecurityException("cannot keep " + uri + ": " + error.getMessage());
        }
        Kept before = kept.get(uri);
        int modes = wanted | (before == null ? 0 : before.modes());
        kept.put(uri, new Kept(modes, System.currentTimeMillis()));
        save();
    }

    synchronized void release(Uri uri, int flags) {
        load();
        Kept before = kept.get(uri);
        if (before == null) {
            throw new SecurityException("No persisted permission grants found for " + uri);
        }
        int left = before.modes() & ~flags;
        if (left != 0) {
            kept.put(uri, new Kept(left, before.time()));
        } else {
            kept.remove(uri);
            forget(keyOf(uri));
        }
        save();
    }

    synchronized List<UriPermission> kept() {
        load();
        List<UriPermission> all = new ArrayList<>();
        kept.forEach((uri, one) -> all.add(new UriPermission(uri, one.modes(), one.time())));
        return all;
    }

    /** The desktop's side forgets the key once no address with it is kept. */
    private void forget(String key) {
        if (kept.keySet().stream().anyMatch(uri -> key.equals(keyOf(uri)))) {
            return;
        }
        try {
            door.tell(Message.request("keep").with("key", key).with("off", true));
        } catch (FileNotFoundException error) {
            Log.w(TAG, "the desktop's side still remembers a released file", error);
        }
    }

    /** What was kept before this start, as far as the desktop's side still remembers it. */
    private void load() {
        if (read || !noted()) {
            return;
        }
        try {
            JSONArray known = door.tell(Message.request("kept")).getJSONArray("keys");
            Set<String> there = new HashSet<>();
            for (int i = 0; i < known.length(); i++) {
                there.add(known.getString(i));
            }
            JSONArray found = new JSONArray(new String(notes.readFully(), StandardCharsets.UTF_8));
            for (int i = 0; i < found.length(); i++) {
                JSONObject one = found.getJSONObject(i);
                Uri uri = Uri.parse(one.getString("uri"));
                String key = keyOf(uri);
                if (key != null && there.contains(key)) {
                    int modes = one.getInt("modes") & ACCESS;
                    kept.put(uri, new Kept(modes, one.getLong("time")));
                    Given had = given.getOrDefault(key, new Given(0, false));
                    given.put(key, new Given(had.modes() | modes, true));
                }
            }
            read = true;
        } catch (FileNotFoundException error) {
            // Asked again next time: the desktop's side may only be late.
            Log.w(TAG, "cannot ask what was kept", error);
        } catch (IOException | JSONException error) {
            Log.w(TAG, "the note of kept files is not understood, so nothing of it counts", error);
            read = true;
        }
    }

    private boolean noted() {
        return notes != null && notes.getBaseFile().exists();
    }

    private void save() {
        if (notes == null) {
            return;
        }
        FileOutputStream out = null;
        try {
            JSONArray all = new JSONArray();
            for (Map.Entry<Uri, Kept> one : kept.entrySet()) {
                all.put(new JSONObject()
                        .put("uri", one.getKey().toString())
                        .put("modes", one.getValue().modes())
                        .put("time", one.getValue().time()));
            }
            out = notes.startWrite();
            out.write(all.toString().getBytes(StandardCharsets.UTF_8));
            notes.finishWrite(out);
            read = true;
        } catch (IOException | JSONException error) {
            if (out != null) {
                notes.failWrite(out);
            }
            Log.w(TAG, "cannot note which files are kept", error);
        }
    }
}
