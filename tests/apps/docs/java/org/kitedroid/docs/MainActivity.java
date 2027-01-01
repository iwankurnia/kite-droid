package org.kitedroid.docs;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ContentResolver;
import android.content.Intent;
import android.content.UriPermission;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.Point;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.provider.OpenableColumns;
import android.util.Log;
import android.widget.Button;
import android.widget.GridLayout;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** What an app does with the Storage Access Framework. Every line of the log begins with "docs". */
public class MainActivity extends Activity {
    private static final int OPEN = 1;
    private static final int SEVERAL = 2;
    private static final int SAVE = 3;
    private static final int FOLDER = 4;
    private static final int CONTENT = 5;
    private static final int PHOTO = 6;

    private interface Job {
        void run() throws Exception;
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        GridLayout grid = new GridLayout(this);
        grid.setColumnCount(3);
        grid.setFitsSystemWindows(true);
        button(grid, "Open", () -> pick(open(), OPEN));
        button(grid, "Several", () -> pick(open().putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true), SEVERAL));
        button(grid, "Save", () -> pick(new Intent(Intent.ACTION_CREATE_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType("text/plain")
                .putExtra(Intent.EXTRA_TITLE, "note.txt"), SAVE));
        button(grid, "Folder", () -> pick(new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE), FOLDER));
        button(grid, "Content", () -> pick(Intent.createChooser(
                new Intent(Intent.ACTION_GET_CONTENT).setType("text/plain"), "With what?"), CONTENT));
        button(grid, "Photo", () -> pick(new Intent("android.provider.action.PICK_IMAGES")
                .setType("image/*")
                .putExtra("android.provider.extra.PICK_IMAGES_MAX", 3), PHOTO));
        button(grid, "Kept", this::kept);
        button(grid, "Release", this::release);
        button(grid, "Wrong", this::wrong);
        button(grid, "Link", () -> view(Uri.parse("https://example.org/kite?a=1&b=%24(x)")));
        button(grid, "Read", () -> startActivity(new Intent(Intent.ACTION_VIEW)
                .setDataAndType(Given.address("notes.txt"), "text/plain")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)));
        button(grid, "Share", () -> startActivity(Intent.createChooser(new Intent(Intent.ACTION_SEND)
                .setType("image/png")
                .putExtra(Intent.EXTRA_STREAM, Given.address("picture.png"))
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "With what?")));
        button(grid, "Later", () -> new Handler(Looper.getMainLooper())
                .postDelayed(() -> view(Uri.parse("https://example.org/later")), 7000));
        button(grid, "Twice", () -> {
            view(Uri.parse("https://example.org/first"));
            view(Uri.parse("https://example.org/second"));
        });
        setContentView(grid);
        say("ready");
    }

    private void button(GridLayout grid, String name, Job job) {
        Button button = new Button(this);
        button.setText(name);
        button.setAllCaps(false);
        button.setTextSize(20);
        button.setOnClickListener(pressed -> attempt(name, job));
        grid.addView(button);
    }

    private void view(Uri uri) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri));
            say("started " + uri.getScheme());
        } catch (ActivityNotFoundException error) {
            say("nothing opens " + uri.getScheme());
        }
    }

    private static Intent open() {
        return new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*");
    }

    private void pick(Intent intent, int number) {
        say("resolves " + (intent.resolveActivity(getPackageManager()) != null));
        startActivityForResult(intent, number);
    }

    @Override
    protected void onPause() {
        super.onPause();
        say("paused");
    }

    @Override
    protected void onStop() {
        super.onStop();
        say("stopped");
    }

    @Override
    protected void onActivityResult(int number, int code, Intent data) {
        if (code != RESULT_OK) {
            say("result " + number + " cancelled");
            return;
        }
        List<Uri> uris = new ArrayList<>();
        if (data.getData() != null) {
            uris.add(data.getData());
        }
        for (int i = 0; data.getClipData() != null && i < data.getClipData().getItemCount(); i++) {
            uris.add(data.getClipData().getItemAt(i).getUri());
        }
        say("result " + number + " got " + uris.size() + " flags " + (data.getFlags() & 0xc3));
        attempt("result " + number, () -> {
            switch (number) {
                case OPEN -> opened(uris.get(0), data.getFlags());
                case SEVERAL -> several(uris);
                case SAVE -> saved(uris.get(0), data.getFlags());
                case FOLDER -> folder(uris.get(0), data.getFlags());
                default -> content(uris.get(0), data.getFlags());
            }
        });
    }

    private void opened(Uri uri, int flags) throws Exception {
        say("address " + uri);
        say("name " + column(uri, OpenableColumns.DISPLAY_NAME) + " size " + column(uri, OpenableColumns.SIZE)
                + " type " + getContentResolver().getType(uri)
                + " document " + DocumentsContract.isDocumentUri(this, uri));
        say("read [" + read(uri) + "]");
        say("may write " + may(uri, Intent.FLAG_GRANT_WRITE_URI_PERMISSION));
        write(uri, "wa", "+more");
        say("after wa [" + read(uri) + "]");
        try (var file = getContentResolver().openFileDescriptor(uri, "rw")) {
            new java.io.FileOutputStream(file.getFileDescriptor()).write('T');
        }
        say("after rw [" + read(uri) + "]");
        write(uri, "wt", "short");
        say("after wt [" + read(uri) + "]");
        keep(uri, flags);
        thumbnail(uri);
    }

    private void thumbnail(Uri uri) throws Exception {
        int has = Integer.parseInt(column(uri, Document.COLUMN_FLAGS)) & Document.FLAG_SUPPORTS_THUMBNAIL;
        if (has == 0) {
            say("no thumbnail");
            return;
        }
        Bitmap small = DocumentsContract.getDocumentThumbnail(
                getContentResolver(), uri, new Point(64, 64), null);
        say("thumbnail " + small.getWidth() + "x" + small.getHeight());
    }

    private void several(List<Uri> uris) throws Exception {
        List<String> texts = new ArrayList<>();
        for (Uri uri : uris) {
            texts.add(read(uri));
        }
        Collections.sort(texts);
        say("several " + texts);
    }

    private void saved(Uri uri, int flags) throws Exception {
        say("address " + uri);
        say("name " + column(uri, OpenableColumns.DISPLAY_NAME));
        write(uri, "w", "saved by the app");
        say("read [" + read(uri) + "]");
        keep(uri, flags);
    }

    private void folder(Uri tree, int flags) throws Exception {
        ContentResolver resolver = getContentResolver();
        keep(tree, flags);
        String top = DocumentsContract.getTreeDocumentId(tree);
        Uri root = DocumentsContract.buildDocumentUriUsingTree(tree, top);
        say("folder " + column(root, OpenableColumns.DISPLAY_NAME) + " holds " + names(tree, top));
        Uri made = DocumentsContract.createDocument(resolver, root, "text/plain", "made");
        write(made, "w", "in the folder");
        say("made " + column(made, OpenableColumns.DISPLAY_NAME) + " [" + read(made) + "]");
        say("may write child " + may(made, Intent.FLAG_GRANT_WRITE_URI_PERMISSION));
        Uri renamed = DocumentsContract.renameDocument(resolver, made, "renamed.txt");
        say("renamed " + column(renamed, OpenableColumns.DISPLAY_NAME));
        say("deleted " + DocumentsContract.deleteDocument(resolver, renamed));
        Uri inner = DocumentsContract.createDocument(resolver, root, Document.MIME_TYPE_DIR, "inner");
        Uri deep = DocumentsContract.createDocument(resolver, inner, "text/plain", "deep.txt");
        write(deep, "w", "deep down");
        say("deep [" + read(deep) + "] child "
                + DocumentsContract.isChildDocument(resolver, root, deep));
        say("now " + names(tree, top));
    }

    private void content(Uri uri, int flags) throws Exception {
        say("read [" + read(uri) + "]");
        keep(uri, flags);
    }

    /** As apps do: whatever was offered is kept. */
    private void keep(Uri uri, int flags) {
        try {
            getContentResolver().takePersistableUriPermission(uri,
                    flags & (Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION));
            say("persisted " + getContentResolver().getPersistedUriPermissions().size());
        } catch (SecurityException refused) {
            say("not persisted");
        }
    }

    private void kept() throws Exception {
        List<UriPermission> all = getContentResolver().getPersistedUriPermissions();
        say("kept " + all.size());
        for (UriPermission one : all) {
            Uri uri = one.getUri();
            if (DocumentsContract.isTreeUri(uri)) {
                say("kept folder holds " + names(uri, DocumentsContract.getTreeDocumentId(uri)));
            } else {
                say("kept file [" + read(uri) + "] write " + one.isWritePermission());
            }
        }
    }

    private void release() {
        for (UriPermission one : getContentResolver().getPersistedUriPermissions()) {
            getContentResolver().releasePersistableUriPermission(one.getUri(),
                    Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        }
        say("released, kept " + getContentResolver().getPersistedUriPermissions().size());
    }

    private void wrong() {
        Uri made = DocumentsContract.buildDocumentUri("org.kitedroid.files",
                "0123456789abcdef0123456789abcdef");
        try (InputStream in = getContentResolver().openInputStream(made)) {
            say("wrong: opened " + in.available());
        } catch (IOException | RuntimeException error) {
            say("wrong: " + error.getClass().getSimpleName() + " " + error.getMessage());
        }
        say("wrong: may read " + may(made, Intent.FLAG_GRANT_READ_URI_PERMISSION));
        try {
            getContentResolver().takePersistableUriPermission(made, Intent.FLAG_GRANT_READ_URI_PERMISSION);
            say("wrong: persisted");
        } catch (SecurityException refused) {
            say("wrong: not persisted");
        }
    }

    private boolean may(Uri uri, int mode) {
        return checkCallingOrSelfUriPermission(uri, mode) == PackageManager.PERMISSION_GRANTED;
    }

    private String names(Uri tree, String id) {
        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, id);
        List<String> names = new ArrayList<>();
        try (Cursor found = getContentResolver().query(
                children, new String[] {Document.COLUMN_DISPLAY_NAME}, null, null, null)) {
            while (found != null && found.moveToNext()) {
                names.add(found.getString(0));
            }
        }
        Collections.sort(names);
        return names.toString();
    }

    private String column(Uri uri, String name) {
        try (Cursor found = getContentResolver().query(uri, new String[] {name}, null, null, null)) {
            return found != null && found.moveToFirst() ? found.getString(0) : null;
        }
    }

    private String read(Uri uri) throws IOException {
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    private void write(Uri uri, String mode, String text) throws IOException {
        try (OutputStream out = getContentResolver().openOutputStream(uri, mode)) {
            out.write(text.getBytes(StandardCharsets.UTF_8));
        }
    }

    private void attempt(String what, Job job) {
        try {
            job.run();
            say(what + " done");
        } catch (Exception error) {
            Log.e("docs", "failed", error);
            say(what + " failed: " + error);
        }
    }

    private static void say(String line) {
        Log.i("docs", line);
    }
}
