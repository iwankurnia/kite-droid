package org.kitedroid.files;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteQueryBuilder;
import android.net.Uri;
import android.os.Bundle;
import android.os.CancellationSignal;

/**
 * A provider whose rows are a table in the app's own memory. An app may write SQL into its questions; it runs
 * here, on a table that holds only what the app may see, and never reaches the desktop's side.
 */
abstract class Shelf extends ContentProvider {
    /** Where a question goes: a table, and what narrows it before the app's own words do. */
    record Part(String table, String where, String group) {}

    abstract Part part(Uri uri);

    /** The table, filled; never null. */
    abstract SQLiteDatabase rows();

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] arguments, String order) {
        return select(uri, projection, selection, arguments, order, null);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, Bundle asked, CancellationSignal signal) {
        Bundle bundle = asked == null ? Bundle.EMPTY : asked;
        String order = bundle.getString("android:query-arg-sql-sort-order");
        String[] columns = bundle.getStringArray("android:query-arg-sort-columns");
        if (order == null && columns != null && columns.length > 0) {
            boolean down = bundle.getInt("android:query-arg-sort-direction") == 1;
            order = String.join(", ", columns) + (down ? " DESC" : " ASC");
        }
        String limit = bundle.getString("android:query-arg-sql-limit");
        int most = bundle.getInt("android:query-arg-limit", -1);
        if (limit == null && most >= 0) {
            limit = bundle.getInt("android:query-arg-offset", 0) + ", " + most;
        }
        if (limit == null) {
            limit = uri.getQueryParameter("limit");
        }
        return select(uri, projection, bundle.getString("android:query-arg-sql-selection"),
                bundle.getStringArray("android:query-arg-sql-selection-args"), order, limit);
    }

    private Cursor select(Uri uri, String[] projection, String selection, String[] arguments, String order,
            String limit) {
        Part part = part(uri);
        SQLiteQueryBuilder builder = new SQLiteQueryBuilder();
        builder.setTables(part.table());
        builder.setDistinct(uri.getQueryParameter("distinct") != null);
        if (part.where() != null) {
            builder.appendWhere(part.where());
        }
        Cursor found = builder.query(rows(), projection, selection, arguments, part.group(), null, order,
                limit);
        found.setNotificationUri(getContext().getContentResolver(), uri);
        return found;
    }

    /** The number at the end of a row's address, or -1 for the address of a whole collection. */
    static long idOf(Uri uri) {
        String last = uri.getLastPathSegment();
        if (last == null || last.isEmpty() || !last.chars().allMatch(Character::isDigit)
                || last.length() > 18) {
            return -1;
        }
        return Long.parseLong(last);
    }

    static SQLiteDatabase table(String name, String[] numbers, String[] texts) {
        SQLiteDatabase database = SQLiteDatabase.create(null);
        StringBuilder columns = new StringBuilder("_id INTEGER PRIMARY KEY");
        for (String column : numbers) {
            columns.append(", ").append(column).append(" INTEGER");
        }
        for (String column : texts) {
            columns.append(", ").append(column).append(" TEXT COLLATE NOCASE");
        }
        database.execSQL("CREATE TABLE " + name + " (" + columns + ")");
        return database;
    }

    static void put(SQLiteDatabase database, String name, ContentValues row) {
        database.insertWithOnConflict(name, null, row, SQLiteDatabase.CONFLICT_REPLACE);
    }
}
