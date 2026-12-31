package org.kitedroid.hello;

import android.app.AlertDialog;
import android.graphics.Color;
import android.os.Bundle;
import android.view.Gravity;
import android.view.Menu;
import android.view.Window;
import android.widget.ArrayAdapter;
import android.widget.FrameLayout;
import android.widget.PopupWindow;
import android.widget.Spinner;
import android.widget.TextView;

/**
 * A white screen that opens each kind of window an app has. The extra {@code noBar} leaves out the action
 * bar.
 */
public class WindowsActivity extends Recording {
    public Spinner spinner;

    @Override
    protected void onCreate(Bundle saved) {
        if (getIntent().getBooleanExtra("noBar", false)) {
            requestWindowFeature(Window.FEATURE_NO_TITLE);
        }
        spinner = new Spinner(this, Spinner.MODE_DROPDOWN);
        spinner.setAdapter(new ArrayAdapter<>(this, android.R.layout.simple_spinner_dropdown_item,
                new String[] {"First choice", "Second choice", "Third choice"}));
        FrameLayout all = new FrameLayout(this);
        all.setBackgroundColor(Color.WHITE);
        all.addView(spinner, new FrameLayout.LayoutParams(300, 80, Gravity.CENTER));
        setContentView(all);
        super.onCreate(saved);
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        menu.add("First entry");
        menu.add("Second entry");
        return true;
    }

    public AlertDialog dialog() {
        return new AlertDialog.Builder(this)
                .setTitle("A question")
                .setMessage("Is this dialog in the middle?")
                .setPositiveButton("Yes", null)
                .show();
    }

    /** A pop-up of 200 x 100 under the spinner, which takes the keyboard or not. */
    public PopupWindow popup(boolean focusable) {
        TextView text = new TextView(this);
        text.setText("Pop-up");
        text.setBackgroundColor(Color.YELLOW);
        PopupWindow popup = new PopupWindow(text, 200, 100, focusable);
        popup.showAsDropDown(spinner, 10, 20);
        return popup;
    }
}
