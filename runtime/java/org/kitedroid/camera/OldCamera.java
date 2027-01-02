package org.kitedroid.camera;

import android.Manifest;
import android.app.ActivityThread;
import android.content.pm.PackageManager;
import android.content.res.CameraCompatibilityInfo;
import android.graphics.SurfaceTexture;
import android.hardware.Camera;
import android.hardware.camera2.CameraMetadata;
import android.os.Parcel;
import android.util.Log;
import android.util.Size;
import android.view.Surface;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.ArrayDeque;
import java.util.Collections;
import java.util.List;
import java.util.Map;
import java.util.WeakHashMap;
import org.kitedroid.Hidden;

/** android.hardware.Camera's native methods: the first camera interface, on the same cameras as Camera2. */
@SuppressWarnings("deprecation")
public final class OldCamera implements Cameras.Receiver {
    private static final String TAG = "kite-droid";

    /** Camera.CAMERA_MSG_* */
    private static final int ERROR = 1;
    private static final int SHUTTER = 2;
    private static final int FOCUS = 4;
    private static final int FRAME = 0x10;
    private static final int POSTVIEW = 0x40;
    private static final int RAW = 0x80;
    private static final int JPEG = 0x100;
    /** Camera.CAMERA_ERROR_* */
    private static final int ERROR_EVICTED = 2;
    private static final int ERROR_SERVER_DIED = 100;
    /** What native_setup answers: -errno. */
    private static final int NO_CAMERA = -19;
    private static final int NOT_ALLOWED = -13;

    private static final Map<Object, OldCamera> OPEN = Collections.synchronizedMap(new WeakHashMap<>());
    private static final Hidden.Method<Camera, Void> POST = Hidden.method(Camera.class, "postEventFromNative",
            Object.class, int.class, int.class, int.class, Object.class);

    private final Object weak;
    private final Eye eye;
    private final Runnable evicted = () -> lost(ERROR_EVICTED);
    private final OldParameters parameters;
    private final ArrayDeque<byte[]> spare = new ArrayDeque<>();
    private Surface window;
    /** The surface is one that we made, of a texture of the app's. */
    private boolean ours;
    private Target shown;
    private Target recorded;
    private int turn;
    private boolean on;
    private boolean frames;
    private boolean intoSpare;
    /** Which messages the app wants of the photo it has asked for, or -1. */
    private int photo = -1;
    private Cameras.Stream stream;
    private ByteBuffer pixels = ByteBuffer.allocateDirect(0);

    private OldCamera(Object weak, Eye eye) {
        this.weak = weak;
        this.eye = eye;
        parameters = new OldParameters(eye);
    }

    private static OldCamera of(Object camera) {
        OldCamera found = OPEN.get(camera);
        if (found == null) {
            throw new RuntimeException("Camera is being used after Camera.release() was called");
        }
        return found;
    }

    // --- which there are ---

    public static int _getNumberOfCameras(Object type, Parcel who, int device) {
        return Cameras.all().size();
    }

    public static void _getCameraInfo(Object type, int id, CameraCompatibilityInfo how, Parcel who,
            int device, Camera.CameraInfo into) {
        List<Eye> all = Cameras.all();
        if (id < 0 || id >= all.size()) {
            throw new RuntimeException("there is no camera " + id);
        }
        // This interface knows two kinds. Android calls one at a cable a front camera too.
        into.facing = all.get(id).facing() == CameraMetadata.LENS_FACING_BACK
                ? Camera.CameraInfo.CAMERA_FACING_BACK
                : Camera.CameraInfo.CAMERA_FACING_FRONT;
        into.orientation = 0;
        into.canDisableShutterSound = true;
    }

    // --- one of them ---

    public static int native_setup(Object self, Object weak, int id, CameraCompatibilityInfo how,
            boolean slow, Parcel who, int device) {
        if (ActivityThread.currentApplication().checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            return NOT_ALLOWED;
        }
        List<Eye> all = Cameras.all();
        if (id < 0 || id >= all.size()) {
            return NO_CAMERA;
        }
        OldCamera camera = new OldCamera(weak, all.get(id));
        Held.take(camera.eye.id(), camera.evicted);
        OPEN.put(self, camera);
        return 0;
    }

    public static void native_release(Object self) {
        OldCamera camera = OPEN.remove(self);
        if (camera != null) {
            Held.give(camera.eye.id(), camera.evicted);
            camera.shut();
        }
    }

    public static String native_getParameters(Object self) {
        return of(self).parameters.toString();
    }

    public static void native_setParameters(Object self, String given) {
        of(self).parameters.set(given);
    }

    public static void setPreviewSurface(Object self, Surface surface) throws IOException {
        if (surface != null && !surface.isValid()) {
            throw new IOException("the surface for the camera's picture is gone");
        }
        of(self).show(surface, false);
    }

    public static void setPreviewTexture(Object self, SurfaceTexture texture) {
        of(self).show(texture == null ? null : new Surface(texture), true);
    }

    public static void startPreview(Object self) {
        of(self).start();
    }

    public static void _stopPreview(Object self) {
        of(self).stop();
    }

    public static boolean previewEnabled(Object self) {
        OldCamera camera = of(self);
        synchronized (camera) {
            return camera.on;
        }
    }

    // T73: the image's own shape; the jar's has no `byApp`.
    public static void setHasPreviewCallback(Object self, boolean wanted, boolean intoSpare, boolean byApp) {
        OldCamera camera = of(self);
        synchronized (camera) {
            camera.frames = wanted;
            camera.intoSpare = intoSpare;
        }
    }

    public static void _addCallbackBuffer(Object self, byte[] buffer, int message) {
        OldCamera camera = of(self);
        if (message == FRAME) {
            synchronized (camera) {
                camera.spare.add(buffer);
            }
        }
    }

    /** Everything is in focus, always. */
    public static void native_autoFocus(Object self) {
        of(self).tell(FOCUS, 1, null);
    }

    public static void native_takePicture(Object self, int messages) {
        OldCamera camera = of(self);
        synchronized (camera) {
            if (!camera.on) {
                throw new RuntimeException("takePicture failed: the preview is not running");
            }
            camera.photo = messages;
        }
    }

    public static void setDisplayOrientation(Object self, int degrees) {
        if (degrees < 0 || degrees > 270 || degrees % 90 != 0) {
            throw new RuntimeException("set display orientation failed: " + degrees);
        }
        OldCamera camera = of(self);
        synchronized (camera) {
            camera.turn = degrees;
            if (camera.shown != null) {
                camera.reopen();
            }
        }
    }

    public static boolean _enableShutterSound(Object self, boolean on) {
        return true;
    }

    public static void startSmoothZoom(Object self, int value) {
        throw new IllegalArgumentException("the camera has no smooth zoom");
    }

    public static void _startFaceDetection(Object self, int kind) {
        throw new IllegalArgumentException("the camera does not look for faces");
    }

    /** What the recorder takes as its picture from now on; null when it has ended. */
    public static void record(Camera self, Surface into, int width, int height) {
        OldCamera camera = OPEN.get(self);
        if (camera == null) {
            return;
        }
        synchronized (camera) {
            if (camera.recorded != null) {
                camera.recorded.leave();
            }
            camera.recorded = into == null ? null : Target.open(into, new Size(width, height));
        }
        if (into != null) {
            camera.start();
        }
    }

    private synchronized void show(Surface surface, boolean made) {
        if (shown != null) {
            shown.leave();
            shown = null;
        }
        if (ours && window != null) {
            window.release();
        }
        window = surface;
        ours = made;
        if (on) {
            reopen();
        }
    }

    private synchronized void reopen() {
        if (shown != null) {
            shown.leave();
            shown = null;
        }
        if (window != null) {
            Size size = parameters.size(OldParameters.PREVIEW);
            // Turned, the picture is as high as it was wide.
            shown = Target.open(window, turn % 180 == 0 ? size : new Size(size.getHeight(), size.getWidth()));
            if (shown == null) {
                Log.w(TAG, "the camera's window is gone, or something else draws into it");
            }
        }
    }

    private synchronized void start() {
        if (on) {
            return;
        }
        Size preview = parameters.size(OldParameters.PREVIEW);
        Size picture = parameters.size(OldParameters.PICTURE);
        reopen();
        // Large enough for a photo as well: a camera that changes its size is dark for a while.
        Eye.Mode mode = eye.forSize(Math.max(preview.getWidth(), picture.getWidth()),
                Math.max(preview.getHeight(), picture.getHeight()), Facts.rate(eye));
        try {
            stream = Cameras.open(eye, mode, Facts.rate(eye), this);
            on = true;
        } catch (IOException error) {
            throw new RuntimeException("startPreview failed: " + error.getMessage(), error);
        }
    }

    private synchronized void stop() {
        on = false;
        photo = -1;
        if (stream != null) {
            stream.close();
            stream = null;
        }
    }

    private synchronized void shut() {
        stop();
        show(null, false);
        if (recorded != null) {
            recorded.leave();
            recorded = null;
        }
    }

    private void lost(int why) {
        shut();
        tell(ERROR, why, null);
    }

    private void tell(int what, int first, Object about) {
        POST.call(null, weak, what, first, 0, about);
    }

    // --- what the camera says, on the cameras' thread ---

    @Override
    public void closed(int error) {
        Log.i(TAG, "the camera was closed: " + android.system.Os.strerror(error));
        lost(error == android.system.OsConstants.EIO ? ERROR_SERVER_DIED : ERROR_EVICTED);
    }

    @Override
    public void picture(Picture picture) {
        Target window;
        Target recorder;
        int wanted;
        boolean mirror = eye.facing() == CameraMetadata.LENS_FACING_FRONT;
        Framing framing = Framing.zoomed(parameters.zoom());
        synchronized (this) {
            if (!on) {
                return;
            }
            window = shown;
            recorder = recorded;
            wanted = photo;
            photo = -1;
        }
        if (window != null) {
            window.show(picture, framing, mirror, turn);
        }
        if (recorder != null) {
            recorder.show(picture, framing, false, 0);
        }
        frame(picture, framing);
        if (wanted >= 0) {
            photo(picture, framing, wanted);
        }
    }

    private void frame(Picture picture, Framing framing) {
        Size size = parameters.size(OldParameters.PREVIEW);
        boolean apart = parameters.planesApart();
        int bytes = OldPixels.bytes(size, apart);
        byte[] into;
        synchronized (this) {
            if (!frames) {
                return;
            }
            into = intoSpare ? spare.poll() : new byte[bytes];
            if (!intoSpare) {
                // Android asks for each one anew, when it has given the last to the app.
                frames = false;
            }
        }
        if (into == null || into.length < bytes) {
            return;
        }
        int room = size.getWidth() * size.getHeight() * 3 / 2;
        if (pixels.capacity() != room) {
            pixels = ByteBuffer.allocateDirect(room);
        }
        Framing part = framing.fitted(picture.width(), picture.height(), size.getWidth(), size.getHeight());
        if (Pictures.nativeCopy(
                picture.handle(), part.words(), pixels, size.getWidth(), size.getHeight(), 0) == 0) {
            OldPixels.arrange(pixels, size, apart, into);
            tell(FRAME, 0, into);
        }
    }

    private void photo(Picture picture, Framing framing, int wanted) {
        Size size = parameters.size(OldParameters.PICTURE);
        Photo taken = Photo.of(picture, framing, size.getWidth(), size.getHeight(), parameters.turn());
        int quality = parameters.quality();
        // As on a phone, the preview stops with the photo.
        stop();
        for (int message : new int[] {SHUTTER, RAW, POSTVIEW}) {
            if ((wanted & message) != 0) {
                tell(message, 0, null);
            }
        }
        if (taken == null) {
            tell(JPEG, 0, null);
        } else {
            Photo.later(() -> tell(JPEG, 0, taken.file(quality)));
        }
    }
}
