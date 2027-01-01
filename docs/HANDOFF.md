# Hand-off

**Read this first. Keep it short: replace the state below, add one entry to the log.**

## State (2027-01-01)

**M0 to M3, M4.1 to M4.3 and M5.1 to M5.3 are built** (two real apps wait for M4.4 and M7.3, see the step); **M4.4 is next** in the plan, M5.4 in the M5 worktree. M8 (memory) is skipped for now on the owner's word; M9 follows M7. The proof's source is in `proof/` (`proof/README.md` says how to rebuild it).

## What works

- `kite-droid install`, `list`, `info`, `run`, `stop`, `logs`, `remove`, `doctor`, `settings`, each with `--json`; installed apps in the desktop's menu.
- An app runs in its own box ([security.md](security.md)) and keeps its data: windows, dialogs, menus, pictures inside a window, the graphics chip, typing, dark mode, text size, title and colour.
- A network with the computer itself closed to apps; web pages, drawn in a second box; crashes and hangs are said.
- The desktop side of files (`host/kitedroid/door/`): every file request of the protocol, and the desktop's own file window (`backends/`, `portal.py`) for `pick`.
- Android's side (`runtime/java/org/kitedroid/files/`): open, save, choose folder, get content and photo pickers; a documents provider over the keys; kept addresses over restarts; thumbnails the desktop already has.
- What is made on the computer (`setup.py`): once, anew after an update of Android's parts, each app's code then at its next start. A window with Cancel after 2 s.

## What does not

- **No decoders, video or recording** (M5.3 to M5.6), **no camera, microphone or screen sharing** (M5, M6), **no `/sdcard`, media lists or own `Pictures`** (M4.4), **no permission questions** (refused at once, M6), **no sensors** (M6.5).
- **No services, receivers or pending intents:** with the last screen the app ends (M7). K-9 Mail's first start waits for one for ever.
- No content providers: every read of a setting logs `Failed to find provider info for settings` (M7).
- No YUV buffers (video, camera: M4, M5). No ARM apps (M12).
- Nothing puts Android's parts where the command looks for them (`paths.android`: `system/`, `apex/`, `product/`, `kite-droid.jar`, `native/`, `bridge/`, and `prepared/` only if carried); where they come from is D1, M9 and M10. The layout is our choice, not the plan's.
- Nothing installs the systemd units (`packaging/systemd/`), nothing goes back to `previous` after a failed start, `passt` and `nftables` are not yet packaging dependencies (M10).
- A `SurfaceView` on top of its window with `setAlpha` below 1 is drawn solid. The cursor's place is exact only in Android's own text fields.
- A screen paused under a see-through one takes a new size only when on top again. Back at the first screen sends `background`.

## For the next steps of M4

- A refused `pick` is `cancelled` or an error with `errno`: Android's pickers answer "nothing chosen" to both.
- M4.5 and M6 add to `backends/base.py`; `portal.Portal` is per app and answers later.
- A picker is a screen without an activity (`Screen.outside`): the caller is paused, not stopped. Where its asker finishes, it goes too, but the desktop's window stays until answered (no request takes it away); a further `pick` gets `EBUSY`.
- `UriTable` is the app's own side of grants: it protects nothing, the door does.
- Read-only files cost one `bwrap` for each `open`, in the app's file thread: measure before M4.4 shows many.
- The app's folders in Pictures and so on are remembered in `apps/<id>/kept.json`; after a reinstall the app gets "Name (2)".
- Not tried: `readonly.py` under Ubuntu's AppArmor profile or on NixOS; the file window of GNOME's or KDE's portal, on X11, and a window that belongs to an app's under a desktop that blocks the parent.

## For the next steps of M5

- `runtime/java/nativecalls/targets.txt` pairs each Android class with our Java class; `tools/native_calls.py` makes the C table at build time and `Replace.install(Class)` registers it. Add a pair when M5.2 to M5.4 add a class; the generator refuses `@CriticalNative` classes by name.
- Every native method of a paired class is replaced: the ones our class answers call it (Android object or class first), the rest answer 0/nothing. Our methods are static and take the receiver first, as in the proof's `Media`.
- `tests/runtime/test_native_calls.py` shows the whole path on `android.media.PublicFormatUtils`; `tests/runtime/native/redirect_test.c` tests the jump.
- Prefer a library of ours loaded first (symbol order) where the caller goes through the linker; `kd_redirect_library` is for calls that do not.

## Never seen on a real desktop

Everything was tried in containers, mostly on the hidden sway desktop. Organic Maps alone was also tried against the real internet.

- `doctor` on the owner's laptop says MISSING: `gir1.2-gtk-4.0` is not installed, so the helper cannot open windows there.
- KeePassDX chose a place and a keyfile and opened a file in the desktop's window; no app's kept address was seen over a restart but our own. Drag-selecting photos in the picker with `EXTRA_PICK_IMAGES_MAX` was tried with one file only.
- The menu, systemd's socket, a token raising a window, an on-screen keyboard, minimising, the title bar's colour, the windows of crashes, hangs and preparation.
- NetworkManager, systemd-networkd, a VPN, no IPv6, `pasta` under AppArmor; a real website over https; a page's video or sound.
- Ubuntu with AppArmor's namespace limit, rootless Docker, a desktop without portals; AMD or NVIDIA; the memory limit (needs systemd).
- Right click, a modal pop-up on a floating desktop, touch with several fingers.

## Working on it

- `tools/kd fetch`, `build`, `test [NAME]`; `test lint` before a full run. A full run has its parts side by side, six at a time, the longest first.
- `tools/kd run APP.apk` uses `platform/start.sh`, without a box and without the helper, so it shows no web pages; `kd` keeps what it prepares in `cache/prepared/`. `tools/boxed.py ID CLASS` runs in the real box; `--refused FILE` lists refused system calls.
- Desk tests that need Android are listed in `tools/kd` `WINDOW_TESTS`. Containers cannot name a computer: tests pass `boxed.for_a_container` as `change`.
- Downloads are in `cache/downloads/`. **`tools/kd clean` deletes them** and Google deletes old builds: a checked copy of the Android files is in `kite-droid-backup/android-17174557/` in the owner's home folder. Same disk; do not change it.
- `kd test apps` (ten real apps, `tests/apps/fetch.py`) and `kd test distros` (four systems' Mesa and `doctor`, about 3 GB of images) are apart from the full run.
- Whatever comes from an app or its box is read at `connection.READ_LAST`; no long work with the library's lock held.
- Android's functions must not be given to the driver as callbacks: there is no way back into Bionic ([bridge.md](bridge.md)).

## Where to look if something fails

- **Frames and buffers:** the helper takes a buffer as read two ticks after it left the picture, a rule of thumb (T100); `keep_pace` and `say_ready` in `layers.c` stand between three threads (T99, T101); `InnerSurfaces` pairs places with pictures by a number.
- A box once failed to start (`test_no_other_process_is_seen_or_reached`, without a process space), and never again in some 1,450 starts: read what bubblewrap says first.
- Timing tests can fail under load (`test_an_app_that_never_stops_talking_leaves_time_to_draw`), and `test_pictures_follow_the_size_and_old_buffers_go` once counted open files wrongly.

## The real apps

On the hidden desktop at M4.3, KeePassDX's "create" and "open" show the desktop's window. Last seen at M1.7 and M2: Fossify Notes, Markor, KeePassDX, Aegis, AntennaPod, Tasks, NewPipe and Breezy Weather draw their first screen (290 to 500 ms; 46 to 67 MB of own memory on the processor, about 20 MB more on the chip). K-9 Mail does not (M7). Organic Maps' map view works when installed. Only first screens were seen; almost nothing was pressed.

## Waiting for the owner

- **D1** renting a machine to build Android: before M9. **D14** the memory goal: before M8.2.
- Everything marked "Proposed" in [DECISIONS.md](DECISIONS.md): silence means the plan's choice stands.

## Follow-ups

- The app and its web view's process share memory through unlinked files in the app's cache; a memfd would keep it off the disk.

## Log

- **2026-12-30** Repository made: proof imported, design and plan written (84 steps, lower memory included as M8). `tools/plan.py` and its tests are the only code.
- **2026-12-30** Repository published. Google's own ready-made Android 17 build found and tried: Fossify Notes, Fossify Gallery and AntennaPod run on it after four small changes (`proof/google-build.patch`). It replaces the community build for development.
- **2026-12-30** M0.1: `tools/kd` and the build image (1.44 GB, 64 s to build, `tools/kd build`). `ruff` is not in Debian 13, so it comes as a pinned wheel. `docker` here is Podman (T48). The package list and two sentences of M0.1 were corrected.
- **2026-12-30** M0.2: `kd test lint` (ruff, shellcheck, the plan, four rules of our own), skip markers, a GitHub workflow. Three old findings in `tools/plan.py` fixed. No shell scripts yet, so `shellcheck` checks 0 files.
- **2026-12-30** M0.3: `tools/kd fetch`. Downloads about 1.35 GB and resumes after a break; unpacks 38 modules and 3825 files (295 links) in about 25 s; a second run takes 3 s; `cache/` is 3.6 GB. This build has no compressed modules (the case is tested with a made-up one). All 37 ext4 modules hold as many entries as their images.
- **2026-12-30** M0.4: `runtime/java/build.py`, `Main.java`, `tools/api_check.py`, `ApiCheck.java`. There is no classes jar newer than API 37.0. The lister reads class files itself; all 63,199 classes of the jar parse, and 300 compared with `javap` agree. `ApiCheck` was tried on the computer's Java against the jar, not yet in Android.
- **2026-12-30** M0.5: `hello` libraries on both sides, `kite-droid-bridge` (bookworm, 334 MB unpacked), `tools/glibc_check.py`. Android's linker loads a Bionic library in the plain build container, without the box (the step says how). The step's flags and "Watch out" were corrected; T51.
- **2026-12-30** M0.6: the hidden desktop (`kite-droid-desk`, 746 MB as built), `tools/measure.py`, and the graphics chip for `needs_gpu` tests. Headless sway needs a pointer and a keyboard of the test's own (T52, T53); a small Wayland client does the pointer. The window test passed five fresh runs of five, and 20 more rounds in a row, then 6 on one processor. T52 to T55.
- **2026-12-30** M1.1: `Hidden`, its tests on a plain JVM, `build/classes.txt` so that `ApiCheck` sets up every class of ours and so sees every handle. `kd test` now runs its parts together in separate containers and removes them on Ctrl+C: five fresh runs passed (18 to 20 s), three more on two threads, and interrupts at five moments with each of three signals left no container.
- **2026-12-30** M1.3: `libkd_binder.so`, 4 KB, needs only `libc.so`. The driver is a sealed, empty memfd, so the library keeps no state. `Main` starts with it in 0.14 to 0.2 s (three starts, warm). A missing service is answered well within 5 ms, first call included. Android also asks with `access` whether the driver is there, which the step did not say (T7). `getuid` is left to M3.2.
- **2026-12-30** M1.2: `platform/` (property file, class path, preparation, log listener, `start.sh`), `kd run`, `ApiCheck` inside Android (no start option needed for hidden members). Start to the line 0.12 s, `kd run` 0.7 s, first time 3.9 s. Surprises: T56, T57, T58; `dalvikvm64`'s 33 MB was not what an app costs. Huge pages are off for our processes (`libkd_memory.so`, brought forward from M8.2): own memory 18 MB and steady, not 16 to 29.
- **2026-12-31** M1.4: `Registry`, `Handler`, `Empty`, `CallLog` and seven handlers, installed by `Main`; 19 tests inside Android. A handler costs 3 ms of start and 0.2 MB, all seven together. D8 now dexes for API 37 (below 36 it warned about `close()`). Surprises: T59, T60; Android 17 asks a permission, not the notification service, whether notifications are on. The desktop test that failed now and then (`NothingLeftTest`) had found a real gap: `Programs.run` did not start its program in a session of its own, so an orphan killed early was taken for the test's and never collected (about 2 in 100 under load; none in 1,500 since).
- **2026-12-31** M1.5: `start/` (`AppStart`, `PackageReader`, `Features`), handlers for package, permissions and the activity service's permission checks, `Hidden` by class name and constructor, `tests/apps/hello`, `kd run APP.apk --until application` and `--calls`. 195 ms to "started", 29 MB own with the app idle (17 to 19 alone); the stages are in MEASUREMENTS.md. New pins: `aapt2` and `apksig` 9.5.3, for the test apps only. Surprises: T61, T62, T63.
- **2026-12-31** M1.6: `screens/`, handlers for app operations, the task service and an activity's own calls, intent matching from the package's filters, `kd run` to the first screen, `--until screen`. 9 ms from "started" to the first screen resumed, 31 MB own with one screen or two; the rest is in MEASUREMENTS.md. Surprises: T64 to T69.
- **2026-12-31** M1.7: `--picture`, `start/Changes`, `window/PictureWindow`, window session and window manager stand-ins (`screens/NoWindow` is gone), `kd test apps` with ten pinned apps: 8 show their first screen, K-9 Mail and Organic Maps are recorded as failing. The apps showed two gaps our own app had not: a permission request is an activity that was not there (NewPipe stopped), and asking for the sensor manager waited five minutes for a native service (Breezy Weather stood still). OCR needs two page modes: one of them passes over text on filled buttons. Surprises: T70 to T75.
- **2026-12-31** M2.1: `experiments/dmabuf/`: a producer in C, a viewer in Python, a runner that measures cost, compares the screen with the buffer and looks for torn pictures. D4 decided: yes. Surprises: T76 to T80; the blur under a title bar, and six times the cost for the wrong byte order without a chip.
- **2026-12-31** M2.2: `runtime/native/bridge*`, `bridge/host.c`, `host/kitedroid/hostlibs.py`, `docs/bridge.md`, `kd test distros`. A signal during a call: handlers are started by ours, which puts the thread register right; blocking signals would cost more than the call. Tried without that, the test crashes. Surprises: T81; T82, a fault of ours that only Ubuntu's glibc showed (`kd test distros` found it); a plain app has handlers for 13 signals.
- **2026-12-31** M2.3: `window/{WindowSession,Placement,Focus,AppConfiguration,AppWindow}`, a windows screen in the test app, `WindowsTest`. The first fresh test found two silent gaps (T83): no three-dots menu in any action bar, and panels in the middle of the screen.
- **2026-12-31** M2.4: `runtime/native/{egl_*,buffers,native_window,layers}.c`, `window/Layers`, `docs/graphics.md`, `test_egl.py`, `test_layers.py`, `kd run --no-chip`. The queue is Android's own, not the proof's home-made one. 1,000 pictures in each of two windows and a dialog, every colour right; a list at 1080p got 98 pictures a second, as many as Android's 10 ms timer asks for. Surprises: T85 to T91. The full test found the last one: a window that closed while a picture was arriving could freeze the app; 2,000 closings are now a test.
- **2026-12-31** M2.5: `host/kitedroid/{messages,connection,window,layers,keys,daemon}.py`, `test_messages.py`, `test_connection.py`, `test_window.py` with `made_up_app.py`. 36 bad messages close the connection and leave no file open; the app hears mouse, wheel, keys and text, and its pixels show unblurred at 100, 125 and 200 %. Surprise: T92.
- **2026-12-31** M2.6: `link/{Link,Message}`, `window/{Presenter,FrameClock,InputEvents}`, `native/frames.c`, `tools/symbols.py`, `test_app_window.py`. The test app takes press, text in two scripts, select all, delete, a menu, a resize and a pinch; 8 of the ten apps show their words in a window, the two that fail are the two of M1.7.
- **2026-12-31** Review fixes, M2.5: a picture waiting for its fence keeps its buffers; any fault while handling one app closes that app only; shared memory far larger than its picture is refused. M2.6: `Link` fails unanswered requests when the desktop goes; hiding tested and mended (T98).
- **2026-12-31** The start-up test that once missed the `graphics` line: only 10 log messages could wait in a container without a network, and `liblog` drops the rest. `kd` now allows 512 (T6).
- **2026-12-31** M2.7: `InnerSurfaces.java`, `Layers`, `native_window.c`, `crop` in the protocol, buffers given back by the desktop alone; T99 to T103. The full run found the last of them, in M2.4's driver: an old picture that came back in a `TextureView` after a change of size. Shattered Pixel Dungeon pinned as the eleventh app.
- **2026-12-31** M2.8: `TextInput.java`, `Pointer.java`, `InputMethodHandler`, `entry.py`, `theme.py`, `test_text.py`; title, cursor, field and `background` messages with their checks; hover; the slower clock for a long-hidden app. An unfinished composed letter stayed beside the finished one (`´é`): GTK empties the composing before it commits, so an empty one now removes it.
- **2026-12-31** M3.1: `host/kite-droid`, `cli.py`, `paths.py`, `settings.py`, `doctor.py`, `doctor_check.py`. A portal without a desktop backend offers none of the interfaces we use, so `doctor` tells "no service" from "offers none".
- **2027-01-01** M3.2: the box. 37 checks from inside. Each way out was also tried with its protection taken away, and then worked; only the lists of devices and `/sys` files, the empty network and the user, process, network and mount spaces' numbers were compared without that. Eleven real apps start in it; nothing had to be allowed for one app alone. The start grew by 46 ms, about a third of it from showing 88 files of the desktop's libraries one by one. Text recognition now gets one thread in tests (`tests/conftest.py`): its own threads had made a desktop test run out of time twice.
- **2027-01-01** M3.3: installing. The ten real apps and our own install in boxes; a broken, changed, unsigned, foreign, older or ARM-only package, a full disk and a killed installer leave the old version starting. M2.7 stays open: the map view needs a download.
- **2027-01-01** M3.7: web pages in apps, drawn in a second box; nine desktop tests on a computer of their own. The web view asked a Google server about a page's form; refused by name. Surprises: T116 to T119. Waits for review.
- **2027-01-01** M4.2: the desktop's file window. The GTK one answers "other" when closed by its title bar (T122), so after any end without a choice the next window waits for a press in the app. All of the home folder cannot be given: it holds the apps' data.
- **2027-01-01** M4.3: Android's pickers and the provider. A pick after a restart hung the link's own reader (T124). KeePassDX and Markor stop at services and `/sdcard`.
- **2027-01-01** M4.1: the door. A descriptor opened for reading could be turned into one that writes, from inside a real box too (T121). The protocol gained `next` for long lists, `left` for many picks and `errno`.
- **2027-01-01** M3.8: preparing on the computer (`setup.py`, `progress.py`), shaders kept with the app. The boot image made here equals the one for all processors. The compiler spins under the 2 GiB limit (T120).
- **2027-01-01** M5.2: sound out. The door's `sound` (`door/sound.py`) gives an app a PipeWire connection that may play and nothing else; `bridge/sound.c` makes streams on it with a ring buffer and a real-time callback that only copies; `runtime/native/sound.c` and `media/{Track,Pool,Effects,SystemAudio}.java` answer `AudioTrack` (both modes, all rates and formats, position and timestamps, pause, flush, stop, volume), `SoundPool`, `AudioEffect` (accepted and remembered, T31) and `AudioSystem`; `services/AudioHandler.java` grants focus and volume 15 (T33); `runtime/native/{aaudio,opensl}.c` are `libaaudio.so` and `libOpenSLES.so` for apps in C and C++, preloaded with the other `libkd_*` libraries; an idle track closes its stream after 3 s; the volume control shows the app's name and icon (`application.icon-name` = `kite-droid-<app>`). `docs/sound.md`. Tests: `tests/desk/test_sound.py` (four rates 8, 44.1, 48, 96 kHz recorded from the silent speaker with no gap; the test app's ten-second 440 Hz tone through `AudioTrack`, three seconds through AAudio and through OpenSL ES; the volume control's name and icon; the stream closing after 3 s). Not verified here: Shattered Pixel Dungeon's music (no APK in this checkout) and CPU while silent (measured by hand, not a test). Surprises: the app's direct buffer was big-endian (byte-swapped samples); a library loaded with `System.load` is not seen by the app's native namespace, so `libkd_aaudio.so` and `libkd_opensl.so` are preloaded; the sound request must come after `hello`.
- **2027-01-01** M5.1: `runtime/native/redirect.c` (5-byte jump, table within 2 GB, refusals by name) and `kd_redirect_natives` (`RegisterNatives`), with `tools/native_calls.py`, `runtime/java/nativecalls/targets.txt`, `Replace.java`, `runtime/native/include/jni.h`, `tests/runtime/native/redirect_test.c` and `tests/runtime/test_native_calls.py`. The table is made at build time from Android's real classes and our compiled classes; `Replace.install` hands a class to it. `@CriticalNative` classes are refused (their ABI has no `JNIEnv`). Both tests pass in the containers (`kd test RedirectTest`, `kd test native_calls`). Bionic leaves `d_ptr` unrelocated.
- **2027-01-01** M5.3: decoders. `bridge/media/{decode,chip,frames}.c` (`libkd_media.so`): FFmpeg 7.1 (LGPL, decoders only, no network, no encoders) and dav1d 1.5.0 built from the pinned tarballs by `tools/container/build-media.sh` in the new `media` image (`tools/container/media.Dockerfile`); VA-API on the chip where `vaQueryConfigEntrypoints` says yes, the processor otherwise; a decoded surface goes to the window's buffer through VA-API's video processor without the processor reading it; `kd_media_profiles`/`kd_media_limits` say what the chip really does. `tests/runtime/make_films.py` makes films whose pictures carry their number as eight bars and a 440 Hz tone; `tests/runtime/test_codecs.py` (15 tests) checks right pictures, count, flush, sound, the chip and damaged data. Measured 1080p60 H.264: chip 60/60 frames on the chip, 0.071 s wall, 0.014 s CPU of one core; processor 0.199 s CPU. `docs/media.md`; D16 asks the owner which H.264/HEVC/AAC decoders may be shipped. Surprises: FFmpeg's VA-API hwaccels are off under `--disable-everything`; the images lacked the VA driver (`intel-media-va-driver`, `i965-va-driver`); asm relocations broke the shared link (`--disable-x86asm`). Android's side: `runtime/native/codec.c` (`libkd_codec.so`, preloaded), `media/Codec.java`, `CodecList.java`, `CodecFacts.java`, the `targets.txt` pairs for `android.media.MediaCodec` and `MediaCodecList`; `runtime/native/media_jni.c` (`libkd_media_jni.so`, soname `libmedia_jni.so`, preloaded) stands in for Android's own so `MediaCodec`'s static initializer finds it; the codec's buffers are C-owned memory with a fresh direct view for Android each time (Android frees the view's memory when the codec takes the buffer back). Tests inside Android: `tests/runtime/java/CodecTest.java` (the list, a film to memory, a sound film, flush then a keyframe, end of stream), run by `test_api.py` in the plain Android container and on the chip; `tests/apps/codec/` calls `MediaCodec` in a window and `tests/desk/test_codecs.py` checks its log. Not done: `tests/fuzz/` (only the damaged-data test).
