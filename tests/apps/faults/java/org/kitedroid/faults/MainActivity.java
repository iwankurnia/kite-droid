package org.kitedroid.faults;

import android.app.Activity;
import android.os.Bundle;
import android.os.Process;
import android.util.Log;
import android.widget.Button;
import android.widget.LinearLayout;

/** One button for each way an app can go wrong, and one that only ends it. */
public class MainActivity extends Activity {
    private static final int SIGSEGV = 11;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        LinearLayout buttons = new LinearLayout(this);
        buttons.setOrientation(LinearLayout.VERTICAL);
        add(buttons, "Java error", () -> {
            throw new IllegalStateException("made on purpose");
        });
        add(buttons, "Native crash", () -> Process.sendSignal(Process.myPid(), SIGSEGV));
        add(buttons, "Endless loop", () -> {
            while (buttons.isAttachedToWindow()) {
                Thread.onSpinWait();
            }
        });
        add(buttons, "Leave", () -> System.exit(0));
        setContentView(buttons);
    }

    @Override
    protected void onPause() {
        super.onPause();
        Log.i("faults", "paused");
    }

    @Override
    protected void onStop() {
        super.onStop();
        Log.i("faults", "stopped");
    }

    private void add(LinearLayout to, String words, Runnable then) {
        Button button = new Button(this);
        button.setText(words);
        button.setAllCaps(false);
        button.setTextSize(24);
        button.setOnClickListener(pressed -> then.run());
        // As wide as its words: the test's reader of text finds nothing in bars across the screen.
        to.addView(button, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT));
    }
}
