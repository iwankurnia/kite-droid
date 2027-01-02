package org.kitedroid.lens;

import static org.kitedroid.lens.MainActivity.say;

import android.app.Activity;
import android.graphics.BitmapFactory;
import android.graphics.ImageFormat;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.CaptureResult;
import android.hardware.camera2.TotalCaptureResult;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Handler;
import android.os.HandlerThread;
import android.view.Surface;
import java.nio.ByteBuffer;
import java.util.List;

/** android.hardware.camera2. */
final class NewWay {
    private static final int SETTLED = 10;

    private final Activity activity;
    private final Surface screen;
    private final Handler handler;
    private ImageReader pixels;
    private ImageReader photos;
    private CameraDevice camera;
    private CameraCaptureSession session;
    private CaptureRequest.Builder preview;
    private int seen;
    private boolean zoomed;

    NewWay(Activity activity, Surface screen) {
        this.activity = activity;
        this.screen = screen;
        HandlerThread thread = new HandlerThread("lens");
        thread.start();
        handler = new Handler(thread.getLooper());
    }

    /** "all": preview, pixels, a photo and zoom; "preview": only that; "greedy": never closes a picture. */
    void start(String plan) throws CameraAccessException {
        CameraManager manager = activity.getSystemService(CameraManager.class);
        manager.registerAvailabilityCallback(new CameraManager.AvailabilityCallback() {
            @Override
            public void onCameraUnavailable(String id) {
                say("unavailable " + id);
            }
        }, handler);
        String id = manager.getCameraIdList()[0];
        CameraCharacteristics about = manager.getCameraCharacteristics(id);
        StreamConfigurationMap map = about.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
        say("camera " + id + " of " + manager.getCameraIdList().length + " facing "
                + about.get(CameraCharacteristics.LENS_FACING) + " flash "
                + about.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) + " largest "
                + map.getOutputSizes(ImageFormat.JPEG)[0] + " previews "
                + map.getOutputSizes(android.view.SurfaceHolder.class).length);
        boolean only = plan.equals("preview");
        manager.openCamera(id, new CameraDevice.StateCallback() {
            @Override
            public void onOpened(CameraDevice opened) {
                say("opened");
                camera = opened;
                try {
                    configure(only, plan.equals("greedy"));
                } catch (CameraAccessException error) {
                    say("failed: " + error);
                }
            }

            @Override
            public void onDisconnected(CameraDevice gone) {
                say("disconnected");
                gone.close();
            }

            @Override
            public void onError(CameraDevice broken, int code) {
                say("error " + code);
                broken.close();
            }
        }, handler);
    }

    @SuppressWarnings("deprecation")
    private void configure(boolean only, boolean greedy) throws CameraAccessException {
        pixels = ImageReader.newInstance(640, 360, ImageFormat.YUV_420_888, 2);
        pixels.setOnImageAvailableListener(reader -> pixels(reader, greedy), handler);
        photos = ImageReader.newInstance(1920, 1080, ImageFormat.JPEG, 2);
        photos.setOnImageAvailableListener(this::photo, handler);
        List<Surface> into = only
                ? List.of(screen)
                : List.of(screen, pixels.getSurface(), photos.getSurface());
        camera.createCaptureSession(into, new CameraCaptureSession.StateCallback() {
            @Override
            public void onConfigured(CameraCaptureSession made) {
                session = made;
                try {
                    preview = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                    preview.addTarget(screen);
                    if (!only) {
                        preview.addTarget(pixels.getSurface());
                    }
                    session.setRepeatingRequest(preview.build(), new Count(), handler);
                } catch (CameraAccessException error) {
                    say("failed: " + error);
                }
            }

            @Override
            public void onConfigureFailed(CameraCaptureSession failed) {
                say("failed: the session");
            }
        }, handler);
    }

    private final class Count extends CameraCaptureSession.CaptureCallback {
        private int shots;
        private int lost;

        @Override
        public void onCaptureCompleted(CameraCaptureSession from, CaptureRequest request,
                TotalCaptureResult got) {
            if (++shots % 30 == 0) {
                say("shots " + shots + " lost " + lost + " zoom "
                        + got.get(CaptureResult.CONTROL_ZOOM_RATIO));
            }
        }

        @Override
        public void onCaptureBufferLost(
                CameraCaptureSession from, CaptureRequest request, Surface target, long frame) {
            lost++;
        }
    }

    private void pixels(ImageReader reader, boolean greedy) {
        if (greedy && seen > 1) {
            return;
        }
        Image image = reader.acquireLatestImage();
        if (image == null) {
            return;
        }
        seen++;
        if (greedy) {
            say("held " + seen);
            return;
        }
        try (image) {
            if (seen == SETTLED) {
                say((zoomed ? "zoomed " : "pixels ") + image.getWidth() + "x" + image.getHeight() + " "
                        + Colours.of(image.getWidth(), image.getHeight(), (x, y) -> colour(image, x, y)));
                if (zoomed) {
                    say("done");
                } else {
                    take();
                }
            }
        } catch (CameraAccessException error) {
            say("failed: " + error);
        }
    }

    private static int colour(Image image, int x, int y) {
        Image.Plane[] planes = image.getPlanes();
        return Colours.rgb(at(planes[0], x, y), at(planes[1], x / 2, y / 2), at(planes[2], x / 2, y / 2));
    }

    private static int at(Image.Plane plane, int x, int y) {
        return plane.getBuffer().get(y * plane.getRowStride() + x * plane.getPixelStride());
    }

    private void take() throws CameraAccessException {
        CaptureRequest.Builder photo = camera.createCaptureRequest(CameraDevice.TEMPLATE_STILL_CAPTURE);
        photo.addTarget(screen);
        photo.addTarget(photos.getSurface());
        session.capture(photo.build(), new CameraCaptureSession.CaptureCallback() {
            @Override
            public void onCaptureCompleted(
                    CameraCaptureSession from, CaptureRequest request, TotalCaptureResult got) {
                say("taken");
            }
        }, handler);
    }

    private void photo(ImageReader reader) {
        byte[] file;
        try (Image image = reader.acquireNextImage()) {
            ByteBuffer bytes = image.getPlanes()[0].getBuffer();
            file = new byte[bytes.remaining()];
            bytes.get(file);
        }
        say("photo " + file.length + " " + Colours.of(BitmapFactory.decodeByteArray(file, 0, file.length)));
        preview.set(CaptureRequest.CONTROL_ZOOM_RATIO, 2f);
        try {
            session.setRepeatingRequest(preview.build(), new Count(), handler);
        } catch (CameraAccessException error) {
            say("failed: " + error);
        }
        zoomed = true;
        seen = 0;
    }
}
