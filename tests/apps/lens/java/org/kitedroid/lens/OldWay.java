package org.kitedroid.lens;

import static org.kitedroid.lens.MainActivity.say;

import android.app.Activity;
import android.graphics.BitmapFactory;
import android.hardware.Camera;
import android.media.MediaMetadataRetriever;
import android.media.MediaRecorder;
import android.os.Handler;
import android.os.Looper;
import android.view.SurfaceHolder;
import java.io.File;
import java.io.IOException;

/** android.hardware.Camera, and a film by MediaRecorder from it. */
@SuppressWarnings("deprecation")
final class OldWay {
    private final Activity activity;
    private final SurfaceHolder screen;
    private Camera camera;
    private int frames;

    OldWay(Activity activity, SurfaceHolder screen) {
        this.activity = activity;
        this.screen = screen;
    }

    void start(String plan) throws IOException {
        Camera.CameraInfo about = new Camera.CameraInfo();
        Camera.getCameraInfo(0, about);
        camera = Camera.open(0);
        Camera.Parameters wanted = camera.getParameters();
        say("old " + Camera.getNumberOfCameras() + " facing " + about.facing + " focus "
                + wanted.getFocusMode()
                + " flash " + wanted.getSupportedFlashModes());
        camera.setErrorCallback((code, from) -> say("error " + code));
        wanted.setPreviewSize(640, 360);
        wanted.setPictureSize(1920, 1080);
        camera.setParameters(wanted);
        camera.setPreviewDisplay(screen);
        camera.setPreviewCallback((data, from) -> frame(data));
        camera.startPreview();
    }

    private void frame(byte[] data) {
        if (++frames != 10) {
            return;
        }
        say("frame " + data.length + " " + Colours.of(640, 360, (x, y) -> {
            int colours = 640 * 360 + y / 2 * 640 + x / 2 * 2;
            return Colours.rgb(data[y * 640 + x], data[colours + 1], data[colours]);
        }));
        camera.autoFocus((good, from) -> camera.takePicture(() -> say("shutter"), null, (file, of) -> {
            say("photo " + file.length + " "
                    + Colours.of(BitmapFactory.decodeByteArray(file, 0, file.length)));
            camera.startPreview();
            try {
                film();
            } catch (IOException error) {
                say("failed: " + error);
            }
        }));
    }

    private void film() throws IOException {
        File file = new File(activity.getDataDir(), "film.mp4");
        camera.unlock();
        MediaRecorder recorder = new MediaRecorder(activity);
        recorder.setCamera(camera);
        recorder.setVideoSource(MediaRecorder.VideoSource.CAMERA);
        recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
        recorder.setVideoEncoder(MediaRecorder.VideoEncoder.H264);
        recorder.setVideoSize(1280, 720);
        recorder.setVideoFrameRate(30);
        recorder.setVideoEncodingBitRate(4_000_000);
        recorder.setOutputFile(file.getPath());
        recorder.prepare();
        recorder.start();
        new Handler(Looper.getMainLooper()).postDelayed(() -> {
            recorder.stop();
            recorder.release();
            MediaMetadataRetriever film = new MediaMetadataRetriever();
            film.setDataSource(file.getPath());
            say("film " + film.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION) + " "
                    + Colours.of(film.getFrameAtTime(500_000)));
            say("done");
        }, 2000);
    }
}
