# What the stand-in services answer

The rule: a method without a handler returns an empty value (null, 0, false, an empty list) and is counted. That is right for most of Android's thousands of methods. The ones
below are not fine with an empty value. The proof's versions are in `Answers.java` and `Manager.java`.

When an app misbehaves, look at the list of unanswered calls first (`tools/kd run --calls` prints it when the app ends by itself, for example with `--until application`; inside the container it is `KD_CALLS=1`), then at Android's source for what the caller does with the empty value.

A handler is a class in `runtime/java/org/kitedroid/services/`, listed in `Registry.install`, with methods named as the interface's. The start stops at a method that fits none. These are for Java: native code asks the binder stand-in, which knows no service.

| Service | Must be answered | With | Otherwise |
|---|---|---|---|
| display | `getDisplayInfo`, `getDisplayIds` | size, real density, one mode, `presentationDeadlineNanos`, a unique name | no window, or 0-sized |
| window manager | `openSession` | the window session below | no window can be added |
| window manager | `hasNavigationBar` | true, though it takes no room (T83) | no three dots in any action bar |
| window manager | `getPreferredOptionsPanelGravity` | bottom, centred (T83) | menus without an action bar open in the middle |
| window session | `addToDisplay*` | an `AddWindowResult`: code 0, visible, in touch mode, the frames (T44) | the app runs and never draws |
| window session | `addToDisplay*`, `inputChannel` | one end of `InputChannel.openInputChannelPair`, unless the window wants none | no touches or keys (M2.6) |
| window session | `relayout*`, `remove` | frames from Android's `WindowLayout`, no bars; a window inside another counts from that one's frame, found by its token; surfaces come with M2.4 | windows of size 0, or menus in the corner |
| input | `getInputDeviceIds`, `getInputDevice` | one device, -1, with a **full** keyboard map | Backspace, Delete and arrows do nothing |
| input method | the current method, `startInput` | none; the desktop side sends text | an app waits for a keyboard |
| locale | `get*Locales` | the desktop's languages | null crash |
| user | `isUserUnlocked`, `isUserRunning` and the like | true | Telegram waits for the phone to be unlocked |
| storage | `getVolumeList` | one mounted volume, `/data/media/0` | null crash in pickers and players |
| clipboard | `getPrimaryClip`, its description, `set`, `clear`, `has`, listeners | asked of the desktop's side each time (`files/Clips`); listeners hear of the app's own changes alone | copy and paste do nothing |
| window session (drag) | `performDrag`, `reportDropResult` | a drag of the desktop's (`window/Dragging`); the shadow's surface leads nowhere (T134) | a long press that drags ends the app |
| package manager | the app's own package, activities, services, providers, receivers from its manifest; `queryIntentActivities`, `resolveIntent`, `queryIntentServices` (found, not run: M7); `getInstallSourceInfo`; `getPackagesForUid`; `checkPermission`, `checkSignatures`; `hasSystemFeature` | from the parsed package; features **honestly**; no other package exists | F-Droid, Firebase and share menus stop |
| permission requests for pictures, videos, music | asked of the person over the link (`permit`), then answered to the screen that asked; every other request is answered at once | only these have a question so far (M6) | galleries and players stay empty |
| content service | register, unregister, notify: kept in the app's process | there is one app | a new file is not seen until a restart |
| providers `media`, `downloads` | MediaStore over the desktop's index; DownloadManager fetching in the app's own process, ending with it; no "download complete" broadcast (M7) | stand-ins of ours, as `org.kitedroid.files` | pickers, players and galleries are empty |
| permission manager, permission checker | `checkPermission`, `checkUidPermission`, `getPermissionRequestState` | what a rule grants (`Grants`), later also the door | "granted" (T62, T25) |
| activity manager (permissions) | `checkPermission*`, `checkUriPermission*` | the same rules; only the app's own provider's addresses | "granted" (T62) |
| task manager, client controller | start, finish, results, the screen's task, caller, orientation and saved state | `screens/ScreenStack`; this app's own screens alone (M4.5 adds the outside) | nothing opens; unanswered, every screen is the root of task 0 and wants landscape |
| task manager (permission dialog) | `startActivity` of `REQUEST_PERMISSIONS` | the result at once, no window: granted what is held, refused the rest; the person is asked from M6 | `requestPermissions` throws (T75) |
| task manager (what goes outside) | `startActivity` of `VIEW`, `SENDTO`, `DIAL` or `SEND` that no screen of the app's answers, or a chooser around one | `START_SUCCESS`, and it goes to the desktop's side; a caller that wants a result gets "cancelled" | links and sharing do nothing |
| sensors (native, not Java) | libsensor's methods | a device without sensors, said once in the log (`runtime/native/sensors.c`). No accelerometer: `iio-sensor-proxy` gives the way up as a word, never an acceleration | the app stands still for five minutes (T74) |
| location | providers, last place, listeners, pending intents, current place, GNSS abilities, geocoder | `passive`, `network`, `fused`, `gps`, all switched off; a new listener or pending intent is told so once; the current place is null; the geocoder reports an error. The permissions are refused without a question | requests for `gps` throw, and `Geocoder` waits for ever (T152) |
| Bluetooth (`bluetooth_manager`) | nothing: the service is not there (`Registry.ABSENT`) | `getAdapter()` is null | a live adapter that no radio stands behind (T153) |
| vibrator manager | `getVibratorIds`, `vibrate` | none; taken and dropped | |
| biometric (`auth`) | `canAuthenticate`, `authenticate` | no hardware, and the prompt is told so | "ready", and a prompt never ends (T152) |
| Wi-Fi | state, connection and DHCP details, `startScan` | on, name and addresses unknown, no scan, no networks listed | null crash |
| app operations | `checkOperation*`, `noteOperation*`, `startOperation*`, `noteProxyOperation*`, `checkPackage` | as the permission it belongs to; those the owner of a phone switches on are off (`Grants`) | "allowed": drawing over other apps, all files |
| activity manager | services, receivers, pending intents, `getContentProvider`, `getRunningAppProcesses`, `getMemoryInfo`, `getForegroundServiceType` | M7 | most apps |
| alarm | `set`, `remove`, `removeAll`, `canScheduleExactAlarms`, `hasScheduleExactAlarm`, `getNextAlarmClock` (`Alarms.java`). The times are watched on the desktop's side | M7.5 | WhatsApp stops |
| job scheduler | `schedule`, `cancel`, `cancelAll`, `getPendingJob`, `getAllPendingJobs`; a job's service is bound and `IJobCallback` answered (`Jobs.java`). `enqueue` fails, content triggers never fire | M7.5 | background work never runs |
| notification | `enqueueNotificationWithTag`, cancel, channels (kept in the app), `areNotificationsEnabledForPackage` (`Notifications.java`). Groups of channels, toasts and listeners are answered with nothing | M7.4 | nothing is shown |
| media session | `createSession`; each session and its controller: state, metadata, active, transport controls, the app's own callbacks (`MediaSessions.java`). Queue, extras, remote volume and other apps' sessions are answered with nothing | M7.4 | players end at start, no media keys |
| connectivity | active network, its abilities, `requestNetwork`, `listenForNetwork` with a callback | from the desktop's connection | "no network" although there is one |
| audio | focus 1, greatest volume 15, current volume, ringer mode | M5 | T33 |
| media metrics | `get*SessionId` | any new text | T32 |
| camera | the list of cameras with a listener, characteristics, `connectDevice`, ready-made requests, sessions (`CameraHandler.java`, `CameraDeviceHandler.java`). Torch and extensions are refused | M6.2, [camera.md](camera.md) | no camera; every `CameraMetadata` logs two errors (T202) |
| media_projection (screen sharing) | the consent screen is ours; `IMediaProjection`; one virtual display a share, through `IDisplayManager` (`Projections.java`, `ProjectionHandler.java`, `DisplayHandler.java`). No sound, no `Presentation` | M6.4, [screen.md](screen.md) | `getMediaProjection` throws |
| thermal | registering listeners: true | | WebView stops |
| WebView update | which package provides web pages | the image's own | no web pages |
| autofill | the `ResultReceiver` gets an answer | 0 | the first text field waits five seconds |
| uri grants | persisted permissions (`files/UriTable`, `services/UriGrantsHandler`); only for the picked files' provider | done, M4.3 | files forgotten after a restart |

## Features to claim

Only what is true on this computer: touch screen (if there is one, but many apps refuse to start without `android.hardware.touchscreen.multitouch` or `faketouch`; claim `faketouch` always), both screen orientations, Wi-Fi or Ethernet, normal memory,
web view, camera and microphone if the door offers them. Never telephony, NFC, fingerprint, location, Bluetooth, sensors, Play services or a hardware key store.

`start/Features.java` is this list. Web view is claimed from M3.7 on, when web pages work; a camera when the computer has one at the app's start (`KD_CAMERA`), the microphone when there is a door.
