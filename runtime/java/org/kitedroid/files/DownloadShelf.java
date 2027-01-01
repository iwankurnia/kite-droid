package org.kitedroid.files;

import android.content.ContentUris;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.HashMap;
import java.util.Map;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/**
 * What {@code DownloadManager} talks to. The app's own process fetches, with the app's own network and so no
 * more than the app could fetch itself, into the app's folder in Downloads. It ends with the app: there is no
 * service of the desktop's that goes on.
 */
public final class DownloadShelf extends Shelf {
    public static final String AUTHORITY = "downloads";
    private static final String FOLDER = "own.Downloads";
    // DownloadManager's own numbers.
    private static final int RUNNING = 192;
    private static final int SUCCESS = 200;
    private static final int FAILED = 491;
    private static final String[] NUMBERS = {
        "destination", "status", "total_size", "bytes_so_far", "lastmod", "last_modified_timestamp",
        "allow_write", "deleted"
    };
    private static final String[] TEXTS = {
        "_data", "local_filename", "mediaprovider_uri", "title", "description", "uri", "hint", "mimetype",
        "media_type", "local_uri", "reason", "rel"
    };

    private final Door door;
    private final SQLiteDatabase table = table("downloads", NUMBERS, TEXTS);
    /** Guarded by itself: what still runs. */
    private final Map<Long, Thread> running = new HashMap<>();
    private long last;

    DownloadShelf(Door door) {
        this.door = door;
    }

    @Override
    SQLiteDatabase rows() {
        return table;
    }

    @Override
    Part part(Uri uri) {
        long id = idOf(uri);
        return new Part("downloads", id < 0 ? null : "_id = " + id, null);
    }

    @Override
    public String getType(Uri uri) {
        try (Cursor found = query(uri, new String[] {"mimetype"}, null, null, null)) {
            return idOf(uri) >= 0 && found.moveToFirst() ? found.getString(0) : null;
        }
    }

    @Override
    public synchronized Uri insert(Uri uri, ContentValues values) {
        String address = values.getAsString("uri");
        if (address == null || !address.matches("(?i)https?://.+")) {
            throw new IllegalArgumentException("only http and https can be downloaded");
        }
        long id = ++last;
        String hint = values.getAsString("hint");
        String title = values.getAsString("title");
        String from = hint != null ? hint : title != null && !title.isEmpty() ? title : address;
        String name = Uri.parse(from).getLastPathSegment();
        name = name == null || name.equals(".") || name.equals("..") ? "download" : name.replace('/', '_');

        ContentValues row = new ContentValues();
        row.put("_id", id);
        row.put("uri", address);
        row.put("title", title == null ? name : title);
        row.put("description", values.getAsString("description"));
        row.put("mimetype", values.getAsString("mimetype"));
        row.put("media_type", values.getAsString("mimetype"));
        row.put("destination", values.getAsInteger("destination"));
        row.put("status", RUNNING);
        row.put("total_size", -1);
        row.put("bytes_so_far", 0);
        row.put("lastmod", System.currentTimeMillis());
        row.put("last_modified_timestamp", System.currentTimeMillis());
        row.put("deleted", 0);
        put(table, "downloads", row);
        Map<String, String> headers = new HashMap<>();
        for (String key : values.keySet()) {
            if (key.startsWith("http_header_")) {
                String[] header = values.getAsString(key).split(":", 2);
                if (header.length == 2) {
                    headers.put(header[0].trim(), header[1].trim());
                }
            }
        }
        String saved = name;
        Thread thread = new Thread(() -> fetch(id, address, saved, headers), "download");
        synchronized (running) {
            running.put(id, thread);
        }
        thread.start();
        return ContentUris.withAppendedId(uri, id);
    }

    private void fetch(long id, String address, String name, Map<String, String> headers) {
        ContentValues end = new ContentValues();
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(address).openConnection();
            headers.forEach(connection::setRequestProperty);
            int code = connection.getResponseCode();
            if (code != HttpURLConnection.HTTP_OK) {
                end.put("status", code >= 400 ? code : FAILED);
                return;
            }
            JSONObject file = door.tell(Message.request("make").with("key", FOLDER).with("rel", "")
                    .with("name", name).with("dir", false)).getJSONObject("file");
            String rel = file.getString("rel");
            end.put("rel", rel);
            end.put("_data", MediaShelf.STORAGE + file.getString("at"));
            end.put("local_filename", MediaShelf.STORAGE + file.getString("at"));
            end.put("local_uri",
                    Uri.fromFile(new File(MediaShelf.STORAGE + file.getString("at"))).toString());
            update(id, "total_size", connection.getContentLengthLong());
            FileDescriptor target = door.file(Message.request("open").with("key", FOLDER).with("rel", rel)
                    .with("mode", "w"));
            long done = 0;
            try (InputStream in = connection.getInputStream();
                    FileOutputStream out = new FileOutputStream(target)) {
                byte[] piece = new byte[65536];
                for (int got = in.read(piece); got >= 0; got = in.read(piece)) {
                    if (Thread.interrupted()) {
                        throw new IOException("removed");
                    }
                    out.write(piece, 0, got);
                    done += got;
                    update(id, "bytes_so_far", done);
                }
            } finally {
                close(target);
            }
            end.put("total_size", done);
            end.put("status", SUCCESS);
        } catch (IOException | org.json.JSONException | RuntimeException error) {
            android.util.Log.w("kite-droid", "a download failed", error);
            end.put("status", FAILED);
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
            end.put("lastmod", System.currentTimeMillis());
            end.put("last_modified_timestamp", System.currentTimeMillis());
            synchronized (this) {
                table.update("downloads", end, "_id = " + id, null);
            }
            synchronized (running) {
                running.remove(id);
            }
            getContext().getContentResolver().notifyChange(
                    Uri.parse("content://downloads/my_downloads/" + id), null);
        }
    }

    private static void close(FileDescriptor file) {
        try {
            if (file.valid()) {
                Os.close(file);
            }
        } catch (ErrnoException error) {
            android.util.Log.w("kite-droid", "a download would not close", error);
        }
    }

    private synchronized void update(long id, String column, long value) {
        ContentValues row = new ContentValues();
        row.put(column, value);
        table.update("downloads", row, "_id = " + id, null);
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        try (Cursor found = query(uri, new String[] {"rel"}, null, null, null)) {
            if (idOf(uri) < 0 || !found.moveToFirst() || found.getString(0) == null) {
                throw new FileNotFoundException("no such download");
            }
            FileDescriptor file = door.file(Message.request("open").with("key", FOLDER)
                    .with("rel", found.getString(0)).with("mode", "r"));
            try {
                return ParcelFileDescriptor.dup(file);
            } catch (IOException error) {
                throw new FileNotFoundException("the download cannot be held: " + error.getMessage());
            } finally {
                close(file);
            }
        }
    }

    /** {@code DownloadManager.remove}: the download stops, and its file goes to the wastebasket. */
    @Override
    public int delete(Uri uri, String selection, String[] arguments) {
        int count = 0;
        try (Cursor found = query(uri, new String[] {"_id", "rel"}, selection, arguments, null)) {
            while (found.moveToNext()) {
                long id = found.getLong(0);
                synchronized (running) {
                    Thread thread = running.get(id);
                    if (thread != null) {
                        thread.interrupt();
                    }
                }
                if (found.getString(1) != null) {
                    try {
                        door.tell(Message.request("delete").with("key", FOLDER)
                                .with("rel", found.getString(1)));
                    } catch (FileNotFoundException error) {
                        android.util.Log.w("kite-droid", "a download's file stays", error);
                    }
                }
                synchronized (this) {
                    table.delete("downloads", "_id = " + id, null);
                }
                count++;
            }
        }
        return count;
    }

    @Override
    public synchronized int update(Uri uri, ContentValues values, String selection, String[] arguments) {
        return 0;
    }
}
