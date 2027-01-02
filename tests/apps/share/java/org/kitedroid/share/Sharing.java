package org.kitedroid.share;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.SystemClock;
import java.nio.ByteBuffer;

/** The service that Android wants for a share: it reads the pictures and says what is in them. */
public class Sharing extends Service {
    /** A shape that no screen has, so that there is black above and below. */
    private static final int WIDTH = 320;
    private static final int HEIGHT = 480;
    private static final long THEN_MS = 2000;

    private final Handler main = new Handler(Looper.getMainLooper());
    private int pictures;

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int start) {
        NotificationChannel channel =
                new NotificationChannel("share", "Sharing", NotificationManager.IMPORTANCE_LOW);
        getSystemService(NotificationManager.class).createNotificationChannel(channel);
        startForeground(1, new Notification.Builder(this, "share").setContentTitle("Sharing")
                .setSmallIcon(android.R.drawable.ic_menu_share).build(),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        MediaProjection projection = getSystemService(MediaProjectionManager.class)
                .getMediaProjection(intent.getIntExtra("result", 0),
                        intent.getParcelableExtra("data", Intent.class));
        projection.registerCallback(new MediaProjection.Callback() {
            @Override
            public void onStop() {
                MainActivity.say("stopped " + SystemClock.uptimeMillis());
            }
        }, main);
        ImageReader reader = ImageReader.newInstance(WIDTH, HEIGHT, PixelFormat.RGBA_8888, 3);
        reader.setOnImageAvailableListener(this::took, main);
        projection.createVirtualDisplay("share", WIDTH, HEIGHT, 160,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader.getSurface(), null, null);
        MainActivity.say("started");
        String plan = intent.getStringExtra("plan");
        if (plan.equals("stop")) {
            main.postDelayed(() -> {
                MainActivity.say("ending " + SystemClock.uptimeMillis());
                projection.stop();
            }, THEN_MS);
        } else if (plan.equals("end service")) {
            main.postDelayed(() -> {
                MainActivity.say("ending " + SystemClock.uptimeMillis());
                stopForeground(STOP_FOREGROUND_REMOVE);
            }, THEN_MS);
        }
        return START_NOT_STICKY;
    }

    private void took(ImageReader reader) {
        try (Image image = reader.acquireLatestImage()) {
            if (image == null) {
                return;
            }
            pictures++;
            Image.Plane plane = image.getPlanes()[0];
            MainActivity.say("picture " + pictures + " corner " + colour(plane, 2, 2) + " middle "
                    + colour(plane, WIDTH / 2, HEIGHT / 2) + " at " + SystemClock.uptimeMillis());
        }
    }

    private static String colour(Image.Plane plane, int x, int y) {
        ByteBuffer pixels = plane.getBuffer();
        int at = y * plane.getRowStride() + x * plane.getPixelStride();
        return (pixels.get(at) & 0xff) + "," + (pixels.get(at + 1) & 0xff) + ","
                + (pixels.get(at + 2) & 0xff);
    }
}
