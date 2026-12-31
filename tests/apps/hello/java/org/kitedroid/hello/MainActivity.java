package org.kitedroid.hello;

import android.app.ActivityManager;
import android.content.res.Configuration;
import android.os.Bundle;
import android.text.Editable;
import android.text.TextWatcher;
import android.util.Log;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.widget.PopupMenu;
import android.widget.TextView;

/** A text, a button and a text field. */
public class MainActivity extends Recording {
    private static final int TICK_MILLIS = 100;
    private ScaleGestureDetector pinch;
    private int ticks;

    @Override
    public boolean dispatchTouchEvent(MotionEvent event) {
        pinch.onTouchEvent(event);
        return super.dispatchTouchEvent(event);
    }

    @Override
    protected void onCreate(Bundle saved) {
        pinch = new ScaleGestureDetector(this, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override
            public void onScaleEnd(ScaleGestureDetector detector) {
                Log.i("hello", "pinched: " + detector.getCurrentSpan());
            }
        });
        setContentView(R.layout.main);
        super.onCreate(saved);
        TextView greeting = findViewById(R.id.greeting);
        Configuration now = getResources().getConfiguration();
        boolean night = (now.uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        Log.i("hello", "looks: night " + night + " text " + now.fontScale);
        greeting.setOnClickListener(text -> setTaskDescription(new ActivityManager.TaskDescription.Builder()
                .setLabel("Named by the app").setPrimaryColor(0xff006000).build()));
        // Only its length: nothing of a password is written anywhere, here neither.
        this.<TextView>findViewById(R.id.secret).addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence text, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence text, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable text) {
                Log.i("hello", "secret of " + text.length());
            }
        });
        findViewById(R.id.press).setOnClickListener(button -> greeting.setText(R.string.pressed));
        findViewById(R.id.menu).setOnClickListener(button -> {
            PopupMenu menu = new PopupMenu(this, button);
            menu.getMenu().add(R.string.item);
            menu.show();
        });
        // Ticks by postDelayed and says when a tick reaches the screen: for a test that hides the window.
        TextView count = findViewById(R.id.count);
        count.setOnClickListener(button -> {
            count.getViewTreeObserver().addOnDrawListener(() -> Log.i("hello", "drew " + ticks));
            count.postDelayed(new Runnable() {
                @Override
                public void run() {
                    Log.i("hello", "tick " + ++ticks);
                    count.setText(String.valueOf(ticks));
                    count.postDelayed(this, TICK_MILLIS);
                }
            }, TICK_MILLIS);
        });
        this.<TextView>findViewById(R.id.field).addTextChangedListener(new TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence text, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence text, int start, int before, int count) {}

            @Override
            public void afterTextChanged(Editable text) {
                // For a test on the desktop, which reads the log.
                Log.i("hello", "field: [" + text + "]");
            }
        });
    }
}
