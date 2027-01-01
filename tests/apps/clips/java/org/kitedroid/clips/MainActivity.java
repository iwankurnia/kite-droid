package org.kitedroid.clips;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipDescription;
import android.content.ClipboardManager;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.util.Log;
import android.view.DragAndDropPermissions;
import android.view.DragEvent;
import android.view.View;
import android.widget.Button;
import android.widget.GridLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.InputStream;

/** Copy, paste, drag and drop, as an app does them. Every line of the log begins with "clips". */
public class MainActivity extends Activity {
    private ClipboardManager clipboard;

    private interface Job {
        void run() throws Exception;
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        clipboard = getSystemService(ClipboardManager.class);
        clipboard.addPrimaryClipChangedListener(() -> say("changed"));
        GridLayout grid = new GridLayout(this);
        grid.setColumnCount(3);
        button(grid, "Copy", () -> copy(ClipData.newPlainText("", "copied in the app")));
        button(grid, "Rich", () -> copy(ClipData.newHtmlText("", "bold words", "<b>bold words</b>")));
        button(grid, "Picture", () -> copy(file("picture.png", "image/png")));
        button(grid, "File", () -> copy(file("notes.txt", "text/plain")));
        button(grid, "Secret", () -> {
            ClipData clip = ClipData.newPlainText("", "hunter-two");
            PersistableBundle extras = new PersistableBundle();
            extras.putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true);
            clip.getDescription().setExtras(extras);
            copy(clip);
        });
        button(grid, "Wipe", () -> {
            clipboard.clearPrimaryClip();
            say("wiped");
        });
        button(grid, "Paste", this::paste);
        button(grid, "Peek", this::peek);
        button(grid, "Answers", this::answers);
        // What an app does in the background: nothing here was pressed, and it may not be in front.
        button(grid, "Later", () -> later(() -> {
            peek();
            paste();
            copy(ClipData.newPlainText("", "from the background"));
        }));

        TextView carry = source("Carry", View.DRAG_FLAG_GLOBAL | View.DRAG_FLAG_GLOBAL_URI_READ);
        TextView inside = source("Keep", 0);
        TextView zone = new TextView(this);
        zone.setText("Drop here");
        zone.setTextSize(24);
        zone.setBackgroundColor(Color.LTGRAY);
        zone.setOnDragListener(this::dragged);

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setFitsSystemWindows(true);
        column.addView(grid);
        column.addView(carry, -1, 120);
        column.addView(inside, -1, 120);
        column.addView(zone, -1, 400);
        setContentView(column);
        say("ready");
    }

    private TextView source(String name, int flags) {
        TextView view = new TextView(this);
        view.setText(name);
        view.setTextSize(24);
        view.setOnLongClickListener(held -> {
            ClipData clip = file("picture.png", "image/png");
            boolean began = held.startDragAndDrop(clip, new View.DragShadowBuilder(held), name, flags);
            say("drag " + name + " began " + began);
            return true;
        });
        return view;
    }

    private boolean dragged(View view, DragEvent event) {
        switch (event.getAction()) {
            case DragEvent.ACTION_DRAG_STARTED -> say("started " + event.getClipDescription());
            case DragEvent.ACTION_DRAG_ENTERED -> say("entered");
            case DragEvent.ACTION_DROP -> {
                DragAndDropPermissions may = requestDragAndDropPermissions(event);
                say("dropped, local " + event.getLocalState());
                read(event.getClipData());
            }
            case DragEvent.ACTION_DRAG_ENDED -> say("ended " + event.getResult());
            default -> { }
        }
        return true;
    }

    private static ClipData file(String name, String mime) {
        return new ClipData("", new String[] {mime}, new ClipData.Item(Given.address(name)));
    }

    private void copy(ClipData clip) {
        clipboard.setPrimaryClip(clip);
        say("copied " + clip.getItemAt(0).coerceToText(this));
    }

    private void paste() {
        ClipData clip = clipboard.getPrimaryClip();
        if (clip == null) {
            say("paste none");
        } else {
            read(clip);
        }
    }

    private void read(ClipData clip) {
        PersistableBundle extras = clip.getDescription().getExtras();
        boolean secret = extras != null && extras.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE);
        say("clip of " + clip.getItemCount() + (secret ? ", secret" : ""));
        for (int i = 0; i < clip.getItemCount(); i++) {
            ClipData.Item item = clip.getItemAt(i);
            Uri uri = item.getUri();
            if (item.getText() != null) {
                say("text " + item.getText());
            }
            if (item.getHtmlText() != null) {
                say("html " + item.getHtmlText());
            }
            if (uri != null) {
                try (InputStream in = getContentResolver().openInputStream(uri)) {
                    byte[] bytes = in.readAllBytes();
                    say("file " + getContentResolver().getType(uri) + " " + bytes.length
                            + (bytes.length < 80 ? " " + new String(bytes) : ""));
                } catch (Exception error) {
                    say("file unread " + error);
                }
            }
        }
    }

    private void peek() {
        ClipDescription there = clipboard.getPrimaryClipDescription();
        StringBuilder types = new StringBuilder();
        for (int i = 0; there != null && i < there.getMimeTypeCount(); i++) {
            types.append(' ').append(there.getMimeType(i));
        }
        say("peek " + clipboard.hasPrimaryClip() + types);
    }

    private void answers() {
        say("web " + resolves(new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.org/"))));
        say("mail " + resolves(new Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:a@example.org"))));
        say("share " + resolves(new Intent(Intent.ACTION_SEND).setType("text/plain")));
        say("market " + resolves(new Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=a.b"))));
        Intent web = new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.org/named"));
        web.setPackage(web.resolveActivity(getPackageManager()).getPackageName());
        startActivity(web);
    }

    private boolean resolves(Intent intent) {
        return intent.resolveActivity(getPackageManager()) != null
                && !getPackageManager().queryIntentActivities(intent, 0).isEmpty();
    }

    private void later(Job job) {
        new Handler(Looper.getMainLooper()).postDelayed(() -> run(job), 7000);
    }

    private void button(GridLayout grid, String name, Job job) {
        Button button = new Button(this);
        button.setText(name);
        button.setAllCaps(false);
        button.setOnClickListener(pressed -> run(job));
        grid.addView(button);
    }

    private static void run(Job job) {
        try {
            job.run();
        } catch (Exception error) {
            say("failed " + error);
        }
    }

    private static void say(String words) {
        Log.i("clips", words);
    }
}
