package org.kitedroid.files;

import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ContentResolver;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.os.PersistableBundle;
import android.provider.DocumentsContract;
import android.system.ErrnoException;
import android.system.Os;
import android.text.Html;
import android.util.Log;
import java.io.FileDescriptor;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import org.kitedroid.link.Message;
import org.kitedroid.screens.Outside;

/**
 * Clips between the app and the desktop. The app's own clip stays here as it set it; the desktop gets the
 * text, rich text and files of it. Whether anything is read or written, the desktop's side decides.
 */
public final class Clips {
    private static final String TAG = "kite-droid";
    private static final int FILES_AT_MOST = 15;
    /** What the desktop's side takes of one text. */
    private static final int WORDS_AT_MOST = 1 << 20;

    private final Door door;
    private final UriTable given;
    /** What the app put on the clipboard last, while the desktop says it is still there. */
    private volatile ClipData own;

    Clips(Door door, UriTable given) {
        this.door = door;
        this.given = given;
    }

    public void set(ClipData clip) {
        own = new ClipData(clip);
        if (door.joined()) {
            send(Message.request("clip-set"), clip, true);
        }
    }

    public void clear() {
        own = null;
        if (door.joined()) {
            ask(Message.request("clip-clear"));
        }
    }

    /** Null where there is nothing, or the app is not in front. */
    public ClipData get() {
        if (!door.joined()) {
            return own;
        }
        JSONObject answer = ask(Message.request("clip-get"));
        if (answer == null) {
            return null;
        }
        if (answer.optBoolean("mine")) {
            ClipData held = own;
            return held == null ? null : new ClipData(held);
        }
        return received(answer);
    }

    /** What is there, without reading it. */
    public ClipDescription description() {
        if (!door.joined()) {
            return own == null ? null : own.getDescription();
        }
        JSONObject answer = ask(Message.request("clip-peek"));
        if (answer == null) {
            return null;
        }
        if (answer.optBoolean("mine")) {
            ClipData held = own;
            return held == null ? null : new ClipDescription(held.getDescription());
        }
        Set<String> types = types(answer);
        return types.isEmpty() ? null : described(types, answer.optBoolean("sensitive"));
    }

    /** The app drags `clip`; `outside` where it may leave the app. */
    public boolean drag(ClipData clip, boolean outside) {
        return door.joined() && send(Message.request("drag-start").with("outside", outside), clip, outside);
    }

    /** The types in a line of the desktop's side. */
    public static Set<String> types(JSONObject about) {
        Set<String> types = new LinkedHashSet<>();
        JSONArray mimes = about.optJSONArray("mimes");
        for (int i = 0; mimes != null && i < mimes.length(); i++) {
            types.add(mimes.optString(i));
        }
        return types;
    }

    public static ClipDescription described(Set<String> types, boolean sensitive) {
        ClipDescription description = new ClipDescription("", types.toArray(new String[0]));
        if (sensitive) {
            PersistableBundle extras = new PersistableBundle();
            extras.putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true);
            description.setExtras(extras);
        }
        return description;
    }

    /**
     * A clip of what the desktop gives: its words, and keys of its files, which the app is given as picked
     * ones are. Null where that is nothing.
     */
    public ClipData received(JSONObject about) {
        JSONObject words = words(about.opt("file"));
        Set<String> types = new LinkedHashSet<>();
        List<ClipData.Item> items = new ArrayList<>();
        String html = words.has("html") ? words.optString("html") : null;
        String text = words.has("text") ? words.optString("text")
                : html == null ? null : Html.fromHtml(html, Html.FROM_HTML_MODE_LEGACY).toString();
        if (text != null) {
            types.add(ClipDescription.MIMETYPE_TEXT_PLAIN);
            if (html != null) {
                types.add(ClipDescription.MIMETYPE_TEXT_HTML);
            }
            items.add(new ClipData.Item(text, html));
        }
        JSONArray files = about.optJSONArray("files");
        for (int i = 0; files != null && i < files.length(); i++) {
            JSONObject file = files.optJSONObject(i);
            String id = PickedFiles.idOf(file);
            given.give(PickedFiles.keyOf(id), false, false);
            types.add(PickedFiles.mimeOf(file));
            items.add(new ClipData.Item(
                    DocumentsContract.buildDocumentUri(PickedFiles.AUTHORITY, id)));
        }
        if (items.isEmpty()) {
            return null;
        }
        ClipData clip = new ClipData(described(types, about.optBoolean("sensitive")), items.get(0));
        items.stream().skip(1).forEach(clip::addItem);
        return clip;
    }

    /** Sends what of the clip may leave the app, and waits until the desktop's side has taken or not. */
    private boolean send(Message request, ClipData clip, boolean contents) {
        List<ParcelFileDescriptor> open = new ArrayList<>();
        FileDescriptor wordsFile = null;
        try {
            JSONObject words = new JSONObject();
            JSONArray named = new JSONArray();
            if (contents) {
                StringBuilder text = new StringBuilder();
                for (int i = 0; i < clip.getItemCount(); i++) {
                    ClipData.Item item = clip.getItemAt(i);
                    Uri uri = item.getUri();
                    CharSequence said = item.getText();
                    if (uri != null && ContentResolver.SCHEME_CONTENT.equals(uri.getScheme())) {
                        attach(uri, open, named);
                    } else if (said == null && uri != null) {
                        said = uri.toString();
                    }
                    if (said != null && text.length() + said.length() < WORDS_AT_MOST) {
                        text.append(text.length() > 0 ? "\n" : "").append(said);
                    }
                    String html = item.getHtmlText();
                    if (html != null && html.length() <= WORDS_AT_MOST && !words.has("html")) {
                        words.put("html", html);
                    }
                }
                if (text.length() > 0) {
                    words.put("text", text.toString());
                }
            }
            List<FileDescriptor> carried = new ArrayList<>();
            if (words.length() > 0) {
                wordsFile = file(words.toString().getBytes(StandardCharsets.UTF_8));
                carried.add(wordsFile);
            }
            open.forEach(one -> carried.add(one.getFileDescriptor()));
            PersistableBundle extras = clip.getDescription().getExtras();
            request.with("words", wordsFile != null)
                    .with("files", named)
                    .with("sensitive", extras != null
                            && extras.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE));
            return ask(request.carrying(carried.toArray(new FileDescriptor[0]))) != null;
        } catch (IOException | ErrnoException | JSONException | RuntimeException error) {
            Log.w(TAG, "the clip cannot be read", error);
            return false;
        } finally {
            open.forEach(Clips::close);
            close(wordsFile);
        }
    }

    private static void attach(Uri uri, List<ParcelFileDescriptor> open, JSONArray named) {
        if (open.size() >= FILES_AT_MOST) {
            return;
        }
        try {
            ContentResolver resolver = android.app.ActivityThread.currentApplication().getContentResolver();
            ParcelFileDescriptor file = resolver.openFileDescriptor(uri, "r");
            if (file != null) {
                open.add(file);
                named.put(new JSONObject().put("name", Outside.nameOf(uri)).put("mime", Outside.typeOf(uri)));
            }
        } catch (IOException | JSONException | RuntimeException error) {
            // An address of another program's: the app hands out its own files only.
            Log.w(TAG, "a file of the clip cannot be opened: " + uri, error);
        }
    }

    private JSONObject ask(Message request) {
        try {
            return door.tell(request);
        } catch (IOException error) {
            Log.i(TAG, "clipboard: " + error.getMessage());
            return null;
        }
    }

    private static FileDescriptor file(byte[] bytes) throws ErrnoException, IOException {
        FileDescriptor file = Os.memfd_create("kite-droid-words", 0);
        try (FileOutputStream out = new FileOutputStream(file)) {
            // Closes the stream, not the descriptor, which the stream does not own.
            out.write(bytes);
        }
        return file;
    }

    private static JSONObject words(Object came) {
        if (!(came instanceof FileDescriptor file)) {
            return new JSONObject();
        }
        try (FileInputStream in = new FileInputStream(file)) {
            return new JSONObject(new String(in.readAllBytes(), StandardCharsets.UTF_8));
        } catch (IOException | JSONException error) {
            Log.w(TAG, "the words of the clip cannot be read", error);
            return new JSONObject();
        } finally {
            close(file);
        }
    }

    private static void close(FileDescriptor file) {
        if (file != null && file.valid()) {
            try {
                Os.close(file);
            } catch (ErrnoException error) {
                Log.w(TAG, "a clip's file would not close", error);
            }
        }
    }

    private static void close(ParcelFileDescriptor file) {
        try {
            file.close();
        } catch (IOException error) {
            Log.w(TAG, "a clip's file would not close", error);
        }
    }
}
