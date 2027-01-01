package org.kitedroid.files;

import android.app.Activity;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.provider.DocumentsContract;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.function.BiConsumer;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kitedroid.link.Message;
import org.kitedroid.screens.Elsewhere;
import org.kitedroid.screens.Outside;

/** Android's "open", "save as", "choose folder" and photo pickers, answered by the desktop's file window. */
final class Pickers implements Elsewhere {
    // MediaStore's constants, written out: its annotations are not in the classes we compile against.
    private static final String PICK_IMAGES = "android.provider.action.PICK_IMAGES";
    private static final String IMAGES_FOR_APPS = "android.provider.action.PICK_IMAGES_DEVICE";
    private static final String IMAGES_AT_MOST = "android.provider.extra.PICK_IMAGES_MAX";
    private static final String MEDIA = "media";
    /** What `DocumentsContract` calls a folder of media in a type: "vnd.android.cursor.dir/image". */
    private static final String SEVERAL = "vnd.android.cursor.dir/";

    private final Door door;
    private final UriTable given;

    private final Outside out;

    Pickers(Door door, UriTable given) {
        this.out = new Outside(door::ask);
        this.door = door;
        this.given = given;
    }

    @Override
    public boolean takes(Intent asked, String ownPackage) {
        return door.joined() && out.takes(asked, ownPackage);
    }

    @Override
    public Intent handedOut(Intent asked, String ownPackage) {
        return outside(asked, ownPackage);
    }

    /** The picker's intent, also out of a chooser around it; null where the app's own screens answer. */
    static Intent outside(Intent asked, String ownPackage) {
        Intent wanted = asked;
        if (Intent.ACTION_CHOOSER.equals(asked.getAction())) {
            wanted = asked.getParcelableExtra(Intent.EXTRA_INTENT, Intent.class);
        }
        if (wanted == null || !isPick(wanted) || wanted.getComponent() != null
                || ownPackage.equals(wanted.getPackage())) {
            return null;
        }
        return wanted;
    }

    private static boolean isPick(Intent intent) {
        String action = intent.getAction();
        if (action == null) {
            return false;
        }
        return switch (action) {
            case Intent.ACTION_OPEN_DOCUMENT, Intent.ACTION_CREATE_DOCUMENT,
                    Intent.ACTION_OPEN_DOCUMENT_TREE, Intent.ACTION_GET_CONTENT,
                    PICK_IMAGES, IMAGES_FOR_APPS -> true;
            case Intent.ACTION_PICK -> isMedia(intent);
            default -> false;
        };
    }

    /** Picking a picture or a song, not a contact. */
    private static boolean isMedia(Intent intent) {
        String type = intent.getType();
        Uri data = intent.getData();
        if (type != null) {
            String kind = type.startsWith(SEVERAL) ? type.substring(SEVERAL.length()) + "/" : type;
            return kind.startsWith("image/") || kind.startsWith("video/") || kind.startsWith("audio/");
        }
        return data != null && MEDIA.equals(data.getAuthority());
    }

    @Override
    public boolean asksFor(List<String> permissions) {
        // Without the desktop's side there is nobody to ask, and the answer is no at once.
        return door.joined() && !things(permissions).isEmpty();
    }

    @Override
    public void permit(List<String> permissions, BiConsumer<List<String>, List<String>> answered) {
        Message question = Message.request("permit").with("what", new JSONArray(things(permissions)));
        door.ask(question, answer ->
                answered.accept(words(answer, "allowed"), words(answer, "again")));
    }

    private static List<String> words(JSONObject answer, String name) {
        JSONArray found = answer == null ? null : answer.optJSONArray(name);
        List<String> words = new ArrayList<>();
        for (int i = 0; found != null && i < found.length(); i++) {
            words.add(found.optString(i));
        }
        return words;
    }

    /** What the desktop's side has a question for, by the names of its settings. */
    private static List<String> things(List<String> permissions) {
        Set<String> found = new LinkedHashSet<>();
        for (String permission : permissions) {
            switch (permission) {
                case "android.permission.CAMERA" -> found.add("camera");
                case "android.permission.RECORD_AUDIO" -> found.add("microphone");
                case "android.permission.POST_NOTIFICATIONS" -> found.add("notifications");
                case "android.permission.READ_MEDIA_IMAGES" -> found.add("pictures");
                case "android.permission.READ_MEDIA_VIDEO" -> found.add("videos");
                case "android.permission.READ_MEDIA_AUDIO" -> found.add("music");
                case "android.permission.READ_EXTERNAL_STORAGE",
                        "android.permission.WRITE_EXTERNAL_STORAGE" ->
                    found.addAll(List.of("pictures", "videos", "music"));
                default -> { }
            }
        }
        return List.copyOf(found);
    }

    @Override
    public void ask(Intent intent, BiConsumer<Integer, Intent> answered) {
        String action = intent.getAction();
        String kind = switch (action) {
            case Intent.ACTION_OPEN_DOCUMENT_TREE -> "folder";
            case Intent.ACTION_CREATE_DOCUMENT -> "save";
            default -> "open";
        };
        int atMost = intent.getIntExtra(IMAGES_AT_MOST, 0);
        boolean many = kind.equals("open")
                && (intent.getBooleanExtra(Intent.EXTRA_ALLOW_MULTIPLE, false) || atMost > 1);
        String name = intent.getStringExtra(Intent.EXTRA_TITLE);
        Message question = Message.request("pick")
                .with("kind", kind)
                .with("many", many)
                .with("mimes", new JSONArray(types(intent)))
                // The desktop's side takes no longer one.
                .with("name", kind.equals("save") && name != null
                        ? name.substring(0, Math.min(name.length(), 200))
                        : "");
        door.ask(question, answer -> {
            JSONArray files = answer == null || !answer.optBoolean("ok")
                    ? null
                    : answer.optJSONArray("files");
            if (files == null || files.length() == 0) {
                answered.accept(Activity.RESULT_CANCELED, null);
            } else {
                int count = many && atMost > 1 ? Math.min(atMost, files.length()) : files.length();
                answered.accept(Activity.RESULT_OK, result(action, files, many ? count : 1));
            }
        });
    }

    private static List<String> types(Intent intent) {
        String[] named = intent.getStringArrayExtra(Intent.EXTRA_MIME_TYPES);
        if (named != null && named.length > 0) {
            return List.of(named).stream().filter(type -> type != null).limit(64).toList();
        }
        String type = intent.getType();
        if (type != null) {
            return List.of(type.startsWith(SEVERAL) ? type.substring(SEVERAL.length()) + "/*" : type);
        }
        boolean photos = PICK_IMAGES.equals(intent.getAction())
                || IMAGES_FOR_APPS.equals(intent.getAction());
        return photos ? List.of("image/*", "video/*") : List.of();
    }

    private Intent result(String action, JSONArray files, int count) {
        boolean folder = Intent.ACTION_OPEN_DOCUMENT_TREE.equals(action);
        // As on Android: what an app got by "get content" or "pick" it cannot keep; a photo picker's it can.
        boolean keepable = !Intent.ACTION_GET_CONTENT.equals(action) && !Intent.ACTION_PICK.equals(action);
        List<Uri> uris = new ArrayList<>();
        List<String> mimes = new ArrayList<>();
        boolean write = true;
        for (int i = 0; i < count; i++) {
            JSONObject file = files.optJSONObject(i);
            String id = PickedFiles.idOf(file);
            uris.add(folder
                    ? DocumentsContract.buildTreeDocumentUri(PickedFiles.AUTHORITY, id)
                    : DocumentsContract.buildDocumentUri(PickedFiles.AUTHORITY, id));
            mimes.add(PickedFiles.mimeOf(file));
            given.give(PickedFiles.keyOf(id), file.optBoolean("write"), keepable);
            write &= file.optBoolean("write");
        }
        Intent result = new Intent();
        if (uris.size() == 1) {
            result.setData(uris.get(0));
        } else {
            ClipData all = new ClipData("", mimes.toArray(new String[0]), new ClipData.Item(uris.get(0)));
            uris.stream().skip(1).forEach(uri -> all.addItem(new ClipData.Item(uri)));
            result.setClipData(all);
        }
        int flags = Intent.FLAG_GRANT_READ_URI_PERMISSION;
        flags |= write ? Intent.FLAG_GRANT_WRITE_URI_PERMISSION : 0;
        flags |= keepable ? Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION : 0;
        flags |= folder ? Intent.FLAG_GRANT_PREFIX_URI_PERMISSION : 0;
        return result.addFlags(flags);
    }
}
