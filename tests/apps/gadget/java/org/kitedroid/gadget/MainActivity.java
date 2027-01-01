package org.kitedroid.gadget;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.widget.Button;
import android.widget.LinearLayout;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Paths;

/** Says at its start what it has kept and may use, and asks for settings windows. Lines begin "gadget". */
public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        say("data " + kept(new File(getFilesDir(), "kept")));
        say("cache " + kept(new File(getCacheDir(), "made")));
        say("network " + connected());
        say("pictures " + new File("/sdcard/Pictures/mine.txt").exists());

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setFitsSystemWindows(true);
        page.addView(button("MINE", () -> settingsOf(getPackageName())));
        page.addView(button("THEIRS", () -> settingsOf("org.kitedroid.takes")));
        // Long after the press: the desktop opens nothing by then.
        page.addView(button("LATE", () -> page.postDelayed(() -> settingsOf(getPackageName()), 7000)));
        setContentView(page);
        say("ready");
    }

    /** Whether the box has any connection but its own. */
    private static boolean connected() {
        try {
            return Files.readAllLines(Paths.get("/proc/net/dev")).stream()
                    .map(String::strip)
                    .anyMatch(line -> line.contains(":") && !line.startsWith("lo:"));
        } catch (IOException error) {
            return false;
        }
    }

    /** "kept" where the file is there from before; it is made where it is not. */
    private static String kept(File file) {
        try {
            return file.createNewFile() ? "new" : "kept";
        } catch (IOException error) {
            return "failed";
        }
    }

    private Button button(String words, Runnable then) {
        Button button = new Button(this);
        button.setText(words);
        button.setOnClickListener(pressed -> then.run());
        return button;
    }

    private void settingsOf(String app) {
        Intent intent = new Intent(
                Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", app, null));
        say("answers " + (intent.resolveActivity(getPackageManager()) != null));
        try {
            startActivity(intent);
            say("asked " + app);
        } catch (RuntimeException error) {
            say("refused " + app);
        }
    }

    private static void say(String what) {
        Log.i("gadget", what);
    }
}
