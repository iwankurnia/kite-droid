package org.kitedroid.asks;

import android.app.Activity;
import android.os.Bundle;
import android.util.Log;
import android.widget.Button;
import android.widget.LinearLayout;

/** Says what it holds at its start and after each question. Lines begin "asks". */
public class MainActivity extends Activity {
    private static final String CAMERA = "android.permission.CAMERA";

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        say("holds " + holds(CAMERA) + " vibrate " + holds("android.permission.VIBRATE")
                + " contacts " + holds("android.permission.READ_CONTACTS"));

        LinearLayout page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setFitsSystemWindows(true);
        page.addView(button("SEE", CAMERA, "android.permission.READ_CONTACTS"));
        page.addView(button("HEAR", "android.permission.RECORD_AUDIO"));
        page.addView(button("TELL", "android.permission.POST_NOTIFICATIONS"));
        setContentView(page);
        say("ready");
    }

    private Button button(String words, String... permissions) {
        Button button = new Button(this);
        button.setText(words);
        button.setOnClickListener(pressed -> requestPermissions(permissions, 1));
        return button;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        say("asked " + names[0].substring(names[0].lastIndexOf('.') + 1) + " "
                + java.util.Arrays.toString(results) + " holds " + holds(names[0])
                + " explains " + shouldShowRequestPermissionRationale(names[0]));
    }

    private boolean holds(String permission) {
        return checkSelfPermission(permission) == 0;
    }

    private static void say(String words) {
        Log.i("asks", "asks " + words);
    }
}
