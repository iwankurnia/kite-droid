package org.kitedroid.camera;

import android.graphics.Rect;
import android.hardware.camera2.CameraMetadataInfo;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.ICameraDeviceCallbacks;
import android.hardware.camera2.impl.CameraMetadataNative;
import android.hardware.camera2.impl.CaptureResultExtras;
import android.hardware.camera2.impl.MultiResConcurrentReadersStartInfo;
import android.hardware.camera2.impl.PhysicalCaptureResultInfo;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.utils.SubmitInfo;
import android.os.Handler;
import android.os.Looper;
import android.os.RemoteException;
import android.os.ServiceSpecificException;
import android.system.OsConstants;
import android.util.Log;
import android.util.Range;
import android.util.Size;
import android.view.Surface;
import java.io.IOException;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.TimeUnit;
import org.kitedroid.Hidden;

/**
 * One open camera of Camera2: what a phone's camera service does for it. The app's requests wait here, and
 * each picture that comes answers one of them. The camera films only while there is something to answer.
 */
public final class Session implements Cameras.Receiver {
    private static final String TAG = "kite-droid";

    /** ICameraDeviceCallbacks.ERROR_* */
    private static final int ERROR_DISCONNECTED = 0;
    private static final int ERROR_DEVICE = 1;
    private static final int ERROR_BUFFER = 5;
    private static final int ERROR_DISABLED = 6;
    /** ICameraService.ERROR_* */
    private static final int NO_CAMERA = 4;
    private static final int BAD_ARGUMENT = 3;

    private static final int NO_FRAME = -1;
    private static final int TRIGGER_START = 1;
    private static final int CONVERGED = 2;
    private static final int FOCUSED_LOCKED = 4;
    /** An app that changes what it asks for stops and starts within this; the camera's light stays on. */
    private static final long IDLE_NS = TimeUnit.MILLISECONDS.toNanos(700);
    private static final long PATIENCE_MS = 2000;
    private static final long ALMOST_A_SECOND_NS = 900_000_000L;

    /** One request, or one of several sent together. */
    private record Shot(int request, int place, CameraMetadataNative settings, int[] streams, int[] surfaces,
            boolean again) {}

    private static final Hidden.Field<CaptureResultExtras, MultiResConcurrentReadersStartInfo[]>
            READERS_TOGETHER = Hidden.field(CaptureResultExtras.class, "multiResConcurrentReadersStartInfo");

    private final Eye eye;
    private final ICameraDeviceCallbacks app;
    private final Runnable evicted = this::evicted;
    private final Map<Integer, List<Target>> outputs = new TreeMap<>();
    private final ArrayDeque<Shot> once = new ArrayDeque<>();
    private List<Shot> again = List.of();
    private int nextAgain;
    private long lastAgain = NO_FRAME;
    private int lastRequest = -1;
    private int lastOutput = -1;
    private long frame;
    private Cameras.Stream stream;
    private Eye.Mode filming;
    /** Since when there has been nothing to do, or 0. */
    private long idle;
    private boolean idleTold = true;
    private boolean busy;
    private long lastShown;
    private boolean over;

    private Session(Eye eye, ICameraDeviceCallbacks app) {
        this.eye = eye;
        this.app = app;
    }

    public static Session open(String id, ICameraDeviceCallbacks app) {
        Session session = new Session(Cameras.called(id), app);
        Held.take(id, session.evicted);
        return session;
    }

    // --- the app's calls ---

    public void disconnect() {
        Held.give(eye.id(), evicted);
        shut();
    }

    public int add(OutputConfiguration output) {
        List<Target> targets = open(output);
        synchronized (this) {
            mustBeOpen();
            outputs.put(++lastOutput, targets);
            return lastOutput;
        }
    }

    public void remove(int output) {
        List<Target> targets;
        synchronized (this) {
            targets = outputs.remove(output);
        }
        if (targets != null) {
            targets.forEach(Target::leave);
        }
    }

    /** Another surface for an output there is, or the one that it did not have yet. */
    public void change(int output, OutputConfiguration now) {
        List<Target> before;
        synchronized (this) {
            before = outputs.get(output);
        }
        if (before == null) {
            throw new ServiceSpecificException(BAD_ARGUMENT, "there is no output " + output);
        }
        // Those that stay would otherwise be taken already.
        before.forEach(Target::leave);
        List<Target> targets = open(now);
        synchronized (this) {
            outputs.put(output, targets);
        }
    }

    /** The outputs are as the app wants them. What was filmed for others may be of the wrong size. */
    public void configured() {
        synchronized (this) {
            mustBeOpen();
            if (stream != null && !wanted().equals(filming)) {
                stream.close();
                stream = null;
            }
        }
    }

    public SubmitInfo submit(CaptureRequest[] requests, boolean repeating) {
        synchronized (this) {
            mustBeOpen();
            int id = ++lastRequest;
            List<Shot> shots = new ArrayList<>();
            for (CaptureRequest request : requests) {
                // Android empties these as soon as the call returns.
                shots.add(new Shot(id, shots.size(), request.getNativeCopy(), request.getStreamIds().clone(),
                        request.getSurfaceIds().clone(), repeating));
            }
            long last;
            if (repeating) {
                last = lastAgain;
                lastAgain = NO_FRAME;
                again = shots;
                nextAgain = 0;
            } else {
                once.addAll(shots);
                last = frame + once.size() - 1;
            }
            idle = 0;
            idleTold = false;
            film();
            return new SubmitInfo(id, last);
        }
    }

    /** The number of the last picture that the repeated request got. */
    public synchronized long cancel(int request) {
        if (over) {
            // Android's own half tidies up after the camera has gone.
            return frame - 1;
        }
        if (again.isEmpty() || again.get(0).request() != request) {
            throw new ServiceSpecificException(BAD_ARGUMENT, "request " + request + " does not repeat");
        }
        return stopAgain();
    }

    public synchronized long flush() {
        once.clear();
        stopAgain();
        return frame - 1;
    }

    public synchronized void waitUntilIdle() {
        long until = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(PATIENCE_MS);
        try {
            while (!over && stream != null && (busy || !once.isEmpty())) {
                long left = TimeUnit.NANOSECONDS.toMillis(until - System.nanoTime());
                if (left <= 0) {
                    throw new ServiceSpecificException(10, "the camera is still busy");
                }
                wait(left);
            }
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
    }

    /** There is nothing to make ready: a surface makes its buffers as they are needed. */
    public void prepared(int output) {
        new Handler(Looper.getMainLooper()).post(() -> {
            try {
                app.onPrepared(output);
            } catch (RemoteException error) {
                Log.w(TAG, "the app did not hear that an output is ready", error);
            }
        });
    }

    public CameraMetadataNative facts() {
        return Facts.of(eye.id());
    }

    public CameraMetadataNative request(int template) {
        return Facts.request(eye.id(), template);
    }

    private long stopAgain() {
        long last = lastAgain;
        again = List.of();
        lastAgain = NO_FRAME;
        return last;
    }

    private void mustBeOpen() {
        if (over) {
            throw new ServiceSpecificException(NO_CAMERA, "the camera is closed");
        }
    }

    private List<Target> open(OutputConfiguration output) {
        List<Target> targets = new ArrayList<>();
        // None for an output whose surface comes later.
        for (Surface surface : output.getSurfaces()) {
            Target target = surface.isValid() ? Target.open(surface, Target.sizeFor(surface, eye)) : null;
            if (target == null) {
                targets.forEach(Target::leave);
                throw new ServiceSpecificException(
                        BAD_ARGUMENT, "the surface is gone, or something else draws into it");
            }
            targets.add(target);
        }
        return targets;
    }

    /** The camera's own size that serves all outputs. */
    private Eye.Mode wanted() {
        int width = 0;
        int height = 0;
        for (List<Target> targets : outputs.values()) {
            for (Target target : targets) {
                width = Math.max(width, target.width);
                height = Math.max(height, target.height);
            }
        }
        return eye.forSize(width, height, Facts.rate(eye));
    }

    private void film() {
        if (stream != null) {
            return;
        }
        filming = wanted();
        try {
            stream = Cameras.open(eye, filming, Facts.rate(eye), this);
        } catch (IOException error) {
            throw new ServiceSpecificException(NO_CAMERA, error.getMessage());
        }
    }

    // --- what the camera says, on the cameras' thread ---

    @Override
    public void picture(Picture picture) {
        Shot shot;
        long number;
        List<Target> into = new ArrayList<>();
        List<Integer> numbers = new ArrayList<>();
        boolean nowIdle = false;
        synchronized (this) {
            shot = next(picture.ns());
            if (shot == null && once.isEmpty() && again.isEmpty()) {
                nowIdle = !idleTold;
                idleTold = true;
                rest(picture.ns());
            }
            busy = shot != null;
            number = shot == null ? NO_FRAME : frame++;
            if (shot != null && shot.again()) {
                lastAgain = number;
            }
            for (int i = 0; shot != null && i < shot.streams().length; i++) {
                List<Target> targets = outputs.getOrDefault(shot.streams()[i], List.of());
                int which = i < shot.surfaces().length ? shot.surfaces()[i] : 0;
                if (which < targets.size()) {
                    into.add(targets.get(which));
                    numbers.add(shot.streams()[i]);
                }
            }
        }
        try {
            if (nowIdle) {
                app.onDeviceIdle();
            }
            if (shot != null) {
                answer(shot, number, picture, into, numbers);
            }
        } catch (RemoteException error) {
            Log.w(TAG, "the app did not take the camera's answer", error);
        } finally {
            synchronized (this) {
                busy = false;
                notifyAll();
            }
        }
    }

    @Override
    public void closed(int error) {
        synchronized (this) {
            stream = null;
            if (over) {
                return;
            }
        }
        Log.i(TAG, "the camera was closed: " + android.system.Os.strerror(error));
        fail(error == OsConstants.EACCES || error == OsConstants.EPERM ? ERROR_DISABLED
                : error == OsConstants.EIO || error == OsConstants.ETIME ? ERROR_DEVICE : ERROR_DISCONNECTED);
    }

    private void evicted() {
        fail(ERROR_DISCONNECTED);
    }

    private void fail(int code) {
        Held.give(eye.id(), evicted);
        shut();
        try {
            app.onDeviceError(code, extras(NO_FRAME, 0, NO_FRAME, NO_FRAME, NO_FRAME));
        } catch (RemoteException error) {
            Log.w(TAG, "the app did not hear that the camera is closed", error);
        }
    }

    private void shut() {
        List<Target> left = new ArrayList<>();
        synchronized (this) {
            over = true;
            once.clear();
            again = List.of();
            outputs.values().forEach(left::addAll);
            outputs.clear();
            if (stream != null) {
                stream.close();
                stream = null;
            }
            notifyAll();
        }
        left.forEach(Target::leave);
    }

    /** The request that this picture answers, if any. */
    private Shot next(long ns) {
        Shot shot = once.poll();
        if (shot != null || again.isEmpty()) {
            return shot;
        }
        shot = again.get(nextAgain % again.size());
        Range<Integer> rate = shot.settings().get(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE);
        // A slower camera was asked for than this one films. A tenth less, for no camera is punctual.
        if (rate != null && rate.getUpper() > 0 && (ns - lastShown) * rate.getUpper() < ALMOST_A_SECOND_NS) {
            return null;
        }
        lastShown = ns;
        nextAgain++;
        return shot;
    }

    /** Nothing to do. After a short while the camera is closed; its own pictures are the clock. */
    private void rest(long ns) {
        if (idle == 0) {
            idle = ns;
        } else if (ns - idle > IDLE_NS && stream != null) {
            stream.close();
            stream = null;
        }
    }

    private void answer(Shot shot, long number, Picture picture, List<Target> into, List<Integer> numbers)
            throws RemoteException {
        CameraMetadataNative settings = shot.settings();
        boolean focus = is(settings.get(CaptureRequest.CONTROL_AF_TRIGGER), TRIGGER_START);
        boolean light = is(settings.get(CaptureRequest.CONTROL_AE_PRECAPTURE_TRIGGER), TRIGGER_START);
        // As Android's own service numbers them: each trigger has its request's.
        CaptureResultExtras extras = extras(shot.request(), shot.place(), number,
                focus ? shot.request() + 1 : 0, light ? shot.request() + 1 : 0);
        app.onCaptureStarted(extras, picture.ns());
        Framing framing = framing(settings);
        for (int i = 0; i < into.size(); i++) {
            Target target = into.get(i);
            CaptureResultExtras lost = lost(shot, number, numbers.get(i));
            if (target.kind == Pictures.BYTES) {
                photo(target, picture, framing, settings, lost);
            } else if (!target.show(picture, framing, eye.facing() == 0, 0)) {
                app.onDeviceError(ERROR_BUFFER, lost);
            }
        }
        app.onResultReceived(CameraMetadataInfo.metadata(result(settings, picture.ns(), focus)), extras,
                new PhysicalCaptureResultInfo[0]);
    }

    private void photo(Target target, Picture picture, Framing framing, CameraMetadataNative settings,
            CaptureResultExtras lost) throws RemoteException {
        Integer turn = settings.get(CaptureRequest.JPEG_ORIENTATION);
        Byte quality = settings.get(CaptureRequest.JPEG_QUALITY);
        Photo photo = Photo.of(picture, framing, target.width, target.height, turn == null ? 0 : turn);
        if (photo == null) {
            app.onDeviceError(ERROR_BUFFER, lost);
            return;
        }
        target.expect();
        long ns = picture.ns();
        Photo.later(() -> {
            if (!target.give(photo.file(quality == null ? 92 : quality), ns)) {
                try {
                    app.onDeviceError(ERROR_BUFFER, lost);
                } catch (RemoteException error) {
                    Log.w(TAG, "the app did not hear of a lost photo", error);
                }
            }
        });
    }

    private Framing framing(CameraMetadataNative settings) {
        Float zoom = settings.get(CaptureRequest.CONTROL_ZOOM_RATIO);
        Rect part = settings.get(CaptureRequest.SCALER_CROP_REGION);
        Rect whole = Facts.whole(eye);
        Framing near = Framing.zoomed(zoom == null ? 1 : zoom);
        return part == null || part.isEmpty() || part.equals(whole)
                ? near
                : Framing.of(part, whole.width(), whole.height()).in(near);
    }

    private static CameraMetadataNative result(CameraMetadataNative settings, long ns, boolean focus) {
        CameraMetadataNative result = new CameraMetadataNative(settings);
        result.set(CaptureResult.SENSOR_TIMESTAMP, ns);
        result.set(CaptureResult.CONTROL_AE_STATE, CONVERGED);
        result.set(CaptureResult.CONTROL_AWB_STATE, CONVERGED);
        result.set(CaptureResult.CONTROL_AF_STATE, focus ? FOCUSED_LOCKED : 0);
        result.set(CaptureResult.LENS_STATE, 0);
        result.set(CaptureResult.FLASH_STATE, 0);
        result.set(CaptureResult.REQUEST_PIPELINE_DEPTH, (byte) 1);
        return result;
    }

    private static boolean is(Integer value, int wanted) {
        return value != null && value == wanted;
    }

    private static CaptureResultExtras extras(int request, int place, long number, int focus, int light) {
        CaptureResultExtras extras = new CaptureResultExtras(
                request, place, focus, light, number, 1, -1, null, number - 1, -1, -1, false, 0);
        // Its constructor leaves this out, and CameraDeviceImpl counts them all the same.
        READERS_TOGETHER.set(extras, new MultiResConcurrentReadersStartInfo[0]);
        return extras;
    }

    private static CaptureResultExtras lost(Shot shot, long number, int output) {
        return new CaptureResultExtras(
                shot.request(), shot.place(), 0, 0, number, 1, output, null, number - 1, -1, -1, false, 0);
    }
}
