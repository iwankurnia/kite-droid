package org.kitedroid.hello;

import android.app.Activity;
import android.content.Intent;
import android.content.res.Configuration;
import android.os.Bundle;
import android.os.Parcel;
import android.os.Parcelable;
import java.util.Arrays;

/**
 * A screen that writes down every step of its life. Extras it is started with: {@code finishAtOnce} closes it
 * inside {@code onCreate}, {@code passOn} does so after opening the second screen, {@code askAtOnce} asks for
 * two permissions there, and {@code marked} puts something in its saved state that says when it is written to
 * a parcel.
 */
public class Recording extends Activity {
    void say(String what) {
        Events.SAID.add(getClass().getSimpleName().replace("Activity", "") + "." + what);
    }

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        Events.LIVE.add(this);
        say(saved == null ? "create" : "create(saved)");
        if (getIntent().getBooleanExtra("passOn", false)) {
            startActivity(new Intent(this, SecondActivity.class));
            finish();
        }
        if (getIntent().getBooleanExtra("finishAtOnce", false)) {
            finish();
        }
        if (getIntent().getBooleanExtra("askAtOnce", false)) {
            // One that the app holds, being of the normal level, and one that a phone would ask about.
            requestPermissions(
                    new String[] {"android.permission.INTERNET", "android.permission.CAMERA"}, 5);
        }
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        say("permissions(" + request + "," + Arrays.toString(results) + ")");
    }

    @Override
    protected void onRestart() {
        super.onRestart();
        say("restart");
    }

    @Override
    protected void onStart() {
        super.onStart();
        say("start");
    }

    @Override
    protected void onRestoreInstanceState(Bundle saved) {
        super.onRestoreInstanceState(saved);
        say("restore");
    }

    @Override
    protected void onResume() {
        super.onResume();
        say("resume");
    }

    @Override
    protected void onPause() {
        super.onPause();
        say("pause");
    }

    @Override
    protected void onStop() {
        super.onStop();
        say("stop");
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        super.onSaveInstanceState(state);
        say("save");
        if (getIntent().getBooleanExtra("marked", false)) {
            state.putParcelable("mark", new Mark(this));
        }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        Events.LIVE.remove(this);
        say("destroy");
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        say("newIntent");
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        String answer = data == null ? null : data.getStringExtra("answer");
        say("result(" + request + "," + result + "," + answer + ")");
    }

    @Override
    public void onConfigurationChanged(Configuration now) {
        super.onConfigurationChanged(now);
        say("configuration");
    }

    /** Says when the state it is in goes into a parcel. Nothing ever reads it back. */
    private static final class Mark implements Parcelable {
        private final Recording screen;

        Mark(Recording screen) {
            this.screen = screen;
        }

        @Override
        public int describeContents() {
            return 0;
        }

        @Override
        public void writeToParcel(Parcel parcel, int flags) {
            screen.say("parcelled");
        }
    }
}
