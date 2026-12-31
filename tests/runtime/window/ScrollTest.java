package org.kitedroid.window;

import android.app.Activity;
import android.graphics.BLASTBufferQueue;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.view.Choreographer;
import android.view.ViewRootImpl;
import android.view.WindowManager;
import android.widget.ArrayAdapter;
import android.widget.ListView;
import java.util.Arrays;
import java.util.Locale;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Hidden;
import org.kitedroid.screens.Driven;

/** A list of a thousand lines in a window of 1920 x 1080 scrolls for some seconds. */
public final class ScrollTest extends Driven {
    private static final int WIDTH = 1920;
    private static final int HEIGHT = 1080;
    private static final int FRAMES = 240;
    private static final Hidden.Field<ViewRootImpl, BLASTBufferQueue> QUEUE =
            Hidden.field(ViewRootImpl.class, "mBlastBufferQueue");

    public static void main(String[] args) throws Exception {
        drive(ScrollTest.class, args[0]);
    }

    public void testSixtyPicturesASecond() throws InterruptedException {
        Activity screen = opened();
        ListView[] made = new ListView[1];
        on(() -> made[0] = shown(screen));
        ListView list = made[0];
        CountDownLatch done = new CountDownLatch(1);
        long[] pictures = new long[1];
        long[] nanos = new long[1];
        on(() -> {
            ViewRootImpl root = list.getViewRootImpl();
            long before = QUEUE.get(root).getLastAcquiredFrameNum();
            long begun = System.nanoTime();
            Choreographer.getInstance().postFrameCallback(new Choreographer.FrameCallback() {
                private int frame;

                @Override
                public void doFrame(long time) {
                    if (++frame <= FRAMES) {
                        list.scrollListBy(24);
                        Choreographer.getInstance().postFrameCallback(this);
                        return;
                    }
                    nanos[0] = System.nanoTime() - begun;
                    pictures[0] = QUEUE.get(root).getLastAcquiredFrameNum() - before;
                    done.countDown();
                }
            });
        });
        assert done.await(30, TimeUnit.SECONDS) : "the list did not get to the end";
        double each = pictures[0] * 1e9 / nanos[0];
        System.out.printf(Locale.ROOT, "%d pictures of %d frames, %.1f a second%n",
                pictures[0], FRAMES, each);
        on(() -> {
            Bitmap last = Layers.picture(list.getViewRootImpl());
            equal(new Rect(0, 0, WIDTH, HEIGHT), new Rect(0, 0, last.getWidth(), last.getHeight()));
            equal(Color.WHITE, last.getPixel(WIDTH - 10, HEIGHT / 2));
            assert list.getFirstVisiblePosition() > 40 : list.getFirstVisiblePosition();
        });
        // Each frame gives a picture; the last few may still be on their way.
        assert pictures[0] >= FRAMES - 3 : pictures[0];
        assert each >= 60 : each;
        on(() -> screen.getWindowManager().removeView(list));
    }

    private static ListView shown(Activity screen) {
        String[] lines = new String[1000];
        Arrays.setAll(lines, line -> "Line " + line + " of a long list");
        ListView list = new ListView(screen);
        list.setBackgroundColor(Color.WHITE);
        list.setAdapter(new ArrayAdapter<>(screen, android.R.layout.simple_list_item_1, lines));
        // Larger than the screen of the tests, and allowed to be.
        WindowManager.LayoutParams window = new WindowManager.LayoutParams(WIDTH, HEIGHT,
                WindowManager.LayoutParams.TYPE_APPLICATION,
                WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
                        | WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
                android.graphics.PixelFormat.OPAQUE);
        screen.getWindowManager().addView(list, window);
        return list;
    }
}
