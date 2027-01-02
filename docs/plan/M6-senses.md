# M6: Camera, microphone and screen

Each asks once, by the app's name, in a window of the desktop, and can be taken back at any time. Tests use only made-up devices.

## M6.1 Questions and answers
Status: done
Needs: M4.7
Model: Sonnet, then review
Proof: scripts/door.py (`allowed`, `do_state`, `do_permission`, `window`), Outside.java

**Goal** Android's permission requests become questions on the desktop; the answer is kept on the desktop side, and enforced there.

**Read** T24 to T26; PROTOCOL.md "Questions"

**Files** `host/kitedroid/permissions.py`, `host/kitedroid/ui/question.py`, `backends/generic.py`, `runtime/java/org/kitedroid/services/PermissionHandler.java`, `runtime/java/org/kitedroid/screens/PermissionScreen.java`, `tests/unit/test_permissions.py`, `tests/desk/test_permission.py`

**Do**
1. `permissions.py`: yes, no or ask, per app and thing; written safely; changes are told to the running app.
2. The question: "Allow Open Camera to use the camera?", one line on what that means, "Don't allow" (has the focus) and "Allow". It names the app from **our** record of the installed package, never from the message.
3. Which Android permissions lead to a question (camera, microphone, media folders, notifications), which are granted at install (network, vibrate), and which are always refused (telephone, SMS, contacts, calendar, location for now): one table, with reasons.
4. After "no" twice, Android's "don't ask again" behaviour.
5. Taking back while running: `withdrawn`, two seconds, end of the box.

The question for pictures, videos and music is there already (M4.4: `permissions.py`, `life.Notice`, the `permit` request): widen it to the other permissions, and move the window to `ui/question.py` if it grows. Still to add there: for all files access, that the app may change and delete.

**Watch out** Two questions at once: one after the other. An app that closes during a question has given no answer: nothing is stored.

**Done when** desk tests: no, yes, remembered, taken back while stopped, taken back while running, closed during the question.

## M6.2 Camera
Status: done
Needs: M6.1, M2.7, M5.3
Model: Opus
Proof: Cam.java, OldCam.java, kite_view.c, kite_remote.c, scripts/door.py (`do_camera`)

**Goal** Both of Android's camera interfaces show and take pictures from the desktop's cameras.

**Read** T25, T34; Android's `CameraCharacteristics`, `CameraCaptureSession`

**Files** `host/kitedroid/door/camera.py`, `bridge/view.c`, `runtime/java/org/kitedroid/camera/*.java`, `tests/desk/test_camera.py`

**Do**
1. The helper films and shares the pictures (memory or chip buffers). The app gets no PipeWire connection: it cannot be made safe (T190, [sound.md](../sound.md)).
2. Camera2 at "limited" level, honestly described: sizes, rates, facing (from the device's place on a laptop), no flash if there is none.
3. Outputs: a preview surface, `ImageReader` for YUV and JPEG, a recorder's surface. Several at once from one stream.
4. **Resizing and colour change on the chip.** The proof did it on the processor, and that was half of its 50 % load.
5. Zoom (crop), focus and light where the device offers controls. The old `android.hardware.Camera` on top of the same code.
6. The camera is closed within a second after the app stops showing it.

**Watch out** Many webcams send JPEG only at large sizes: decode on the chip.

**Done when** Open Camera takes a 1080p photo of the made-up test picture with the right colours; Binary Eye reads its QR code; 720p30 preview under 15 % of one core; "no" gives the app's own message.

## M6.3 Microphone
Status: done
Needs: M6.1, M5.2
Model: Sonnet, then review
Proof: sound.h (record part), scripts/door.py (`ASKS`)

**Goal** `AudioRecord`, AAudio input and `MediaRecorder` sound, after a yes, from the desktop's chosen source.

**Files** `host/kitedroid/door/microphone.py`, `bridge/speaker.c`, `bridge/sound.c`, `runtime/java/org/kitedroid/media/Recording.java`, `tests/desk/test_microphone.py`

**Do**
1. The door's connection may record from the default source only, **never from a speaker's monitor**.
2. Rates and channels as the app asks, resampled by PipeWire; echo cancelling when the app asks for `VOICE_COMMUNICATION` and the desktop has it.
3. The desktop's microphone sign shows the app's name, and goes away when recording ends.

**Done when** a made-up 440 Hz source is recorded with the right pitch; without permission the app gets silence, as on Android; recording from the monitor is refused by a test that tries.

## M6.4 Sharing the screen
Status: open (built, [screen.md](../screen.md); not shown: ScreenStream itself, and 20 right pictures a second from a moving screen under 20 % of a core)
Needs: M6.1, M5.3
Model: Sonnet, then review
Proof: Screens.java, kite_view.c, scripts/door.py (`do_screen`, `end`, `stop_all`)

**Goal** Android's `MediaProjection` shares what the person picks, until either side stops it.

**Read** T27, T37, T38

**Files** `host/kitedroid/door/screen.py`, `runtime/java/org/kitedroid/media/Projection.java`, `services/ProjectionHandler.java`, `tests/desk/test_screen.py`

**Do**
1. Always our own question first, by the app's name (T27), then the desktop's picker through the screen cast portal: a screen or a window.
2. A virtual display whose pictures come from PipeWire, resized on the chip, at most 30 a second unless the app asks for more.
3. A window of ours says "ScreenStream is sharing your screen" with "Stop", where the desktop has no sign of its own.
4. Every way of ending reaches the app: its own, "Stop", the portal's session closing, the node going away.

**Done when** ScreenStream shares a made-up moving screen and a viewer in the test gets 20 or more right pictures a second; each of the four endings puts the app back to "Start stream" within 2 s; under 20 % of one core.

## M6.5 Location, Bluetooth, sensors and vibration: say no properly
Status: done
Needs: M6.1
Model: Sonnet
Proof: -

**Goal** Apps that ask for hardware we do not offer behave as on a tablet without it.

**Files** `runtime/java/org/kitedroid/services/LocationHandler.java`, `SensorHandler.java`, `BluetoothHandler.java`, `VibratorHandler.java`, `tests/runtime/java/AbsentHardwareTest.java`

**Do** Location: providers switched off. Sensors: an empty list, except an accelerometer if the desktop reports one (`iio-sensor-proxy`). Bluetooth: no adapter. Vibration: accepted, does nothing. Each answers at once and logs once.

**Done when** the test asks for each through its manager and gets the "not there" answer without waiting; Organic Maps opens and says that location is off.

Built (2027-01-02). `LocationHandler`, `VibratorHandler`, `BiometricHandler` and `WifiHandler`; Bluetooth is a service that is not there (`Registry.ABSENT`), so no handler; sensors stay in `sensors.c`, so no Java handler, and no accelerometer (`iio-sensor-proxy` reports no acceleration). **Not shown:** Organic Maps installs and opens, but offline it stops at its request to download the world map, before it says anything about location.

Left without an answer of ours: `BluetoothManager.getConnectedDevices` and `openGattServer` throw inside Android where there is no adapter, as Android's own code does; `FingerprintManager.authenticate` (old) is never answered, `isHardwareDetected` is false; UWB's manager is handed out though not claimed; USB accessories are `null`, Android's word for none; Wi-Fi Direct and Aware have no manager, as on a device without.
