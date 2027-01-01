package org.kitedroid.files;

import android.content.ContentUris;
import android.content.ContentValues;
import android.content.pm.ApplicationInfo;
import android.content.pm.ProviderInfo;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.net.Uri;
import android.os.Bundle;
import android.os.ParcelFileDescriptor;
import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;
import android.webkit.MimeTypeMap;
import java.io.File;
import java.io.FileDescriptor;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/**
 * Android's MediaStore, from the desktop side's index of the folders the app may see. A file of the person's
 * is opened by its place in the box, where the kernel holds it to reading only; one the app saved itself,
 * through the desktop's side.
 */
public final class MediaShelf extends Shelf {
    public static final String AUTHORITY = "media";
    static final String STORAGE = "/data/media/0/";
    private static final String VOLUME = "external_primary";
    private static final int IMAGE = 1;
    private static final int AUDIO = 2;
    private static final int VIDEO = 3;
    private static final String[] NUMBERS = {
        "_size", "date_added", "date_modified", "datetaken", "width", "height", "orientation", "duration",
        "bucket_id", "is_pending", "is_trashed", "is_favorite", "is_download", "is_music", "is_ringtone",
        "is_alarm", "is_notification", "is_podcast", "is_audiobook", "is_recording", "media_type",
        "generation_added", "generation_modified", "date_expires", "is_drm", "artist_id", "album_id", "track",
        "year", "genre_id", "bookmark", "disc_number", "cd_track_number", "compilation"
    };
    private static final String[] TEXTS = {
        "_data", "_display_name", "mime_type", "title", "relative_path", "bucket_display_name", "volume_name",
        "owner_package_name", "description", "artist", "album", "album_artist", "composer", "genre",
        "resolution", "document_id", "author", "writer", "root", "rel", "title_key", "artist_key", "album_key"
    };

    private final Door door;
    /** Rows of files the app has made and the index has not told of yet. Guarded by this. */
    private final Map<Long, ContentValues> made = new HashMap<>();
    /** Guarded by this; null where it has to be asked for again. */
    private SQLiteDatabase table;

    MediaShelf(Door door) {
        this.door = door;
    }

    static ProviderInfo info(ApplicationInfo app, String authority, Class<?> type) {
        ProviderInfo info = new ProviderInfo();
        info.authority = authority;
        info.name = type.getName();
        info.packageName = app.packageName;
        info.processName = app.processName;
        info.applicationInfo = app;
        info.enabled = true;
        // Nobody but this app is in the box.
        info.exported = false;
        info.grantUriPermissions = true;
        return info;
    }

    /** The desktop's side has seen a change. */
    synchronized void changed() {
        table = null;
    }

    /** As door/media.py numbers a file. */
    static long number(String root, String rel) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256")
                    .digest((root + "\0" + rel).getBytes(StandardCharsets.UTF_8));
            long number = 0;
            for (int i = 0; i < 6; i++) {
                number = number << 8 | (hash[i] & 0xff);
            }
            return number;
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException("no SHA-256", error);
        }
    }

    @Override
    synchronized SQLiteDatabase rows() {
        if (table != null) {
            return table;
        }
        SQLiteDatabase fresh = table("files", NUMBERS, TEXTS);
        fresh.beginTransaction();
        try {
            int from = 0;
            do {
                JSONObject answer = door.tell(Message.request("media").with("from", from));
                JSONArray files = answer.optJSONArray("files");
                for (int i = 0; files != null && i < files.length(); i++) {
                    JSONObject file = files.optJSONObject(i);
                    made.remove(file.optLong("id"));
                    put(fresh, "files", row(file));
                }
                int next = answer.optInt("next", 0);
                from = next > from ? next : 0;
            } while (from > 0);
        } catch (FileNotFoundException error) {
            android.util.Log.w("kite-droid", "the media cannot be listed", error);
        }
        made.values().forEach(row -> put(fresh, "files", row));
        fresh.setTransactionSuccessful();
        fresh.endTransaction();
        table = fresh;
        return fresh;
    }

    private static ContentValues row(JSONObject file) {
        String root = file.optString("root");
        String rel = file.optString("rel");
        String at = file.optString("at");
        String name = file.optString("name");
        String mime = file.optString("mime");
        long time = file.optLong("time");
        String parent = at.substring(0, Math.max(0, at.lastIndexOf('/')));
        String bucket = parent.substring(parent.lastIndexOf('/') + 1);
        int dot = name.lastIndexOf('.');
        int type = mime.startsWith("image/") ? IMAGE
                : mime.startsWith("video/") ? VIDEO : mime.startsWith("audio/") ? AUDIO : 0;

        ContentValues row = new ContentValues();
        row.put("_id", file.optLong("id"));
        row.put("root", root);
        row.put("rel", rel);
        row.put("_data", STORAGE + at);
        row.put("_display_name", name);
        row.put("mime_type", mime);
        row.put("title", file.has("title") ? file.optString("title")
                : dot > 0 ? name.substring(0, dot) : name);
        row.put("title_key", row.getAsString("title"));
        row.put("relative_path", parent + "/");
        row.put("bucket_display_name", bucket);
        row.put("bucket_id", (STORAGE + parent).toLowerCase(java.util.Locale.ROOT).hashCode());
        row.put("volume_name", VOLUME);
        row.put("_size", file.optLong("size"));
        row.put("date_added", time / 1000);
        row.put("date_modified", time / 1000);
        row.put("datetaken", time);
        row.put("media_type", type);
        row.put("generation_added", time / 1000);
        row.put("generation_modified", time / 1000);
        if (file.has("w")) {
            row.put("width", file.optInt("w"));
            row.put("height", file.optInt("h"));
            row.put("resolution", file.optInt("w") + "\u00d7" + file.optInt("h"));
        }
        if (file.has("duration")) {
            row.put("duration", file.optLong("duration"));
        }
        if (type == AUDIO) {
            String artist = file.optString("artist", "<unknown>");
            String album = file.optString("album", bucket);
            row.put("artist", artist);
            row.put("artist_key", artist);
            row.put("artist_id", number("artist", artist));
            row.put("album", album);
            row.put("album_key", album);
            row.put("album_id", number("album", album + "\0" + parent));
            row.put("track", file.optInt("track"));
            if (file.has("year")) {
                row.put("year", file.optInt("year"));
            }
        }
        for (String flag : new String[] {"is_pending", "is_trashed", "is_favorite", "is_drm", "is_ringtone",
                "is_alarm", "is_notification", "is_podcast", "is_audiobook", "is_recording"}) {
            row.put(flag, 0);
        }
        row.put("is_music", type == AUDIO ? 1 : 0);
        row.put("is_download", at.startsWith("Download/") ? 1 : 0);
        return row;
    }

    @Override
    Part part(Uri uri) {
        List<String> path = uri.getPathSegments();
        String kind = path.size() > 1 ? path.get(1) : "file";
        String thing = path.size() > 2 ? path.get(2) : "";
        long id = idOf(uri);
        String one = id < 0 ? null : "_id = " + id;
        return switch (kind) {
            case "images" -> thing.equals("thumbnails") ? nothing() : media(IMAGE, one);
            case "video" -> thing.equals("thumbnails") ? nothing() : media(VIDEO, one);
            case "audio" -> switch (thing) {
                case "albums" -> new Part("(SELECT album_id AS _id, album_id, album, album_key, artist,"
                        + " artist_id, artist_key, MIN(year) AS minyear, MAX(year) AS maxyear,"
                        + " MIN(year) AS first_year, MAX(year) AS last_year, COUNT(*) AS numsongs,"
                        + " COUNT(*) AS numsongs_by_artist"
                        + " FROM files WHERE media_type = 2 GROUP BY album_id)",
                        one, null);
                case "artists" -> new Part("(SELECT artist_id AS _id, artist_id, artist, artist_key,"
                        + " COUNT(DISTINCT album_id) AS number_of_albums, COUNT(*) AS number_of_tracks"
                        + " FROM files WHERE media_type = 2 GROUP BY artist_id)", one, null);
                case "media" -> media(AUDIO, one);
                default -> nothing();
            };
            case "downloads" -> new Part("files", both("is_download = 1", one), null);
            default -> new Part("files", one, null);
        };
    }

    /** What there is none of: playlists, genres and small pictures made beforehand. */
    private static Part nothing() {
        return new Part("(SELECT *, _id AS audio_id, title AS name, _id AS image_id FROM files WHERE 0)",
                null, null);
    }

    private static Part media(int type, String one) {
        return new Part("files", both("media_type = " + type, one), null);
    }

    private static String both(String first, String second) {
        return second == null ? first : first + " AND " + second;
    }

    @Override
    public String getType(Uri uri) {
        try (Cursor found = query(uri, new String[] {"mime_type"}, null, null, null)) {
            return idOf(uri) >= 0 && found.moveToFirst() ? found.getString(0) : null;
        }
    }

    /** The one row of this address: its root, its path there, and its place in the box. */
    private String[] one(Uri uri) throws FileNotFoundException {
        if (idOf(uri) >= 0) {
            try (Cursor found = query(uri, new String[] {"root", "rel", "_data"}, null, null, null)) {
                if (found.moveToFirst()) {
                    return new String[] {found.getString(0), found.getString(1), found.getString(2)};
                }
            }
        }
        throw new FileNotFoundException("no such media");
    }

    private static Message ask(String what, String[] row) {
        return Message.request(what).with("key", row[0]).with("rel", row[1]);
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        String[] row = one(uri);
        // The app's own go through the desktop's side: its folder may be new, or shown for reading only.
        if (!row[0].startsWith("own.")) {
            return ParcelFileDescriptor.open(new File(row[2]), ParcelFileDescriptor.parseMode(mode));
        }
        FileDescriptor opened = door.file(ask("open", row).with("mode", mode));
        try {
            ParcelFileDescriptor held = ParcelFileDescriptor.dup(opened);
            Os.close(opened);
            return held;
        } catch (IOException | ErrnoException error) {
            throw new FileNotFoundException("the file cannot be held: " + error.getMessage());
        }
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        List<String> path = uri.getPathSegments();
        String kind = path.size() > 1 ? path.get(1) : "file";
        String root = "own." + switch (kind) {
            case "images" -> "Pictures";
            case "video" -> "Videos";
            case "audio" -> "Music";
            case "downloads" -> "Downloads";
            default -> throw new IllegalArgumentException("nothing can be added at " + uri);
        };
        String data = values.getAsString("_data");
        if (data != null) {
            // The old way: a file the app has written itself and now only announces.
            changed();
            try (Cursor found = rows().query("files", new String[] {"_id"}, "_data = ?",
                    new String[] {data.replaceFirst("^/(sdcard|storage/emulated/0)/", STORAGE)},
                    null, null, null)) {
                return found.moveToFirst() ? ContentUris.withAppendedId(uri, found.getLong(0)) : null;
            }
        }
        String mime = values.getAsString("mime_type");
        String name = values.getAsString("_display_name");
        if (name == null) {
            name = values.getAsString("title") == null ? "Untitled" : values.getAsString("title");
        }
        String ending = mime == null ? null : MimeTypeMap.getSingleton().getExtensionFromMimeType(mime);
        if (ending != null && name.lastIndexOf('.') <= 0) {
            name = name + "." + ending;
        }
        try {
            JSONObject file = door.tell(Message.request("make").with("key", root).with("rel", "")
                    .with("name", name.replace('/', '_')).with("dir", false)).optJSONObject("file");
            if (file == null) {
                return null;
            }
            long id = number(root, file.optString("rel"));
            file.put("id", id);
            file.put("root", root);
            ContentValues row = row(file);
            synchronized (this) {
                made.put(id, row);
                if (table != null) {
                    put(table, "files", row);
                }
            }
            return ContentUris.withAppendedId(uri, id);
        } catch (FileNotFoundException | org.json.JSONException error) {
            android.util.Log.w("kite-droid", "cannot save " + name, error);
            return null;
        }
    }

    @Override
    public int delete(Uri uri, String selection, String[] arguments) {
        int count = 0;
        try (Cursor found = query(uri, new String[] {"_id", "root", "rel", "_data"}, selection, arguments,
                null)) {
            while (found.moveToNext()) {
                String[] row = {found.getString(1), found.getString(2), found.getString(3)};
                if (row[0].startsWith("own.")) {
                    door.tell(ask("delete", row));
                } else {
                    remove(row[2]);
                }
                synchronized (this) {
                    made.remove(found.getLong(0));
                }
                count++;
            }
        } catch (FileNotFoundException error) {
            android.util.Log.w("kite-droid", "not deleted", error);
        }
        changed();
        return count;
    }

    /** A file of the person's own, which only an app with all files access may take away. */
    private static void remove(String path) {
        try {
            Os.remove(path);
        } catch (ErrnoException error) {
            if (error.errno != OsConstants.ENOENT) {
                throw new SecurityException("the folder is shown for reading only", error);
            }
        }
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] arguments) {
        String name = values == null ? null : values.getAsString("_display_name");
        if (name != null && idOf(uri) >= 0) {
            try {
                String[] row = one(uri);
                if (row[0].startsWith("own.")) {
                    door.tell(ask("rename", row).with("name", name.replace('/', '_')));
                } else {
                    File from = new File(row[2]);
                    File to = new File(from.getParentFile(), name.replace('/', '_'));
                    if (to.exists() || !from.renameTo(to)) {
                        throw new SecurityException("the file cannot be renamed there");
                    }
                }
                changed();
            } catch (FileNotFoundException error) {
                android.util.Log.w("kite-droid", "not renamed", error);
                return 0;
            }
        }
        // The marks a phone keeps (favourite, pending and so on) are not kept here.
        return 1;
    }

    @Override
    public Bundle call(String method, String argument, Bundle extras) {
        Bundle answer = new Bundle();
        if ("get_version".equals(method)) {
            answer.putString("android.intent.extra.TEXT", "1");
        } else if ("get_generation".equals(method)) {
            answer.putLong("android.intent.extra.INDEX", System.currentTimeMillis() / 1000);
        }
        return answer;
    }
}
