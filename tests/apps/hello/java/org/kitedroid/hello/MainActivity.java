package org.kitedroid.hello;

import android.app.Activity;
import android.os.Bundle;

/** A text, a button and a text field. */
public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(R.layout.main);
    }
}
