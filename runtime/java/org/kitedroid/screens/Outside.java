package org.kitedroid.screens;

import android.app.ActivityThread;
import android.content.ClipData;
import android.content.ContentResolver;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.Settings;
import android.provider.OpenableColumns;
import android.util.Log;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.function.BiConsumer;
import java.util.function.Consumer;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Message;

/**
 * What an app opens or shares with the world outside it, and what comes in from there. What goes out is
 * judged by the desktop's side (docs/PROTOCOL.md, `open-uri`, `open-file` and `share`); nothing here
 * protects anybody.
 */
public final class Outside {
    private static final String TAG = "kite-droid";
    private static final Set<String> SCHEMES = Set.of("http", "https", "mailto", "tel", "geo");
    private static final int TEXT_AT_MOST = 12_000;
    private static final int SUBJECT_AT_MOST = 500;
    private static final int FILES_AT_MOST = 16;

    private final BiConsumer<Message, Consumer<JSONObject>> ask;

    /** {@code ask} sends a request and gives its answer, or null for none. */
    public Outside(BiConsumer<Message, Consumer<JSONObject>> ask) {
        this.ask = ask;
    }

    /** The package that stands for the desktop where an app asks who would answer. */
    public static final String PACKAGE = "org.kitedroid.outside";

    /** Whether such an intent would go out, for an app that asks before it offers a button. */
    public static boolean would(Intent asked, String ownPackage) {
        String action = asked.getAction();
        if (action == null || asked.getComponent() != null) {
            return false;
        }
        Uri data = asked.getData();
        String scheme = data == null || data.getScheme() == null
                ? null
                : data.getScheme().toLowerCase(java.util.Locale.ROOT);
        return switch (action) {
            case Intent.ACTION_VIEW, Intent.ACTION_SENDTO, Intent.ACTION_DIAL ->
                    scheme != null && SCHEMES.contains(scheme);
            case Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE -> true;
            case Settings.ACTION_APPLICATION_DETAILS_SETTINGS -> ownSettings(data, ownPackage);
            default -> false;
        };
    }

    /** The settings of the app that asks, and of no other. */
    private static boolean ownSettings(Uri data, String ownPackage) {
        return data != null && "package".equals(data.getScheme())
                && ownPackage.equals(data.getSchemeSpecificPart());
    }

    /** Whether this is one that goes out, which is then on its way. */
    public boolean takes(Intent asked, String ownPackage) {
        Intent wanted = Intent.ACTION_CHOOSER.equals(asked.getAction())
                ? asked.getParcelableExtra(Intent.EXTRA_INTENT, Intent.class)
                : asked;
        // An app that asked who would answer may then name the desktop's stand-in.
        String named = wanted == null ? null
                : wanted.getComponent() != null
                        ? wanted.getComponent().getPackageName()
                        : wanted.getPackage();
        if (wanted == null || named != null && !named.equals(PACKAGE) || wanted.getAction() == null) {
            return false;
        }
        Uri data = wanted.getData();
        String scheme = data == null ? null : data.getScheme();
        switch (wanted.getAction()) {
            case Intent.ACTION_VIEW, Intent.ACTION_SENDTO, Intent.ACTION_DIAL -> {
                if (scheme != null && SCHEMES.contains(scheme.toLowerCase(java.util.Locale.ROOT))) {
                    send(Message.request("open-uri").with("uri", data.toString()));
                    return true;
                }
                if (ContentResolver.SCHEME_CONTENT.equals(scheme)) {
                    // Reading the app's file can take long.
                    new Thread(() -> openFile(data), "outside").start();
                    return true;
                }
                return false;
            }
            case Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE -> {
                new Thread(() -> share(wanted), "outside").start();
                return true;
            }
            case Settings.ACTION_APPLICATION_DETAILS_SETTINGS -> {
                if (!ownSettings(data, ownPackage)) {
                    return false;
                }
                // The desktop opens its window for the app that this connection is, after a press alone.
                send(Message.request("open-settings"));
                return true;
            }
            default -> {
                return false;
            }
        }
    }

    private void openFile(Uri uri) {
        try (ParcelFileDescriptor file = open(uri)) {
            Message request = Message.request("open-file")
                    .with("name", nameOf(uri))
                    .with("mime", typeOf(uri));
            send(request.carrying(file.getFileDescriptor()));
        } catch (IOException | RuntimeException error) {
            Log.w(TAG, "the file to open cannot be read", error);
        }
    }

    private void share(Intent intent) {
        CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        List<ParcelFileDescriptor> open = new ArrayList<>();
        JSONArray files = new JSONArray();
        try {
            for (Uri uri : streams(intent)) {
                // An address of the app's own file: it hands out no other.
                if (open.size() < FILES_AT_MOST && ContentResolver.SCHEME_CONTENT.equals(uri.getScheme())) {
                    open.add(open(uri));
                    files.put(new JSONObject().put("name", nameOf(uri)).put("mime", typeOf(uri)));
                }
            }
            String words = text == null ? "" : text.toString();
            send(Message.request("share")
                    .with("text", cut(words, TEXT_AT_MOST))
                    .with("subject", cut(subject, SUBJECT_AT_MOST))
                    .with("files", files)
                    .carrying(open.stream().map(ParcelFileDescriptor::getFileDescriptor)
                            .toArray(java.io.FileDescriptor[]::new)));
        } catch (IOException | JSONException | RuntimeException error) {
            Log.w(TAG, "what is to be shared cannot be read", error);
        } finally {
            for (ParcelFileDescriptor file : open) {
                try {
                    file.close();
                } catch (IOException error) {
                    Log.w(TAG, "a shared file would not close", error);
                }
            }
        }
    }

    private static String cut(String text, int most) {
        return text == null ? "" : text.substring(0, Math.min(text.length(), most));
    }

    private static List<Uri> streams(Intent intent) {
        List<Uri> found = new ArrayList<>();
        if (Intent.ACTION_SEND_MULTIPLE.equals(intent.getAction())) {
            List<Uri> all = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri.class);
            if (all != null) {
                found.addAll(all);
            }
        } else {
            Uri one = intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class);
            if (one != null) {
                found.add(one);
            }
        }
        ClipData clip = intent.getClipData();
        for (int i = 0; found.isEmpty() && clip != null && i < clip.getItemCount(); i++) {
            if (clip.getItemAt(i).getUri() != null) {
                found.add(clip.getItemAt(i).getUri());
            }
        }
        found.removeIf(uri -> uri == null);
        return found;
    }

    private static ContentResolver resolver() {
        return ActivityThread.currentApplication().getContentResolver();
    }

    private static ParcelFileDescriptor open(Uri uri) throws FileNotFoundException {
        ParcelFileDescriptor file = resolver().openFileDescriptor(uri, "r");
        if (file == null) {
            throw new FileNotFoundException("the app's provider gives nothing for " + uri);
        }
        return file;
    }

    /** What a provider calls the file behind this address. */
    public static String nameOf(Uri uri) {
        try (Cursor cursor = resolver().query(uri, new String[] {OpenableColumns.DISPLAY_NAME},
                null, null, null)) {
            if (cursor != null && cursor.moveToFirst() && cursor.getString(0) != null) {
                return cursor.getString(0);
            }
        }
        String last = uri.getLastPathSegment();
        return last == null ? "" : last;
    }

    public static String typeOf(Uri uri) {
        String type = resolver().getType(uri);
        return type == null ? "" : type;
    }

    private void send(Message request) {
        ask.accept(request, answer -> {
            if (answer == null || !answer.optBoolean("ok")) {
                Log.w(TAG, "not done outside: " + (answer == null ? "no answer" : answer.optString("why")));
            }
        });
    }

    /**
     * The intent for an `open` event: {@code uris} are the documents that its files are to the app, and
     * {@code types} their types.
     */
    public static Intent received(JSONObject about, List<Uri> uris, List<String> types) {
        String type = types.size() == 1 ? types.get(0) : "*/*";
        if (about.optBoolean("send")) {
            String text = about.optString("text");
            Intent intent = new Intent(uris.size() > 1 ? Intent.ACTION_SEND_MULTIPLE : Intent.ACTION_SEND)
                    .setType(uris.isEmpty() ? "text/plain" : type)
                    .addCategory(Intent.CATEGORY_DEFAULT);
            if (!text.isEmpty()) {
                intent.putExtra(Intent.EXTRA_TEXT, text);
            }
            if (!about.optString("subject").isEmpty()) {
                intent.putExtra(Intent.EXTRA_SUBJECT, about.optString("subject"));
            }
            if (uris.size() > 1) {
                intent.putParcelableArrayListExtra(Intent.EXTRA_STREAM, new ArrayList<>(uris));
            } else if (uris.size() == 1) {
                intent.putExtra(Intent.EXTRA_STREAM, uris.get(0));
            }
            return intent;
        }
        if (!uris.isEmpty()) {
            return new Intent(Intent.ACTION_VIEW).setDataAndType(uris.get(0), type);
        }
        String link = about.optString("uri");
        return link.isEmpty()
                ? null
                : new Intent(Intent.ACTION_VIEW, Uri.parse(link)).addCategory(Intent.CATEGORY_BROWSABLE);
    }
}
