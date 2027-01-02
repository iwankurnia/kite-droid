package org.kitedroid.share;

import android.app.Activity;
import android.content.Intent;
import android.media.projection.MediaProjectionManager;
import android.os.Bundle;
import android.util.Log;
import java.io.IOException;
import java.nio.file.Files;

/** Asks to share the screen and does what its plan says. Lines begin "share". */
public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
        startActivityForResult(manager.createScreenCaptureIntent(), 1);
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (result != RESULT_OK) {
            say("refused");
            return;
        }
        try {
            String plan = Files.readString(getDataDir().toPath().resolve("plan")).strip();
            if (plan.equals("no service")) {
                getSystemService(MediaProjectionManager.class).getMediaProjection(result, data);
                say("failed: a share without its service");
            } else {
                startForegroundService(new Intent(this, Sharing.class).putExtra("plan", plan)
                        .putExtra("result", result).putExtra("data", data));
            }
        } catch (SecurityException error) {
            say("not allowed: " + error.getMessage());
        } catch (IOException error) {
            say("failed: " + error);
        }
    }

    static void say(String words) {
        Log.i("share", "share " + words);
    }
}
