package org.kitedroid.takes;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;

/** Says what it was opened with, and tries to write into it. Every line of the log begins with "takes". */
public class MainActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        TextView shown = new TextView(this);
        shown.setTextSize(20);
        shown.setFitsSystemWindows(true);
        Intent intent = getIntent();
        String said = intent.getAction().replace("android.intent.action.", "");
        Uri file = Intent.ACTION_SEND.equals(intent.getAction())
                ? intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class)
                : intent.getData();
        if (file != null && "content".equals(file.getScheme())) {
            try (InputStream in = getContentResolver().openInputStream(file)) {
                if (intent.getType().startsWith("image/")) {
                    Bitmap picture = BitmapFactory.decodeStream(in);
                    said += " picture " + picture.getWidth() + "x" + picture.getHeight();
                } else {
                    said += " text [" + new String(in.readAllBytes(), StandardCharsets.UTF_8) + "]";
                }
            } catch (IOException error) {
                said += " unreadable " + error.getClass().getSimpleName();
            }
            say(said);
            try (OutputStream out = getContentResolver().openOutputStream(file, "wa")) {
                out.write("+taken".getBytes(StandardCharsets.UTF_8));
                say("wrote");
            } catch (IOException | SecurityException error) {
                say("may not write");
            }
        } else {
            say(file == null ? said : said + " " + file);
        }
        shown.setText(said);
        setContentView(shown);
    }

    private static void say(String what) {
        Log.i("takes", what);
    }
}
