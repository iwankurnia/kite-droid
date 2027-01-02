# Hand-off

**Read this first. Keep it short: replace the state below, add one entry to the log.**

## State (2027-01-02)

**M0 to M6.3, M6.5, M7.1 to M7.5 and M9 are built.** Camera: [camera.md](camera.md); microphone: [sound.md](sound.md); **M6.4 is built** ([screen.md](screen.md)) but not closed: see its Status line. Sound and films (M5) were tried with real apps: a game, Fossify Music, Gallery and AntennaPod play ([media.md](media.md)). M8 (memory) is skipped for now on the owner's word; M11 is next. The proof's source is in `proof/` (`proof/README.md` says how to rebuild it).

**M9.1a** (Google's SDK image) is done: all tests pass on it, and the owner kept D1 ([DECISIONS.md](DECISIONS.md)). Next is **M9.1**.

**M9.1** (Android's files that we use): `platform/files.toml` names 2,225 files, 1,163 MB of the 2.2 GB unpacked; `files.tsv` gives each one's size, licence and source. `kd build` makes `cache/android-used` with those alone, and the tests run Android from it. A user's computer still fetches both images whole: 1,071 MB.

**M9.2** (fetching): `kite-droid setup` (or the first `install`) says what, from whom, how much and on what terms, asks, fetches with the pinned checksums (`host/kitedroid/data/android.toml`), unpacks inside bubblewrap and keeps the listed files alone; `--from` takes a copy, `remove-android` frees the room ([MEASUREMENTS](MEASUREMENTS.md)). Not done: an app opened from the menu before Android is there shows no question in a window; the packages (M10) have to require `erofs-utils`, `e2fsprogs`, `bubblewrap` and the root certificates, and `doctor` does not check the first two. Next is **M10** (M9.4 waits for the owner to read NOTICE).

**M9.3** (gone builds): `android.toml` takes several `[[build]]`s, newest first; only a build that is gone (no file on its page, 404, 410) leads to the next. `tools/newer_build.py` pins the newest in a copy of its own, a weekly workflow asks whether the pinned ones answer, `doctor` checks the unpacking tools and root certificates ([updating-android](updating-android.md)). Build 17364428 passed in a trial but is not named. HWUI's unexported functions are now looked up when Android's parts are prepared (`platform/symbols.py`), so a package fits other builds of the same version; what is tied to the version is listed in [updating-android](updating-android.md).

**M9.4** (licences): `tools/licences.py` checks what a package holds, `packaging/NOTICE` says it with the open questions, `tools/api_diff.py` compares two jars in what we use; `doctor`, `list` and `setup` say when the Android here is older. **"The owner has read NOTICE" is open.**

## What works

- Closing a window puts the app to rest: it saves, is frozen, and comes back as it was; after 30 minutes or when memory is short it is ended and later starts where it was (`keeper.py`, `freezer.py`, `pressure.py`).
- The app's own services, started and bound, with Android's order of calls; a foreground service keeps a closed app running for the rules' time (`ServiceRunner.java`, event `service`). With its last screen closed an app stays while a service of its runs.
- Broadcasts within the app (registered, manifest, ordered, sticky; battery and connection from the desktop), and what only a phone's system sends is refused. Pending intents: immutable, one-shot, equality (`Broadcasts.java`, `PendingIntents.java`; `tests/runtime/test_parts.py` is the table).
- The background: `kite-droid settings background on --app ID` or the settings window; asked once when a closed app's own time is used up (`daemon.py`). Allowed apps start at login without a window (`autostart.py`, `kite-droid login`), hear `BOOT_COMPLETED`, and get a window when opened.
- Notifications (`notifications.py`, `Notifications.java`): title, text, picture, three buttons, reply, progress, groups, silent channels, only after a yes; a switch per app and per channel in the settings window; a press reaches a frozen or an ended app; what runs with nothing on the screen is said, with "Stop".
- Alarms and jobs (`schedule.py`, `scheduler.py`, `Alarms.java`, `Jobs.java`): kept over restarts, one timer, a systemd user timer while the helper does not run, jobs grouped on a battery; WorkManager works (AntennaPod). Rules in [life.md](life.md).
- `kite-droid install`, `list`, `info`, `run`, `stop`, `logs`, `remove`, `doctor`, `settings`, each with `--json`; installed apps in the desktop's menu.
- An app runs in its own box ([security.md](security.md)) and keeps its data: windows, dialogs, menus, pictures inside a window, the graphics chip, typing, dark mode, text size, title and colour.
- Hardware that is not there says so at once (M6.5): location switched off, no Bluetooth adapter, no sensors, vibration dropped, no fingerprint reader, Wi-Fi with nothing known of the network. One line in the log for each kind (`tests/runtime/java/AbsentHardwareTest.java`).
- A network with the computer itself closed to apps; web pages, drawn in a second box; crashes and hangs are said.
- The desktop side of files (`host/kitedroid/door/`): every file request of the protocol, and the desktop's own file window (`backends/`, `portal.py`) for `pick`.
- Android's side (`runtime/java/org/kitedroid/files/`): open, save, choose folder, get content and photo pickers; a documents provider over the keys; kept addresses over restarts; thumbnails the desktop already has.
- Permissions (`permissions.py`): one table says which are asked, granted at install or refused. Camera, microphone, notifications and three folders have a question, in a window of the desktop's; a second no is the last. The answer is kept on the desktop's side (`permissions.allows` is what a door asks); taking one back (window, command line, by hand) ends a running app after 2 s. The app's side is told by `KD_INSTALL`, `KD_ALLOWED` and `KD_AGAIN`.
- The person's folders (`door/media.py`, `files/MediaShelf.java`): `kite-droid settings pictures on APP` (also `videos`, `music`, `documents`, `downloads`) switches them by hand; seen from the next start: as `/sdcard` and as MediaStore, new files without a restart. An app saves its own into `Pictures/<name>` and `DownloadManager` into `Downloads/<name>` without a switch.
- Links and files leave an app after a press (`outward.py`, `door/opening.py`, `screens/Outside.java`), sharing has its own window (`share.py`), and the desktop opens files and links with an app (`incoming.py`, `kite-droid run ID FILE...`, `MimeType=` in the entry; `kite-droid settings links on APP` offers it for its links). Markor edits a file of the desktop's in place, once it has the storage permission (`settings documents on`).
- A settings window for each app (`ui/app_settings.py`, `manage.py`): from its menu entry, `kite-droid settings ID`, or Android's app settings after a press. Folders and picked files taken back, network and links, sizes, clearing cache or data, uninstalling with or without the data (kept data goes to the same signer only; `kite-droid remove ID` deletes it).
- Copy, paste, drag and drop both ways (`clipboard.py`, `drag.py`, `files/Clips.java`, `window/Dragging.java`), decided on the desktop's side: nothing in the background. Apps that ask who would open a link or take a share are told "Desktop".
- Cameras (`door/camera.py`, `bridge/view.c`, `runtime/java/org/kitedroid/camera/`): Camera2, CameraX and the old interface show, take photos and film; the helper films and shares memory, and closes the camera when the app is unseen or the yes is taken back. Open Camera's 1080p photo and Binary Eye's code are tests.
- Microphone (`bridge/speaker.c`, `media/Recording.java`): `AudioRecord`, AAudio input and `MediaRecorder` record the desktop's chosen source after a yes, else silence; never a monitor ([sound.md](sound.md)).
- What is made on the computer (`setup.py`): once, anew after an update of Android's parts, each app's code then at its next start. A window with Cancel after 2 s.

## What does not

- A tap in the moment when an app is made anew for its window's size, just after its start, gets lost (`Asker.touch` in `test_media_store.py`).
- No location, Bluetooth or accelerometer for apps. Organic Maps was seen only as far as its offline "download the map" screen.
- **Screen sharing** (M6.4) has no test with ScreenStream or with a real desktop's portal other than wlroots'.
- **Microphone:** only a made-up one was recorded from; echo cancelling and a real desktop's sign were not seen. No OpenSL ES recorder.
- **Cameras:** only made-up ones were tried, never a real one, one with chip buffers, or another maker's chip. No focus or light controls, no flash, no sound in films, no NDK camera. An app that insists on a back camera may refuse. The preview's cost is just under its limit, and over 15 % of a core at the processor's lowest clock ([MEASUREMENTS.md](MEASUREMENTS.md)).
- Notifications were never shown by a real desktop's service: only a made-up one.
- Media players (`mpris.py`, `MediaSessions.java`) were never seen by a real desktop or `playerctl`: a program of ours drives them over a private bus. With AntennaPod that now passes with sound (playing, pause, on with the window closed). It offers no next or previous.
- AntennaPod installs a crypto provider of its own: its app record's signing keys may have the same fault as the web view's had (T145).
- Alarms and jobs were never tried with a real systemd, a real sleep or a clock that is set, logind, UPower or NetworkManager. Not tried end to end: repeating and alarm-clock alarms, a job stopped because a condition went, an alarm waking a frozen app, uninstalling or clearing data with a plan. An alarm is lost where its app cannot be started then. A job that waits for the network or the charger keeps the helper running. `JobScheduler.enqueue` is not taken.
- A final "no" can be undone only with `kite-droid settings camera on --app ID`; the settings window does not show refusals.
- **Hidden windows rest only where the desktop says that they are hidden** (not sway 1.10); closed ones always do. Numbers in [MEASUREMENTS.md](MEASUREMENTS.md).
- Starting at login was never tried at a real login: the tests run `kite-droid login` themselves. It needs `kite-droid` on the session's `PATH` (M10). The helper it starts is a plain child, not the systemd unit.
- The question is not put over a full-screen window of ours only; another program's cannot be seen from here. Not shown then, it comes the next time the app's time is used up.
- A part with its own process runs in the app's one (M11.1), and a line in the log says so. A pending result for a screen is not sent. No sticky service is restarted after a crash.
- A drag from the desktop is announced by the kinds the desktop names: files as `text/uri-list` until they are dropped, so a view that asks for `image/*` at the start refuses a dragged file. The drag's icon is a plain one, not the app's shadow. An app that copies what only an `Intent` says replaces the desktop's clipboard with nothing it can use.
- Clipboard and drag were never tried with a real app, by touch, or between two Android apps.
- A file refused when the desktop opens it with an app is only said in the helper's log. "Save to a folder", "Copy" and "E-mail" of the share window were never pressed, nor a real mail program.
- No content providers: every read of a setting logs `Failed to find provider info for settings` (M7).
- No YUV buffers (video, camera: M4, M5). ARM64 apps: the translator is built and runs our test app (M12.1, `kd run --translated`, [translator.md](translator.md)); nothing offers it yet, and its graphics and sound were never tried (M12.2).
- Nothing puts Android's parts where the command looks for them (`paths.android`: `system/`, `apex/`, `product/`, `kite-droid.jar`, `native/`, `bridge/`, and `prepared/` only if carried); where they come from is D1, M9 and M10. The layout is our choice, not the plan's.
- Nothing installs the systemd units (`packaging/systemd/`), nothing goes back to `previous` after a failed start, `passt` and `nftables` are not yet packaging dependencies (M10).
- A `SurfaceView` on top of its window with `setAlpha` below 1 is drawn solid. The cursor's place is exact only in Android's own text fields.
- A screen paused under a see-through one takes a new size only when on top again. Back at the first screen sends `background`.

## Left open in M4

- A refused `pick` is `cancelled` or an error with `errno`: Android's pickers answer "nothing chosen" to both.
- The settings window, for camera, microphone and notifications only takes a yes back. Data kept at uninstall is shown nowhere (`list` leaves it out).
- Never seen on a real desktop: the settings window, its menu entry action, a screen reader.
- M6 adds to `backends/base.py`; `portal.Portal` is per app and answers later.
- A picker is a screen without an activity (`Screen.outside`): the caller is paused, not stopped. Where its asker finishes, it goes too, but the desktop's window stays until answered (no request takes it away); a further `pick` gets `EBUSY`.
- `UriTable` is the app's own side of grants: it protects nothing, the door does.
- Every file handed over costs one `bwrap` (3.5 ms in the test container), in the app's file thread. The person's shown folders are opened in the box and cost none: 1,000 pictures were indexed in 64 ms, and Gallery showed them 0.9 s after its first screen.
- Deciding what is shown looks at the disk on the main loop, as the app starts: a hung network folder that is switched on would hold up every window then.
- The index is sent in pages and made into a table in the app anew after each change: not measured beyond 1,000 files. Music's tags are read by our own `door/mediainfo.py`; video has no thumbnails.
- The app's folders in Pictures and so on are remembered in `apps/<id>/kept.json`; after a reinstall the app gets "Name (2)".
- Not tried: `readonly.py` under Ubuntu's AppArmor profile or on NixOS; the file window of GNOME's or KDE's portal, on X11, and a window that belongs to an app's under a desktop that blocks the parent.

## Left over from M5

- No subtitles, no live HLS, no speed in `MediaPlayer`, no encoders or `AMediaMuxer` for apps in C, no software H.264 encoder ([media.md](media.md)).
- To replace another Android class: add its pair to `runtime/java/nativecalls/targets.txt`. Methods our class does not answer give 0 or nothing.
- D16 (which decoders may be shipped) is the owner's to decide before a release.

## Never seen on a real desktop

- Freezing by a systemd scope's cgroup (tests freeze by signal), memory pressure's own notice, UPower and power saving.

Everything was tried in containers, mostly on the hidden sway desktop. Organic Maps alone was also tried against the real internet.

- `doctor` on the owner's laptop says MISSING: `gir1.2-gtk-4.0` is not installed, so the helper cannot open windows there.
- KeePassDX chose a place and a keyfile and opened a file in the desktop's window; no app's kept address was seen over a restart but our own. Drag-selecting photos in the picker with `EXTRA_PICK_IMAGES_MAX` was tried with one file only.
- The permission questions on a real desktop (also an app of target SDK below 33 with notifications); the question about a folder (focus, where it appears); its "Start again now" button has no test at all.
- The menu, systemd's socket, a token raising a window, an on-screen keyboard, minimising, the title bar's colour, the windows of crashes, hangs and preparation.
- NetworkManager, systemd-networkd, a VPN, no IPv6, `pasta` under AppArmor; a real website over https; a page's video or sound.
- Ubuntu with AppArmor's namespace limit, rootless Docker, a desktop without portals; AMD or NVIDIA; the memory limit (needs systemd).
- Right click, a modal pop-up on a floating desktop, touch with several fingers.

## Working on it

- A new build of Android, or a test that needs a file not listed: `tools/record_files.py build/files-used.txt -- tools/kd test …`, then `tools/files_used.py list build/files-used.txt`. Start from an empty `cache/prepared`, or the compiler's reads are missed. `tools/files_used.py check` names what the list lacks.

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

On the hidden desktop at M4.3, KeePassDX's "create" and "open" show the desktop's window. At M7.3 on the hidden desktop: KeePassDX made a vault in Documents and unlocked it after a restart; AntennaPod added a local folder, its playback service kept it running with the window closed. Last seen at M1.7 and M2: Fossify Notes, Markor, KeePassDX, Aegis, AntennaPod, Tasks, NewPipe and Breezy Weather draw their first screen (290 to 500 ms; 46 to 67 MB of own memory on the processor, about 20 MB more on the chip). K-9 Mail shows its welcome screen since M7.3. Organic Maps' map view works when installed. Only first screens were seen; almost nothing was pressed.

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
- **2027-01-01** M3.7: web pages in apps, drawn in a second box; nine desktop tests on a computer of their own. The web view asked a Google server about a page's form; refused by name. Surprises: T116 to T119.
- **2027-01-01** M4.2: the desktop's file window. The GTK one answers "other" when closed by its title bar (T122), so after any end without a choice the next window waits for a press in the app. All of the home folder cannot be given: it holds the apps' data.
- **2027-01-01** M4.3: Android's pickers and the provider. A pick after a restart hung the link's own reader (T124). KeePassDX and Markor stop at services and `/sdcard`.
- **2027-01-01** M4.1: the door. A descriptor opened for reading could be turned into one that writes, from inside a real box too (T121). The protocol gained `next` for long lists, `left` for many picks and `errno`.
- **2027-01-01** M3.8: preparing on the computer (`setup.py`, `progress.py`), shaders kept with the app. The boot image made here equals the one for all processors. The compiler spins under the 2 GiB limit (T120).
- **2027-01-01** M4.4: the person's folders, MediaStore and downloads. Gallery, Music and Markor do what the step asks. T127 to T130. Writable files now come on a mount of their own too: their descriptors named the real path. Then, on the starting session's word, the question for pictures, videos and music (`permit`, `permissions.py`). `kd test lint` also reads `.worktrees/`: with another session's worktree there, shellcheck, line length and home paths fail on its files.
- **2027-01-01** M4.5: links, sharing, opening with other programs. The desktop lists programs by type from `mimeinfo.cache` (T131); Markor opens nothing without the storage permission, even a file handed to it (T132).
- **2027-01-01** M4.6: copy, paste, drag and drop both ways, and an answer for apps that ask who opens a link or takes a share. A long drag's shadow ended the app (T134).
- **2027-01-01** M4.7: the settings window, in the helper; `remove --keep-data`. Its desk tests install a new app of ours (`tests/apps/gadget`) and take about 2 minutes. T137, T138.
- **2027-01-01** M6.1: the permission table, questions for camera, microphone and notifications, Android's second no, and taking back ends the app. T139, T140.
- **2027-01-01** M7.1: `life_rules.py` and `docs/life.md`. Every limited reason to stay awake is a budget that only the person's use fills again; a timer begun anew would have let an app stay awake by a claim of a moment now and then. Each of 14 protections was taken out once, and a test failed.
- **2027-01-01** M7.2: freezing and ending. A window shown again lost its name (T142); sway tells of no hidden window (T141). Ten apps, nine hidden: 0.07 % of a core at most.
- **2027-01-01** M7.3, points 1 to 4: services (through `ActivityThread`'s own calls), broadcasts, pending intents, claims to the rules. Both real apps tried by a temporary script: KeePassDX passes; AntennaPod needed three things that were not services (no name for media figures, T144; signing keys in the web view's record, T145; an empty memory answer to the web view, T146) and stops at sound. Since Android 14 a finished receiver names the app's thread, not itself (T147). The question and the login start are left.
- **2027-01-01** M7.3, points 5 and 6: the background question and its switch, starts without a window, start at login by one autostart file, boot completed from our side. With no screen resumed the stack looked empty to itself and ended the app (T148).
- **2027-01-02** M7.4, points 1 to 5: notifications, with limits and permission on the desktop's side; a press on an ended app carries what it meant; the life tests are two parts of the run. T149, T150.
- **2027-01-02** M7.4, point 6: media sessions as MPRIS players, one bus connection per app. Tried with AntennaPod and a local folder, without sound. T151.
- **2027-01-02** M5 tried with real apps: five faults of decoding, effects and the display service fixed (T192 to T194); VLC had no sound and its pictures came out of order: mended, with game sounds in OGG and MP3 and encoders with callbacks (T195 to T197). AntennaPod plays on with its window closed: M7.3 and M7.4 done. M7.6: `tests/long/day.py`, `kd test day`. The hour ran: processes, threads, open files and sockets flat; memory to be measured again with swap counted (MEASUREMENTS.md).
- **2027-01-02** M6.5: absent hardware answers at once (location off, no Bluetooth adapter, no sensors, no fingerprint reader, Wi-Fi with nothing of the network); no accelerometer, as the desktop reports no acceleration; location stays refused without a question. Organic Maps seen only to its offline download screen. T152 to T155.
- **2027-01-02** M7.5: alarms and jobs, the plan on the desktop's side and what they mean in the app's data. A helper class that drops unknown messages broke Tasks.org's window test once jobs were sent. T170 to T172.
- **2027-01-02** M9.1a: the SDK's Android 17 image works unchanged (`ApiCheck`, a window); same web view, a month older, no commit list; `system_ext` not needed. `kd fetch` leaves parts marked `asked` alone. T180 to T182.
- **2027-01-02** M5.1 to M5.6, built on a branch of their own: native calls replaced ([redirect.md](redirect.md)), sound ([sound.md](sound.md)), decoding, files, `MediaPlayer`, the NDK's media interfaces, encoding and recording ([media.md](media.md)). H.264 at 1080p60 on the chip costs 0.014 s of a core for a second of film. Found on the way: an app's direct buffers are big-endian unless told; Android's `MediaPlayer` closes its stream at once; FFmpeg's VA-API needs each part named under `--disable-everything`; this chip's driver encodes with a fixed quality only. Not seen: VLC, Fossify Music and Gallery with these films; HLS in `MediaPlayer`; subtitles; encoders and muxer through the NDK.
- **2027-01-02** M5.2 again, at the review: an app with a PipeWire connection of its own could record the speaker and raise its own rights, so the helper plays now and the app fills shared memory (T190).
- **2027-01-02** M6.2: cameras ([camera.md](camera.md)). Recording from a chip-drawn window had never worked since M5.6 (T201); Intel's driver swaps a JPEG's colours (T203). Two ways to make the upload to the chip cheaper brought nothing: mapping its memory is the cost. T200 to T206. Seen on the way, M5's: `AudioSystem.listAudioPorts` and `AudioTrack.native_set_offload_end_of_stream` differ between jar and image; `SoundPool` refuses some Vorbis sounds of Open Camera ("Third header is not the setup header").
- **2027-01-02** M6.3: the microphone. Vorbis films with Android's two headers failed since M5 (T207, SoundPool's Ogg sounds). `AudioTrack.native_set_offload_end_of_stream` is in the image only; left, as Java refuses the call on a track that is not offloaded, which ours never are. `pw-cat` cannot play into a source (T208). T207, T208.
- **2027-01-02** M9.1: recorded with inotify over the tests, the ten apps, real media and the camera (801 files opened); the rest by stated rules. The modules' `.apex` packages (516 MB) are never opened at run time, only unpacked once. T210, T211.
- **2027-01-02** M9.2: one real fetch from Google worked (182 s, 2.92 GB at the most). Dropping the whole `etc` of the virtual-machine module broke every install, as its flags are read (T213); only its machine images are left out.
- **2027-01-02** M9.3; also mended from M9.2: `debugfs` was not found for a person whose PATH lacks `/usr/sbin`.
- **2027-01-02** M9.4: licence check and NOTICE; found that a package's graphics library fits one Android build only.
- **2027-01-02** M9: the addresses of libhwui built into the graphics library are gone; they are looked up during preparation.
- **2027-01-02** M11.1: calls between two processes through a broker, an experiment: safe, fast and light in the tests, with what is not shown yet, in [binder.md](binder.md) (T220 to T225).
- **2027-01-02** M10.2: `tools/kd package` makes the archive, `.deb`, RPM and Arch package (0.1.0) with FFmpeg's source beside them; `--microg` adds `kite-droid-microg` (recipe only until M11.3); `--test` installs, uses and removes them on four systems. D2 and D16 decided, M9.4 done. T240 to T246. All four systems pass (Debian and Fedora before the last change, which touches only what an older `pasta` is told). M10.1: fourteen findings mended (six of screen sharing, T247), five fuzz targets, written up in [security.md](security.md); open are M11.2 and the hour of fuzzing each.
