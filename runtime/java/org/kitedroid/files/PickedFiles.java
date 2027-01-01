package org.kitedroid.files;

import android.content.pm.ApplicationInfo;
import android.content.pm.ProviderInfo;
import android.content.res.AssetFileDescriptor;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.graphics.Point;
import android.os.CancellationSignal;
import android.os.ParcelFileDescriptor;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.provider.DocumentsProvider;
import android.system.ErrnoException;
import android.system.Os;
import android.webkit.MimeTypeMap;
import java.io.FileDescriptor;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.Arrays;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/**
 * The files and folders the person picked, as Android's own Files app offers them. A document's id is the
 * random key, or the key, a slash and a path inside the picked folder; it is never a path of the person's.
 * The desktop's side opens everything and checks it.
 */
public final class PickedFiles extends DocumentsProvider {
    public static final String AUTHORITY = "org.kitedroid.files";
    private static final String ACCESS = "android.permission.MANAGE_DOCUMENTS";
    private static final String[] COLUMNS = {
        Document.COLUMN_DOCUMENT_ID, Document.COLUMN_DISPLAY_NAME, Document.COLUMN_MIME_TYPE,
        Document.COLUMN_SIZE, Document.COLUMN_LAST_MODIFIED, Document.COLUMN_FLAGS
    };

    private final Door door;

    PickedFiles(Door door) {
        this.door = door;
    }

    /** What the package service says of this provider; `app` is whose process it lives in. */
    static ProviderInfo info(ApplicationInfo app) {
        ProviderInfo info = new ProviderInfo();
        info.authority = AUTHORITY;
        info.name = PickedFiles.class.getName();
        info.packageName = app.packageName;
        info.processName = app.processName;
        info.applicationInfo = app;
        info.enabled = true;
        // Android refuses a documents provider that is not set up like this.
        info.exported = true;
        info.grantUriPermissions = true;
        info.readPermission = ACCESS;
        info.writePermission = ACCESS;
        return info;
    }

    static String keyOf(String id) {
        int slash = id.indexOf('/');
        return slash < 0 ? id : id.substring(0, slash);
    }

    /** The id of what a `files` entry of the desktop's side tells of. */
    static String idOf(JSONObject file) {
        String rel = file.optString("rel");
        return file.optString("key") + (rel.isEmpty() ? "" : "/" + rel);
    }

    static String mimeOf(JSONObject file) {
        return file.optBoolean("dir") ? Document.MIME_TYPE_DIR : file.optString("mime");
    }

    private static Message ask(String what, String id) {
        int slash = id.indexOf('/');
        return Message.request(what)
                .with("key", keyOf(id))
                .with("rel", slash < 0 ? "" : id.substring(slash + 1));
    }

    private static JSONObject part(JSONObject answer, String name) throws FileNotFoundException {
        JSONObject part = answer.optJSONObject(name);
        if (part == null) {
            throw new FileNotFoundException("the desktop's side told of nothing");
        }
        return part;
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public Cursor queryRoots(String[] projection) {
        // Nothing to browse: the desktop's window is where things are chosen.
        return new MatrixCursor(projection == null ? new String[] {"root_id"} : projection);
    }

    @Override
    public Cursor queryDocument(String id, String[] projection) throws FileNotFoundException {
        MatrixCursor cursor = new MatrixCursor(projection == null ? COLUMNS : projection);
        row(cursor, part(door.tell(ask("about", id)), "file"));
        return cursor;
    }

    @Override
    public Cursor queryChildDocuments(String id, String[] projection, String sortOrder)
            throws FileNotFoundException {
        MatrixCursor cursor = new MatrixCursor(projection == null ? COLUMNS : projection);
        int from = 0;
        do {
            JSONObject answer = door.tell(ask("list", id).with("from", from));
            JSONArray files = answer.optJSONArray("files");
            for (int i = 0; files != null && i < files.length(); i++) {
                row(cursor, files.optJSONObject(i));
            }
            int next = answer.optInt("next", 0);
            from = next > from ? next : 0;
        } while (from > 0);
        return cursor;
    }

    private static void row(MatrixCursor cursor, JSONObject file) {
        boolean folder = file.optBoolean("dir");
        int flags = 0;
        if (file.optBoolean("write")) {
            flags = folder ? Document.FLAG_DIR_SUPPORTS_CREATE : Document.FLAG_SUPPORTS_WRITE;
            if (!file.optString("rel").isEmpty()) {
                flags |= Document.FLAG_SUPPORTS_DELETE | Document.FLAG_SUPPORTS_RENAME;
            }
        }
        if (file.optBoolean("thumb")) {
            flags |= Document.FLAG_SUPPORTS_THUMBNAIL;
        }
        MatrixCursor.RowBuilder row = cursor.newRow();
        for (String column : cursor.getColumnNames()) {
            row.add(switch (column) {
                case Document.COLUMN_DOCUMENT_ID -> idOf(file);
                case Document.COLUMN_DISPLAY_NAME -> file.optString("name");
                case Document.COLUMN_MIME_TYPE -> mimeOf(file);
                case Document.COLUMN_SIZE -> folder ? null : file.optLong("size");
                case Document.COLUMN_LAST_MODIFIED -> file.optLong("time");
                case Document.COLUMN_FLAGS -> flags;
                default -> null;
            });
        }
    }

    @Override
    public boolean isChildDocument(String parent, String id) {
        boolean below = id.equals(parent) || id.startsWith(parent + "/");
        return below && !Arrays.asList(id.split("/")).contains("..");
    }

    @Override
    public ParcelFileDescriptor openDocument(String id, String mode, CancellationSignal signal)
            throws FileNotFoundException {
        return own(door.file(ask("open", id).with("mode", mode)));
    }

    @Override
    public AssetFileDescriptor openDocumentThumbnail(String id, Point size, CancellationSignal signal)
            throws FileNotFoundException {
        return new AssetFileDescriptor(own(door.file(ask("thumbnail", id))), 0,
                AssetFileDescriptor.UNKNOWN_LENGTH);
    }

    private static ParcelFileDescriptor own(FileDescriptor file) throws FileNotFoundException {
        try {
            ParcelFileDescriptor held = ParcelFileDescriptor.dup(file);
            Os.close(file);
            return held;
        } catch (IOException | ErrnoException error) {
            throw new FileNotFoundException("the file cannot be held: " + error.getMessage());
        }
    }

    @Override
    public String createDocument(String parent, String mime, String name) throws FileNotFoundException {
        boolean folder = Document.MIME_TYPE_DIR.equals(mime);
        String ending = folder || mime == null || name.lastIndexOf('.') > 0
                ? null
                : MimeTypeMap.getSingleton().getExtensionFromMimeType(mime);
        String full = ending == null ? name : name + "." + ending;
        JSONObject made = door.tell(ask("make", parent).with("name", full).with("dir", folder));
        return idOf(part(made, "file"));
    }

    @Override
    public String renameDocument(String id, String name) throws FileNotFoundException {
        return idOf(part(door.tell(ask("rename", id).with("name", name)), "file"));
    }

    @Override
    public void deleteDocument(String id) throws FileNotFoundException {
        door.tell(ask("delete", id));
    }

    @Override
    public void removeDocument(String id, String parent) throws FileNotFoundException {
        deleteDocument(id);
    }
}
