# How Android films with the desktop's cameras

Android's two camera interfaces, `android.hardware.camera2` (and CameraX on it) and the old `android.hardware.Camera`, film with
the cameras that the desktop's PipeWire knows. Built in M6.2. The microphone (M6.3) and a shared screen (M6.4) can go the same way.

```
in the app's box                                             | in the helper
app -> Camera2 or the old Camera                             |
         |  Java (camera/Session.java, OldCamera.java)       |
         v                                                   |
   libkd_camera.so -> bridge -> libkd_media.so  == memory, read only ==  libkd_view.so -> PipeWire -> camera
         |                          \--- a socket: look, open, picture, return, close ---/
         v
   the app's surfaces: window, ImageReader, recorder
```

| File | Its job |
|---|---|
| `host/kitedroid/door/camera.py` | the door's `camera` request: gives one app its socket; says which kinds of camera there are |
| `bridge/view.c` | the desktop's side, in the helper: PipeWire, one stream per open camera, memory for its pictures |
| `bridge/view_shared.h` | what the two say to each other |
| `bridge/media/camera.c` | the app's side: takes pictures, unpacks JPEG, resizes and changes colours, on the chip or the processor |
| `runtime/native/camera.c` | puts a picture into a surface of Android's |
| `runtime/java/org/kitedroid/camera/Cameras.java` | the app's one connection and the thread that reads it |
| `.../camera/Session.java` | one open camera of Camera2: requests, outputs, results |
| `.../camera/OldCamera.java` | `android.hardware.Camera`'s native methods, on the same pictures |
| `.../camera/Facts.java`, `FilmQualities.java` | what a camera is said to be able to do; `CamcorderProfile` |
| `.../services/CameraHandler.java`, `CameraDeviceHandler.java` | Android's camera service, as far as an app asks it |
| `.../media/ImageReaders.java`, `ReaderImages.java` | `ImageReader`'s native methods, also for YUV and JPEG |

## Who may film, and when

- **The helper films, never the app** (T190). The app has a socket and memory that it can only read.
- **The person's yes is looked up by the helper** at each opening, and again when it is changed. A permission that is taken back closes the camera at
  once; the app hears that cameras are disabled, and is ended two seconds later as for any permission (T26).
- **An unseen app does not film.** Window closed, in the background, frozen or ended: the helper closes the camera. Also for an app with a foreground
  service for the camera: nobody could see that it films.
- **Nothing is connected without need.** The helper connects to PipeWire when an app first asks for cameras, and leaves it with the last such app. A camera
  is opened when a surface is to get pictures and closed 0.7 s after the last request (`Session.IDLE_NS`).
- **Not through the desktop portal.** The helper is an ordinary program of the person's, for which the portal would ask a second time and by the
  wrong name: the question with the app's name is ours (M6.1). Only nodes that PipeWire calls a camera are used, never a screen or a microphone.

## What the app sends is not trusted

- Each message has one size; numbers of streams, cameras and places are looked up, never used as they come.
- Limits for one app: 3 cameras open at once, 192 MB of shared memory, 8 openings a second, 4 connections in its life.
- A camera has four places for pictures. The helper writes only into places that the app has given back. One that gives none back for 0.8 s has its camera
  closed (`ETIME`), one that does not read its socket is ended. The helper never waits for an app.
- The memory is sealed: it cannot be resized, nor mapped for writing by the app.
- `tests/desk/test_camera_door.py` is a hostile app.

## Pictures

- A stream is opened in the smallest of the camera's own sizes that serves all surfaces; each surface's picture is made from that one.
- **Chip:** the picture becomes a surface, and the chip's copier cuts, turns, mirrors, resizes and changes colours straight into the window's buffer.
  JPEG, which many webcams send at large sizes, is unpacked on the chip too. A picture that the app reads is copied back by the chip (T21).
- **Without a chip** the same is done on the processor: tried with the preview, YUV and photos. There is no film then, as only the chip encodes H.264 (media.md).
- What the app reads (`YUV_420_888`, NV21) is in the older colours with the full range, as Android's cameras give them.
- Only what is shown on the screen is mirrored, and only from a camera that looks at the person, as on a phone.
- A photo is the picture's own size, packed on a thread of its own, so the preview goes on.

## What is claimed

- **"Limited"**, never more. Sizes and rates are the camera's own. No flash. **Fixed focus, no control of light:** the cameras' own controls are not offered,
  though PipeWire may have them. Zoom cuts the picture, up to the factor the characteristics say.
- **Facing:** what the camera's driver says; else one built in looks at the person, and one on a cable is "external". The old interface has no word for
  that and hears "front".
- `android.hardware.camera.any`, `.front` and `.external` are claimed when there is such a camera at the app's start. `android.hardware.camera`, the back
  camera, never is: a computer has none. An old app that insists on it may refuse.
- `CamcorderProfile` lists the usual sizes that a camera has, as H.264 with AAC in MP4, and nothing where the chip encodes no H.264.
- A second opening of a camera takes it from the first, within an app. Two apps may use one: PipeWire shares it.

## What is not there yet

- Sound in films (M6.3). Maker's extensions, RAW, several cameras as one, torch, reprocessing, high-speed sessions. The NDK's camera interface.
- **Never tried:** a real camera, one that hands over chip buffers, an AMD or NVIDIA chip.
