package org.kitedroid.window;

import android.graphics.BLASTBufferQueue;
import android.graphics.Rect;
import android.graphics.RenderNode;
import android.view.SurfaceControl;
import android.view.SurfaceView;
import android.view.View;
import android.view.ViewRootImpl;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.WeakHashMap;
import org.kitedroid.Hidden;

/**
 * The {@link SurfaceView}s of the windows: maps, games and videos draw into a queue of their own, and the
 * window has a hole there. Each is a layer under its window, or over it if the app wants that, so its
 * pictures need no copy; the window's own transparency decides how much of it is seen. All on the main
 * thread, except where it says so.
 */
final class InnerSurfaces {
    private static final Hidden.Field<ViewRootImpl, ArrayList<Object>> TOLD_OF_SURFACE =
            Hidden.field(ViewRootImpl.class, "mSurfaceChangedCallbacks");
    private static final Hidden.Field<SurfaceView, BLASTBufferQueue> QUEUE =
            Hidden.field(SurfaceView.class, "mBlastBufferQueue");
    private static final Hidden.Field<SurfaceView, Integer> ORDER =
            Hidden.field(SurfaceView.class, "mSubLayer");
    private static final Hidden.Field<SurfaceView, Integer> FLAGS =
            Hidden.field(SurfaceView.class, "mSurfaceFlags");
    private static final Hidden.Field<View, RenderNode> NODE = Hidden.field(View.class, "mRenderNode");

    /**
     * One of them, as the desktop is to show it.
     *
     * @param layer what it draws into; it may not have drawn yet
     * @param under it lies under its window
     * @param opaque what its pictures say of transparency does not count
     * @param place where all of it goes, in its window's picture
     * @param seen the part of that place that is not cut off
     */
    record Inner(long layer, boolean under, boolean opaque, Rect place, Rect seen) {}

    /** Where the render thread put a view in the window's picture with this number; null: nowhere. */
    private record Move(long picture, Rect place, Rect seen) {}

    private final Map<SurfaceView, Places> places = new WeakHashMap<>();

    /**
     * Those that belong to a picture of their window, the lowest first.
     *
     * @param picture which of the window's pictures is shown, from 1
     */
    List<Inner> of(ViewRootImpl root, long window, long picture) {
        // Each tells its view root that it wants to hear of the window's surface.
        List<SurfaceView> views = new ArrayList<>();
        for (Object one : TOLD_OF_SURFACE.get(root)) {
            if (one instanceof SurfaceView view) {
                views.add(view);
            }
        }
        if (views.isEmpty()) {
            return List.of();
        }
        views.sort(Comparator.comparingInt(ORDER::get));
        List<Inner> found = new ArrayList<>();
        for (SurfaceView view : views) {
            BLASTBufferQueue queue = QUEUE.get(view);
            Move at = view.isHardwareAccelerated()
                    ? places.computeIfAbsent(view, Places::new).in(window, picture)
                    : now(view, root);
            if (queue != null && queue.mNativeObject != 0 && at.place != null && !at.place.isEmpty()) {
                found.add(new Inner(queue.mNativeObject, ORDER.get(view) < 0,
                        (FLAGS.get(view) & SurfaceControl.OPAQUE) != 0, at.place, at.seen));
            }
        }
        return found;
    }

    /** Drawn by the processor, on this thread: the picture shows the view where it is. */
    private static Move now(SurfaceView view, ViewRootImpl root) {
        int[] corner = new int[2];
        view.getLocationInSurface(corner);
        Rect place = new Rect(0, 0, view.getWidth(), view.getHeight());
        Rect seen = new Rect();
        boolean any = view.isShown() && view.getGlobalVisibleRect(seen);
        place.offsetTo(corner[0], corner[1]);
        // The visible part is told in the window without the room for its shadow.
        int[] inWindow = new int[2];
        view.getLocationInWindow(inWindow);
        seen.offset(corner[0] - inWindow[0], corner[1] - inWindow[1]);
        return new Move(0, any ? place : null, seen);
    }

    /**
     * Where one view is in each of its window's pictures. The main thread may be laying out a later one
     * already while a picture is shown, so the render thread's word counts, as on a phone.
     */
    private static final class Places implements RenderNode.PositionUpdateListener {
        private final ArrayDeque<Move> moves = new ArrayDeque<>();
        private Move last;
        private long window;

        Places(SurfaceView view) {
            // Until the render thread draws the window again and tells.
            Rect place = new Rect(view.getSurfaceRenderPosition());
            last = new Move(0, place, place);
            NODE.get(view).addPositionUpdateListener(this);
            view.invalidate();
        }

        synchronized Move in(long shown, long picture) {
            if (shown != window) {
                // A new surface counts its pictures from 1 again: what came before it is over.
                window = shown;
                long before = Long.MAX_VALUE;
                int old = 0;
                int at = 0;
                for (Move move : moves) {
                    if (move.picture < before && at > 0) {
                        old = at;
                    }
                    before = move.picture;
                    at++;
                }
                for (int i = 0; i < old; i++) {
                    last = moves.remove();
                }
            }
            while (!moves.isEmpty() && moves.peek().picture <= picture) {
                last = moves.remove();
            }
            return last;
        }

        // From here on: on the render thread.

        @Override
        public synchronized void positionChanged(long picture, int left, int top, int right, int bottom) {
            Rect place = new Rect(left, top, right, bottom);
            moves.add(new Move(picture, place, place));
        }

        @Override
        public void positionChanged(long picture, int left, int top, int right, int bottom, int clipLeft,
                int clipTop, int clipRight, int clipBottom, int width, int height, boolean unclipped) {
            positionChanged(picture, left, top, right, bottom, clipLeft, clipTop, clipRight, clipBottom,
                    width, height, unclipped, false);
        }

        /**
         * The one that Android calls. The jar we compile against is older and has only the one above, so no
         * {@code @Override}: if Android's changed again, nothing would be cut off any more, which
         * tests/desk/test_surfaces.py sees.
         */
        public synchronized void positionChanged(long picture, int left, int top, int right, int bottom,
                int clipLeft, int clipTop, int clipRight, int clipBottom, int width, int height,
                boolean unclipped, boolean turned) {
            Rect place = new Rect(left, top, right, bottom);
            Rect seen = place;
            // The clip is told in the view's own measure. One that is turned has no upright clip.
            if (!unclipped && !turned && width > 0 && height > 0) {
                float across = place.width() / (float) width;
                float down = place.height() / (float) height;
                seen = new Rect(left + Math.round(clipLeft * across), top + Math.round(clipTop * down),
                        left + Math.round(clipRight * across), top + Math.round(clipBottom * down));
            }
            moves.add(new Move(picture, place, seen));
        }

        @Override
        public synchronized void positionLost(long picture) {
            // 0 when no picture is being drawn: then it goes with the last that was.
            long when = picture > 0 ? picture : moves.isEmpty() ? 0 : moves.getLast().picture;
            moves.add(new Move(when, null, null));
        }
    }
}
