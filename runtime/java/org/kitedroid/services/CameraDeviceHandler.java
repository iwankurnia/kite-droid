package org.kitedroid.services;

import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.ICameraDeviceUser;
import android.hardware.camera2.impl.CameraMetadataNative;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.params.SessionConfiguration;
import android.hardware.camera2.utils.OutputAndInputStreamIds;
import android.hardware.camera2.utils.SessionConfigurationAndStreamIds;
import android.hardware.camera2.utils.SubmitInfo;
import android.hardware.common.fmq.MQDescriptor;
import org.kitedroid.camera.Session;

/** One open camera, as Camera2 calls it. */
final class CameraDeviceHandler extends Handler {
    private static final int NO_INPUT = -1;

    private final Session session;

    CameraDeviceHandler(Session session) {
        super(ICameraDeviceUser.class);
        this.session = session;
    }

    /** Android wants one, although there is no second process to send results to (camera/NoQueue.java). */
    MQDescriptor<Byte, Byte> getCaptureResultMetadataQueue() {
        return new MQDescriptor<>();
    }

    void disconnect() {
        session.disconnect();
    }

    SubmitInfo submitRequest(CaptureRequest request, boolean repeating) {
        return session.submit(new CaptureRequest[] {request}, repeating);
    }

    SubmitInfo submitRequestList(CaptureRequest[] requests, boolean repeating) {
        return session.submit(requests, repeating);
    }

    long cancelRequest(int request) {
        return session.cancel(request);
    }

    void beginConfigure() {}

    /** Gives the streams that could be handed to a service later: none. */
    int[] endConfigure(int mode) {
        session.configured();
        return new int[0];
    }

    boolean isSessionConfigurationSupported(SessionConfiguration configuration) {
        return configuration.getInputConfiguration() == null;
    }

    void deleteStream(int stream) {
        session.remove(stream);
    }

    int createStream(OutputConfiguration output) {
        return session.add(output);
    }

    OutputAndInputStreamIds configureStreams(SessionConfigurationAndStreamIds wanted) {
        for (int stream : wanted.deletedStreamIds == null ? new int[0] : wanted.deletedStreamIds) {
            session.remove(stream);
        }
        OutputAndInputStreamIds made = new OutputAndInputStreamIds();
        made.outputStreamIds = wanted.sessionConfigurationDelta == null
                ? new int[0]
                : wanted.sessionConfigurationDelta.getOutputConfigurations().stream()
                        .mapToInt(session::add).toArray();
        made.inputStreamId = NO_INPUT;
        made.offlineStreamIds = new int[0];
        session.configured();
        return made;
    }

    CameraMetadataNative createDefaultRequest(int template) {
        return session.request(template);
    }

    CameraMetadataNative getCameraInfo() {
        return session.facts();
    }

    void waitUntilIdle() {
        session.waitUntilIdle();
    }

    long flush() {
        return session.flush();
    }

    void prepare(int stream) {
        session.prepared(stream);
    }

    void prepare2(int most, int stream) {
        session.prepared(stream);
    }

    void tearDown(int stream) {}

    void updateOutputConfiguration(int stream, OutputConfiguration output) {
        session.change(stream, output);
    }

    void finalizeOutputConfigurations(int stream, OutputConfiguration output) {
        session.change(stream, output);
    }

    void updateOutputConfigurations(int[] streams, OutputConfiguration[] outputs) {
        for (int i = 0; i < streams.length; i++) {
            session.change(streams[i], outputs[i]);
        }
    }

    void setCameraAudioRestriction(int mode) {}

    int getGlobalAudioRestriction() {
        return 0;
    }

    boolean isPrimaryClient() {
        return true;
    }
}
