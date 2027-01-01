package org.kitedroid.docs;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/** Two files of the app's own, which it opens elsewhere and shares. */
public class Given extends ContentProvider {
    static Uri address(String name) {
        return Uri.parse("content://org.kitedroid.docs.given/" + name);
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public String getType(Uri uri) {
        return uri.getLastPathSegment().endsWith(".png") ? "image/png" : "text/plain";
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        File file = new File(getContext().getFilesDir(), uri.getLastPathSegment());
        try (OutputStream out = new FileOutputStream(file)) {
            if (getType(uri).equals("image/png")) {
                Bitmap picture = Bitmap.createBitmap(60, 40, Bitmap.Config.ARGB_8888);
                picture.eraseColor(0xff3366cc);
                picture.compress(Bitmap.CompressFormat.PNG, 100, out);
            } else {
                out.write("notes of the app".getBytes(StandardCharsets.UTF_8));
            }
        } catch (IOException error) {
            throw new FileNotFoundException(error.getMessage());
        }
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] columns, String where, String[] of, String order) {
        MatrixCursor cursor = new MatrixCursor(new String[] {OpenableColumns.DISPLAY_NAME});
        cursor.addRow(new Object[] {uri.getLastPathSegment()});
        return cursor;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException();
    }

    @Override
    public int delete(Uri uri, String where, String[] of) {
        throw new UnsupportedOperationException();
    }

    @Override
    public int update(Uri uri, ContentValues values, String where, String[] of) {
        throw new UnsupportedOperationException();
    }
}
