package org.kitedroid.services;

import android.Manifest;
import android.content.AttributionSourceState;
import android.content.res.CameraCompatibilityInfo;
import android.hardware.CameraStatus;
import android.hardware.ICameraService;
import android.hardware.ICameraServiceListener;
import android.hardware.camera2.ICameraDeviceCallbacks;
import android.hardware.camera2.ICameraDeviceUser;
import android.hardware.camera2.impl.CameraMetadataNative;
import android.hardware.camera2.params.SessionConfiguration;
import android.hardware.camera2.params.VendorTagDescriptorCache;
import android.hardware.camera2.utils.ConcurrentCameraIdCombination;
import android.os.IInterface;
import android.os.Parcel;
import android.os.RemoteException;
import android.os.ServiceSpecificException;
import android.util.Log;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.function.Function;
import org.kitedroid.Hidden;
import org.kitedroid.camera.Cameras;
import org.kitedroid.camera.Facts;
import org.kitedroid.camera.Session;

/** The camera service: which cameras there are, and a {@link Session} for each that is opened. */
final class CameraHandler extends Handler {
    private static final String TAG = "kite-droid";

    /** ICameraService.ERROR_* */
    private static final int NOT_ALLOWED = 1;
    private static final int BAD_ARGUMENT = 3;
    private static final int NO_CAMERA = 4;

    private static final Hidden.Constructor<VendorTagDescriptorCache> NO_TAGS =
            Hidden.constructor(VendorTagDescriptorCache.class, Parcel.class);

    private final AppHolder app;
    private final Function<Handler, IInterface> face;
    private final List<ICameraServiceListener> listeners = new ArrayList<>();
    /** The ids that the listeners know. */
    private Set<String> told = new HashSet<>();
    private boolean watches;

    CameraHandler(AppHolder app, Function<Handler, IInterface> face) {
        super(ICameraService.class);
        this.app = app;
        this.face = face;
    }

    int getNumberOfCameras(int type, AttributionSourceState who, int devices) {
        return Cameras.ids().size();
    }

    CameraStatus[] addListener(ICameraServiceListener listener) {
        Set<String> there = ids();
        synchronized (this) {
            listeners.add(listener);
            told = there;
            if (!watches) {
                watches = true;
                Cameras.whenChanged(this::changed);
            }
        }
        return there.stream().map(CameraHandler::present).toArray(CameraStatus[]::new);
    }

    synchronized void removeListener(ICameraServiceListener listener) {
        listeners.remove(listener);
    }

    ConcurrentCameraIdCombination[] getConcurrentCameraIds() {
        return new ConcurrentCameraIdCombination[0];
    }

    boolean isHiddenPhysicalCamera(String id) {
        return false;
    }

    CameraMetadataNative getCameraCharacteristics(
            String id, int sdk, CameraCompatibilityInfo how, AttributionSourceState who, int devices) {
        mustBe(id);
        return Facts.of(id);
    }

    CameraMetadataNative getSessionCharacteristics(String id, int sdk, CameraCompatibilityInfo how,
            SessionConfiguration session, AttributionSourceState who, int devices) {
        mustBe(id);
        return Facts.of(id);
    }

    boolean isSessionConfigurationWithParametersSupported(String id, int sdk, SessionConfiguration session) {
        mustBe(id);
        return true;
    }

    CameraMetadataNative createDefaultRequest(String id, int template, AttributionSourceState who,
            int devices) {
        mustBe(id);
        return Facts.request(id, template);
    }

    VendorTagDescriptorCache getCameraVendorTagCache() {
        Parcel nothing = Parcel.obtain();
        try {
            return NO_TAGS.call(nothing);
        } finally {
            nothing.recycle();
        }
    }

    ICameraDeviceUser connectDevice(ICameraDeviceCallbacks callbacks, String id) {
        // For the app's sake: the desktop's side asks the same of its own list, and gives no picture without.
        InstalledApp held = app.get();
        if (held == null || !held.grants().holds(Manifest.permission.CAMERA)) {
            throw new ServiceSpecificException(NOT_ALLOWED, "the camera is not allowed to this app");
        }
        mustBe(id);
        return (ICameraDeviceUser) face.apply(new CameraDeviceHandler(Session.open(id, callbacks)));
    }

    void setTorchMode(String id, boolean on) {
        throw new ServiceSpecificException(BAD_ARGUMENT, "camera " + id + " has no lamp");
    }

    private static void mustBe(String id) {
        if (!Cameras.ids().contains(id)) {
            throw new ServiceSpecificException(NO_CAMERA, "there is no camera " + id);
        }
    }

    private static Set<String> ids() {
        return new HashSet<>(Cameras.ids());
    }

    private static CameraStatus present(String id) {
        CameraStatus status = new CameraStatus();
        status.cameraId = id;
        status.status = ICameraServiceListener.STATUS_PRESENT;
        status.unavailablePhysicalCameras = new String[0];
        status.clientPackage = "";
        return status;
    }

    /** On the cameras' thread. */
    private void changed() {
        Set<String> there = ids();
        List<ICameraServiceListener> all;
        Set<String> before;
        synchronized (this) {
            all = List.copyOf(listeners);
            before = told;
            told = there;
        }
        Set<String> either = new HashSet<>(before);
        either.addAll(there);
        for (String id : either) {
            if (before.contains(id) == there.contains(id)) {
                continue;
            }
            int status = there.contains(id)
                    ? ICameraServiceListener.STATUS_PRESENT
                    : ICameraServiceListener.STATUS_NOT_PRESENT;
            for (ICameraServiceListener listener : all) {
                try {
                    listener.onStatusChanged(status, id, 0);
                } catch (RemoteException error) {
                    Log.w(TAG, "the app did not hear of a camera's coming or going", error);
                }
            }
        }
    }
}
