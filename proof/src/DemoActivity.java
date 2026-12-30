import android.app.Activity; import android.os.Bundle; import android.view.View; import android.widget.*;
/** The test app: one screen with text, a field, a tick box and a button that counts. */
public class DemoActivity extends Activity {
    int n; TextView count; Button button;
    @Override protected void onCreate(Bundle b) {
        super.onCreate(b); setTitle("Android 17 on KiteOS");
        LinearLayout l = new LinearLayout(this); l.setOrientation(1); l.setPadding(32, 32, 32, 32);
        TextView t = new TextView(this); t.setText("Hello from Android 17"); t.setTextSize(28); l.addView(t);
        TextView u = new TextView(this); u.setText("Real framework, no Android system. 日本語 العربية"); l.addView(u);
        EditText e = new EditText(this); e.setText("A text field"); l.addView(e);
        CheckBox c = new CheckBox(this); c.setText("A tick box"); c.setChecked(true); l.addView(c);
        Button k = new Button(this); k.setText("Count"); k.setOnClickListener(new View.OnClickListener() { public void onClick(View v) { count.setText("Pressed " + ++n + " times"); } }); l.addView(k);
        count = new TextView(this); count.setText("Not pressed"); l.addView(count);
        button = k; k.performClick(); k.performClick(); setContentView(l);
    }
}
