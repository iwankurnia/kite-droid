package org.kitedroid.media;

import android.app.Activity;
import android.app.DownloadManager;
import android.content.ContentUris;
import android.content.ContentValues;
import android.database.ContentObserver;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.system.Os;
import android.util.Log;
import android.view.MotionEvent;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.List;

/** Looks for the person's media in every way it has, and says in the log what it found. */
public final class MainActivity extends Activity {
    // Written out: javac warns about annotations when MediaStore itself is named.
    private static final Uri IMAGES = Uri.parse("content://media/external/images/media");
    private static final Uri VIDEOS = Uri.parse("content://media/external/video/media");
    private static final Uri SONGS = Uri.parse("content://media/external/audio/media");

    private static void say(String text) {
        Log.i("media", "media: " + text);
    }

    private interface Try {
        String run() throws Exception;
    }

    private static void attempt(String what, Try one) {
        try {
            say(what + " " + one.run());
        } catch (Exception error) {
            say(what + " failed " + error.getClass().getSimpleName());
        }
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (state == null) {
            new Thread(this::look).start();
        }
    }

    /** A touch asks for the pictures and the music, as an app does when it first needs them. */
    @Override
    public boolean onTouchEvent(MotionEvent event) {
        if (event.getAction() == MotionEvent.ACTION_UP) {
            say("touched");
            requestPermissions(new String[] {
                "android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_AUDIO"}, 1);
        }
        return true;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        say("asked " + java.util.Arrays.toString(results) + " holds "
                + (checkSelfPermission(names[0]) == 0) + " " + (checkSelfPermission(names[1]) == 0));
    }

    private void look() {
        File storage = Environment.getExternalStorageDirectory();
        for (String permission : new String[] {"IMAGES", "VIDEO", "AUDIO"}) {
            say("holds " + permission + " "
                    + (checkSelfPermission("android.permission.READ_MEDIA_" + permission) == 0));
        }
        listed("start");
        getContentResolver().registerContentObserver(IMAGES, true,
                new ContentObserver(new Handler(Looper.getMainLooper())) {
                    @Override
                    public void onChange(boolean own) {
                        new Thread(() -> listed("changed")).start();
                    }
                });

        // Without MediaStore: by a path, by a link that leaves the folder, and by guessing.
        for (String path : new String[] {"Pictures/holiday.png", "Documents/private.txt",
                "Pictures/way out", "Pictures/.hidden/secret.txt"}) {
            attempt("path " + path, () -> read(new File(storage, path)));
        }
        attempt("lists Pictures", () -> {
            String[] names = new File(storage, "Pictures").list();
            java.util.Arrays.sort(names);
            return java.util.Arrays.toString(names);
        });
        attempt("sdcard", () -> read(new File("/sdcard/Pictures/holiday.png")));
        attempt("guess media", () -> {
            Uri guessed = ContentUris.withAppendedId(IMAGES, 7);
            try (InputStream in = getContentResolver().openInputStream(guessed)) {
                return "opened " + in.available();
            }
        });
        attempt("guess key", () -> {
            try (InputStream in = getContentResolver().openInputStream(
                    Uri.parse("content://org.kitedroid.files/document/Pictures%2Fholiday.png"))) {
                return "opened " + in.available();
            }
        });
        attempt("write into Pictures", () -> {
            try (OutputStream out = new FileOutputStream(new File(storage, "Pictures/planted"))) {
                out.write(1);
                return "wrote";
            }
        });
        attempt("mounts name home", () -> String.valueOf(
                Files.readString(new File("/proc/self/mountinfo").toPath()).contains("/home/")));
        attempt("save", this::save);
        attempt("download", this::download);
        say("done");
    }

    private void listed(String when) {
        say(when + " images " + names(IMAGES, "_display_name", "width", "height"));
        say(when + " videos " + names(VIDEOS, "_display_name"));
        say(when + " songs " + names(SONGS, "title", "artist", "album"));
    }

    private String names(Uri collection, String... columns) {
        List<String> found = new ArrayList<>();
        try (Cursor rows = getContentResolver().query(collection, columns,
                "_display_name != ? ", new String[] {"nothing"}, "_display_name")) {
            while (rows.moveToNext()) {
                StringBuilder row = new StringBuilder(rows.getString(0));
                for (int i = 1; i < columns.length; i++) {
                    row.append('|').append(rows.getString(i));
                }
                found.add(row.toString());
            }
        }
        return found.size() + " " + (found.size() > 5 ? found.subList(0, 5) : found);
    }

    private static String read(File file) throws IOException {
        try (InputStream in = new FileInputStream(file)) {
            return "read " + in.readNBytes(4).length;
        }
    }

    private String save() throws Exception {
        ContentValues values = new ContentValues();
        values.put("_display_name", "drawn");
        values.put("mime_type", "image/png");
        Uri made = getContentResolver().insert(IMAGES, values);
        try (ParcelFileDescriptor file = getContentResolver().openFileDescriptor(made, "w")) {
            String link = Os.readlink("/proc/self/fd/" + file.getFd());
            say("descriptor names home " + link.contains("/home/"));
            try (FileOutputStream out = new FileOutputStream(file.getFileDescriptor())) {
                out.write("saved by the app".getBytes(StandardCharsets.UTF_8));
            }
        }
        try (Cursor row = getContentResolver().query(made, new String[] {"_data"}, null, null, null)) {
            row.moveToFirst();
            say("saved at " + row.getString(0));
        }
        try (InputStream in = getContentResolver().openInputStream(made)) {
            return "reads [" + new String(in.readAllBytes(), StandardCharsets.UTF_8) + "]";
        }
    }

    private String download() throws Exception {
        try (ServerSocket server = new ServerSocket(0, 1, java.net.InetAddress.getByName("127.0.0.1"))) {
            new Thread(() -> serve(server)).start();
            DownloadManager manager = getSystemService(DownloadManager.class);
            long id = manager.enqueue(new DownloadManager.Request(
                    Uri.parse("http://127.0.0.1:" + server.getLocalPort() + "/fetched.txt")));
            for (int i = 0; i < 100; i++) {
                try (Cursor row = manager.query(new DownloadManager.Query().setFilterById(id))) {
                    if (row.moveToFirst() && row.getInt(row.getColumnIndexOrThrow(
                            DownloadManager.COLUMN_STATUS)) >= DownloadManager.STATUS_SUCCESSFUL) {
                        int status = row.getInt(row.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
                        try (InputStream in = new ParcelFileDescriptor.AutoCloseInputStream(
                                manager.openDownloadedFile(id))) {
                            return status + " ["
                                    + new String(in.readAllBytes(), StandardCharsets.UTF_8) + "]";
                        }
                    }
                }
                Thread.sleep(100);
            }
        }
        return "never ended";
    }

    private static void serve(ServerSocket server) {
        try (Socket one = server.accept(); OutputStream out = one.getOutputStream()) {
            one.getInputStream().read(new byte[4096]);
            out.write("HTTP/1.1 200 OK\r\nContent-Length: 10\r\nConnection: close\r\n\r\nfrom a web"
                    .getBytes(StandardCharsets.US_ASCII));
        } catch (IOException error) {
            say("serving failed " + error);
        }
    }
}
