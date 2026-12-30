# The proof

This is the working experiment of 30 December 2026 that kite-droid is planned from: Android 17 apps running as ordinary Linux processes.
**Read it to learn how something works. Do not copy its style, do not import from it, do not edit it.** The code is dense, puts everything in
one package, and was written to answer questions, not to last.

The only changes made for this repository: personal folder names were replaced by relative ones. It was run again from here once, on Google's build, with three apps.

## What each file did, and where it goes

| File in `src/` | What it does | Becomes |
|---|---|---|
| `App.java` | starts a package the way Android's `ActivityThread` does | M1.5 |
| `Services.java`, `Answers.java` | the stand-in services and their answers | M1.4 |
| `Manager.java` | activities, results, services, broadcasts, alarms, pending intents | M1.6, M7 |
| `Packages.java`, `Who.java` | the app's own package information; its user number | M1.5, M3.3 |
| `binder_shim.c` | plays the binder driver; lets go of unused file pages | M1.3, M8 |
| `Win.java` | windows, layout, focus, input | M2.3, M2.5 |
| `Gl.java`, `gl_driver.c`, `gl_stub.c`, `gralloc.h` | the EGL driver Android sees, buffers, inner surfaces | M2.4, M2.7 |
| `gl_bridge.h`, `gl_host.c` | two C libraries in one process | M2.2 |
| `Net.java` | network state | M3.6 |
| `Notes.java`, `Outside.java` | notifications; pickers, permission and sharing screens | M7.4, M4, M6 |
| `Web.java` | the web view | M3.7 |
| `Door.java`, `Docs.java`, `Shelf.java` | the door; picked files as a content provider; the app's own media | M4 |
| `Media.java`, `Codec.java`, `Codecs.java`, `Reader.java`, `Player.java`, `Pool.java`, `Facts.java`, `Effects.java` | sound and video for Java | M5 |
| `Ndk.java`, `route.h`, `ndk.h`, `sound.h` | the same for native code | M5 |
| `kite_sound.c`, `kite_media.c` | PipeWire; decoders | M5 |
| `Cam.java`, `OldCam.java`, `Screens.java`, `kite_view.c`, `kite_remote.c` | camera and screen | M6 |
| `Stage`, `DemoActivity`, `Hello`, `Lab`, `Film`, `Bench`, `Probe`, `ProbeScreen`, `Refl` (`.java`), `gl_test.c`, `bench.c`, `aatest.c` | test programs | ideas for `tests/` |

| In `scripts/` | What it does | Becomes |
|---|---|---|
| `fetch.sh`, `setup.sh`, `apex.sh`, `apexlist.py`, `bcp.py`, `props.py`, `bootimg.sh`, `install2.sh` | gets and prepares Android's parts | M0, M1, M3 |
| `box.sh`, `ap.sh`, `logd.py`, `dns.py` | the sealed container, starting a class, logging, name lookups | M1, M3 |
| `door.py`, `windows.py`, `board.py` | the desktop side | M2, M4, M6 |
| `desk.sh`, `desk-inside.sh`, `yes.py`, `mover.py`, `viewer.py` | the hidden test desktop and its made-up person | M0.6 |
| `try.py`, `play.sh`, `cost.*`, `mem.py`, `anon.py`, `busy.py` | trying apps and measuring | M0.6, M8 |

`stubsrc/` holds empty versions of newer Android classes, to compile against an older set. M0.4 makes it unnecessary.

`pictures/` shows the results: apps, sound and video, files and camera; `result-google-build.png` is the later run on Google's own build.

`google-build.patch` holds the changes that make the proof run on Google's ready-made build of Android 17 (D1, T44 to T46): `patch -p0 < google-build.patch` in this folder, then put its `system.img` in place of the community one.

## Rebuilding it

Only if a step needs to see the original behave. It downloads about 1.3 GB, needs 8 GB of disk and rootless Docker:

```bash
scripts/fetch.sh
scripts/setup.sh
```

It borrows the image `kite-tests` from KiteOS's test tools for one compiler step; any Debian 13 image with `gcc` does the same. The Android image is a community build:
for looking and testing only (D1). Delete `download work apps dl tools gl out` afterwards.

## What it borrows

Nothing of others is in this folder, except `over/desk/kiteos-portals.conf` (KiteOS, MIT). `fetch.sh` downloads Android (mostly Apache-2.0), D8 (BSD), Debian's `android-framework-23` (Apache-2.0) and
open-source apps from F-Droid. The media container builds FFmpeg (LGPL 2.1 with the options used) and dav1d (BSD).
