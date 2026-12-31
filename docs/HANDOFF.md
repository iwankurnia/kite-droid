# Hand-off

**Read this first. Keep it short: replace the state below, add one entry to the log.**

## State (2027-01-01)

- The proof is finished; its source is in `proof/`. The Android files, apps and containers it used were deleted. `proof/README.md` says how to rebuild it.
- The design and the plan are written. **The runtime starts** (M1.2, M1.3): `tools/kd build`, then `tools/kd run --class org.kitedroid.Main`; `platform/` makes what Android needs beside its files, once, into `cache/prepared/`. `tools/kd` (M0.1) builds and tests in a container, and checks style and our own rules (M0.2). `tools/kd fetch` gets the pinned parts and unpacks Android into `cache/android/` (M0.3). `tools/kd build` compiles our Java into `build/kite-droid.jar` and lists what it needs from Android in `build/api.txt` (M0.4). It also compiles C on both sides (M0.5): `build/native/` against Bionic, `build/bridge/` in a second image with Debian 12's glibc 2.36, which `tools/glibc_check.py` then holds it to. `tests/desk/` has the hidden test desktop (M0.6): a headless sway in its own image, with someone who looks, reads, presses and types. **M0 is complete.** M1.5: **an app starts** up to `Application.onCreate`: `tools/kd run build/tests/hello.apk --until application`; `start/AppStart` does it in two halves, `prepare()` (knows no app) and `bind(apk)`. M1.1: `Hidden` is the one way to private members. M1.4: every system service exists for Java (`services/`): a handler answers what docs/SERVICES.md says must be answered, for display, input, locale, users, storage, thermal and autofill; the rest is empty and counted. M1.6: **screens** open, close, answer and are made anew as on Android, within the app: `kd run APP.apk` now opens the app's first screen and ends when the last one closes (`--until screen` ends once it is resumed). `screens/LaunchRules` decides (plain Java), `screens/ScreenStack` drives the life cycle with Android's own `ClientTransaction`s. M1.7: **an app draws its first screen.** `kd run APP.apk --picture out.png`. The window is Android's real `ViewRootImpl` with a stand-in window session (`services/WindowHandler`); there is no surface (`runtime/native/window.c`), so `window/PictureWindow` draws the views into a bitmap. `start/Changes` sets compatibility changes by the app's target version. A permission request is answered at once, what is held granted and the rest refused (`ScreenStack.answerPermissions`); there are no sensors (`runtime/native/sensors.c`).
- **Real apps:** `python3 tests/apps/fetch.py` downloads the ten apps of `tests/apps/known.toml` (pinned from F-Droid, into `cache/apps/`, never into the repository); `tools/kd test apps` runs each in its own sealed container, three at a time, and reads the pictures (`build/apps/`) with OCR.
- **M1 is complete.** M2.1 (experiment): **GTK 4 from Python shows another process's graphics buffers at 1080p60**, no C helper needed; D4 is decided. What M2.4 and M2.5 need from it is below. M2.2: **the bridge**: code of the desktop's libraries runs on any of Android's threads, 11 ns a call; Mesa starts through it, also on the chip. M2.3: **windows as on a phone**: dialogs, menus, spinners and pop-ups have their place and the right one has the focus, without a surface then. Next: `tools/plan.py next`.
- M2.4: **Android draws with the graphics chip** ([graphics.md](graphics.md)), under `kd run` too; `--no-chip` leaves it to the processor. Every window has a real surface; until M2.6 its last picture is only kept, for `--picture`.
- `tests/runtime/screens/ScreensTest.java` compares the life cycle as whole lists, with the main thread looping as in an app; the test app's screens write down every step (`tests/apps/hello`, `Recording`).
- Java tests that need Android are `tests/runtime/java/*Test.java`, each in the package of what it tests; `tests/runtime/app/AppTest.java` checks what Android tells a bound app (`test_app.py`). The fixture `java_in_android` compiles such tests.
- Our test apps are `tests/apps/*/`, built by `tests/apps/build.py` into `build/tests/`, signed with a key that is thrown away. **Nothing an app writes is kept**: its folders are scratch ones inside the container (M3).
- **D8 accepts the classes jar as `--lib`**, without a warning; `javac --release 17` takes it on the class path.
- `tools/kd test` runs its eleven parts at the same time (four inside Android, as `kd run` is: sealed, no network, no capability) and prints each whole, in a fixed order; the real apps, if downloaded, draw their pictures before that. `tools/kd test java` runs the Java tests alone.
- In `cache/downloads/`: `system.img`, `product.img` (only its web view is unpacked), `manifest.xml`, `sbom.spdx.json`, `android-classes.jar`, `r8.jar`, `aapt2.jar`, `apksig.jar`.
- **`tools/kd clean` deletes the downloads too** (1.7 GB). Google deletes old builds, so a checked copy of the first four files is in the owner's home folder, in `kite-droid-backup/android-17174557/`. Put them back into `cache/downloads/` and `tools/kd fetch` accepts them. The copy is on the same disk: it does not protect against a disk failure. Do not change or delete it.
- A test that needs Android's files is marked `needs_android`, one that needs the graphics chip `needs_gpu` (`tests/conftest.py`). `ruff`'s rules are the pinned version's own defaults.

## The ten apps (M1.7)

Last full `kd test`, on the laptop of [MEASUREMENTS.md](MEASUREMENTS.md); 600 x 1000 pictures, sealed containers, no network. "Own" is private dirty memory when the picture is drawn; "unanswered" is how many different calls nothing answered.

| App | First screen | Own | Unanswered | Result |
|---|---|---|---|---|
| Fossify Notes 1.7.0 | 302 ms | 46.1 MB | 46 | its editor |
| Markor 2026.10.0 | 362 ms | 53.4 MB | 43 | its introduction |
| KeePassDX 4.6.3 | 385 ms | 66.1 MB | 40 | start screen with its coach mark |
| Aegis 3.4.3 | 333 ms | 46.7 MB | 43 | welcome |
| AntennaPod 3.13.0 | 287 ms | 62.0 MB | 59 | home |
| Tasks 15.15 | 460 ms | 66.5 MB | 69 | welcome |
| NewPipe 0.29.3 | 496 ms | 66.8 MB | 60 | "Live", with its network error (no network) |
| Breezy Weather 6.2.3 | 358 ms | 57.0 MB | 54 | no location yet |
| K-9 Mail 26.1 | 470 ms | 57.6 MB | 57 | **fails:** "Upgrading databases" for ever; it waits for a service of its own (M7) |
| Organic Maps 2026.12.26 | - | - | 18 | **fails:** `liborganicmaps.so` not found; it is compressed in the package and nothing unpacks it (M3) |

NewPipe's only word of its own is its title, so that run proves less than the others. K-9's and Organic Maps' expected words were taken from their resources and have never been seen drawn.

## Graphics buffers in GTK 4 (M2.1)

**Yes**, from Python alone. All numbers are in [MEASUREMENTS.md](MEASUREMENTS.md); the traps are T76 to T80. The experiment (`experiments/dmabuf/`) was removed with M2.5; its widget lives on in `host/kitedroid/layers.py`.

- 60.0 pictures a second and none lost, for 4 to 7 % of one core, on Wayland and X11, with GTK's OpenGL and Vulkan renderers. A picture that does not change costs nothing. Three buffers are enough.
- GTK's callback comes for every buffer, on the main thread, and no picture was torn.
- A widget of our own puts the picture on whole pixels (`Layers`), in a `Gtk.GraphicsOffload`. `Gtk.Picture` blurs under a title bar at 125 and 150 %.
- **Without shared buffers:** plain memory costs 18 % where the window has a chip, 29 % where there is none, and only in BGRA (RGBA: 192 %). The app's painting comes on top. PROTOCOL's `shm` names the byte order with the same `fourcc` as `buffer`.
- With GTK's Cairo renderer, ask for plain memory: graphics buffers cost 263 % there and lose pictures.

## The bridge (M2.2)

[bridge.md](bridge.md) explains it. `kd_bridge_find("libEGL.so.1", "eglInitialize")` in `libkd_bridge.so` gives a function that Android's threads can call; `kd_bridge_wrap` does the same for an address, such as one from `eglGetProcAddress`.

- The graphics driver uses it (M2.4).
- `host/kitedroid/hostlibs.py` finds the desktop's libraries (87 files here, 0.07 s); `kd` shows them at `/host` in the containers of the Android tests and of apps.
- `kd test bridge` takes 7 s. `kd test distros` starts Mesa from Debian 13, Ubuntu 24.04, Fedora 43 and Arch inside Android; it is not part of `kd test`, and its four images take some minutes to build the first time and about 3 GB.
- Android's functions must not be handed to the driver as callbacks (`glDebugMessageCallback`, `eglSetBlobCacheFuncsANDROID`): there is no way back into Bionic.

## Drawing (M2.4)

- `Layers.picture(root)` reads a window's last picture. `layers.c`'s `show()` is where M2.6 takes each picture and its fence, and gives it back with `kd_picture_release`.
- **For M2.6:** the desktop places the layer, not the window: it is larger by the room for the shadow (T88). `nSetIsolatedProcess` gives the render thread its own timer (T17).
- `kd test apps` draws each app with the chip and without, and compares: 99.8 % of pixels or more are alike in all eight. `kd test test_layers` scrolls a list at 1080p.
- An app takes about 20 MB more with the chip than without: Mesa, the shaders and the render thread. M8 looks at memory.

## Windows (M2.3)

- `WindowSession` keeps the windows, their order and frames; `Placement` asks Android's own `WindowLayout`; `Focus` tells the view roots; `ScreenStack.resize(width, height, density)` reaches every window and the display service. Calls may come from any thread.
- Windows of a screen that is hidden are neither placed anew nor focused; they ask again before they are shown.
- `AppWindow.input` is our end of the input channel, for `InputEventSender` in M2.6. Nothing is sent yet.
- `tests/runtime/window/WindowsTest.java` opens each kind of window of the test app and reads the picture. `Driven` is what it shares with `ScreensTest`. `KD_TEST_PICTURES` names a folder to keep the pictures in; `kd` does not pass it on.

## The desktop side (M2.5)

- `python3 -m kitedroid.daemon --app SOCKET APP_ID TITLE` (with `PYTHONPATH=host`) listens, opens a window on `hello`, and ends when its apps have gone.
- `messages.py` is the only reader of an app's JSON; `connection.py` closes on anything wrong; `layers.py` draws and sends `released`; `window.py` sends `configure`, `frame`, input.
- Under sway the window has no title bar (the desktop draws it, and the test desktop draws none), so T77's case is only reached on other desktops.
- The desk test sends plain memory only; graphics buffers and fences are first exercised by M2.6. Touch with several fingers cannot be made on the test desktop (`keys.Fingers` holds the bookkeeping).

## Joining the two (M2.6)

- With `KD_SOCKET` set, `Main` says hello to the desktop's helper, takes the window's size and shows every window as a layer: `link/`, `window/{Presenter,FrameClock,InputEvents}`. `kd run` itself does not start the helper yet; `tests/desk/test_app_window.py` does, in a container of its own (`kd test`, part "apps in windows").
- Frames: a window draws after the desktop's `frame`; nothing asks while nothing changes. Measured standing still for 10 s with the test app: 0.00 s of processor, no wake-ups (app and helper).
- A new picture wakes the main thread through a pipe from `layers.c`; the last picture is kept until the desktop releases it.
- Six faults came out only with a real window: T93 to T98. The first is Android's own and needs `tools/symbols.py` to find two functions in the pinned `libhwui.so`.
- The real apps' test closes NewPipe's notice with its OK button, and reads with three of tesseract's page modes (a filled button is only found by its default one).
- Hidden window: nothing is drawn and `postDelayed` goes on, at up to 100 ms late (T98).
- Not covered by a test: right click, a modal pop-up on a floating desktop, graphics buffers on AMD or NVIDIA.
- Known limit: only the main thread's `Choreographer` follows the desktop.

## Pictures inside a window (M2.7)

- `SurfaceView`, `GLSurfaceView`, `TextureView` and native activities show their pictures; the test app is `tests/apps/surfaces`, the test `tests/desk/test_surfaces.py` (moving colours in the right place, while scrolling and while resizing). `window/InnerSurfaces.java` keeps their places; each is a layer of the same `present` as its window, so both change together. `crop` is new in PROTOCOL.md: a surface half scrolled away is cut off.
- A layer under the window shows through the hole Android leaves, and a layer with see-through parts is blended by GTK. So the plan's second way, drawing it as part of the window, was not needed and does not exist. **Not handled:** a `SurfaceView` on top of its window with `setAlpha` below 1; it is drawn solid.
- **Buffers go back only when the desktop says `released`,** which is as of the last `present` it received. All fences of a present are joined into one file, so none can be lost. Settles both notes from review.
- **Riskiest:** (1) the helper takes a buffer as read two ticks after it left the picture (T100). It is a rule of thumb, held up by the kernel's own waiting on the buffer; no proof that the chip is done. (2) `keep_pace` and `say_ready` in `layers.c`: they stand between a drawing thread, the main thread and Android's locks (T99, T101). (3) `InnerSurfaces` pairs a surface's place with the window's picture by the number that `positionChanged` gives; a wrong pair shows as one frame out of step.
- T18's fixed place is not used: `layers.c` asks for the field `Surface.mNativeObject` by name, and the start stops when it is gone.
- **Shattered Pixel Dungeon and Organic Maps** compress their libraries, which only installing unpacks (M3.3). With the libraries stored (repackaged for a trial, not kept), both opened: the game's title and its introduction are drawn right, without sound or music (M5). Organic Maps stops at its request for the world map, so **its map view was not seen**. That is why M2.7 says "doing"; look again once M3.3 installs apps and there is a network.
- **For M3.2:** the box has a network namespace of its own too. Raise `net.unix.max_dgram_qlen` in it, or log lines get lost (T6).
- An app that goes on animating while hidden is woken ten times a second for the first minute and once a second after it, until it is seen (M2.8; `FrameClock`)

## Text, cursor, title and theme (M2.8)

- **Text:** `InputMethodHandler` hears which field has the focus, `TextInput` tells the desktop (`text-input`), and `host/kitedroid/entry.py` turns GTK's input method on only while there is one. What is typed comes back through `InputEvents`. Nothing logs it; for a password the desktop is told so (no suggestions)
- **Dark and text size** come from the settings portal and GTK (`theme.py`) and reach the app as a new configuration: activities that do not handle it are made anew, as on a phone
- **Title and colour** are the front activity's task description. **Back at the first screen** sends `background`; a click or the focus brings the app back
- **Tried only on the hidden desktop:** no on-screen keyboard was seen to come up; sway does not minimise, so `background` was tried only as "closes nothing"; the title bar's colour and the mouse's back button were not looked at; the cursor's shape and the field's kind were read once from the helper (not in a test)
- **Limits:** where the cursor is is known only in Android's own text fields (else the whole view's corner); a pointer that is a picture of the app's own shows as the arrow

- **A test failed once** in M2.8's first full run: `test_pictures_follow_the_size_and_old_buffers_go` counted 22 files open where 13 were after 20 sizes. It passed six times side by side and in the next full run; the cause was not looked for

## The command (M3.1)

- `host/kite-droid` runs `host/kitedroid/cli.py`. `--json` works on every command.
- `paths.py` has the XDG folders and `check_app_id`, which every id passes before it is part of a path. The one setting so far is `chip`; nothing reads it until `run` exists.
- `doctor.py`: `gather` looks, `judge` says. MISSING: kernel 5.9, x86-64, user namespaces, `bwrap`, GTK 4.14 for Python. The rest only limits.
- `kd test distros` now also runs `tests/distros/doctor_check.py` in the four systems (with everything, with parts deleted, with namespaces refused by a filter of its own). Its images hold GTK, bwrap, pasta and the portal too.
- **Seen on the owner's laptop:** GTK 4 is there, its Python typelib (`gir1.2-gtk-4.0`) is not, so `doctor` says MISSING and the desktop helper cannot open windows outside the containers
- **Not tried:** a real Ubuntu with AppArmor's limit, a real desktop without portals or PipeWire, rootless Docker

## The box (M3.2)

- [security.md](security.md) says what it protects and what not. `box.py` builds bubblewrap's words from a `Box` and starts it; `box_inside.py` is the short helper that sets the limits and makes the log's socket within the box's own network; `seccomp.py` is the filter for system calls.
- **An app really is 10100 now**, in `kd run` too (`start.sh` takes the number itself). The settings file still has to look like user 0's: `binder.c` answers `fstat` for that one file (T56). `getuid`'s stand-in is gone.
- `tools/boxed.py ID CLASS ...` runs a class in the real box inside `kd`'s containers; `--refused FILE` lists the system calls that were refused. The real apps, their windows and the ways out of the box (`tests/runtime/test_box_escape.py`) go through it. `kd run APP.apk` still uses `start.sh`, without the box: it does not know the app's id beforehand.
- **`kd`'s containers changed:** those with Android have the capability `SETFCAP` (to map 10100), those where boxes are made also `unmask=ALL` (to give a box its own `/proc`). Podman's words; real Docker would want `systempaths=unconfined`.
- **Start time:** 46 ms more than without the box; the limit is 50 ([MEASUREMENTS.md](MEASUREMENTS.md)).
- **A box failed to start once**, in the first full run and not explained: in `test_no_other_process_is_seen_or_reached`, in the case *without* a process space of its own, bubblewrap ended before the box was ready. What bubblewrap said was not kept then; the tests print it now. It did not come back in some 1,450 starts under load, 640 of them of the real box. If it does, read that output first
- **Where Android's parts are** for the real command is my choice, not the plan's: `paths.android` with `system/`, `apex/`, `prepared/`, `kite-droid.jar`, `native/`. Nothing puts them there yet (M3.7, M10). The command has not been run for real outside the tests.
- A debug-key package is installed with a warning; an unsigned one is refused. A proven key change counts only where the old key's lineage allows access to installed data.
- `kd test` has a part "installing", in a container with boxes and a 12 MB disk at `/tiny` for the full-disk test.

## Starting (M3.4)

- **After the review (2027-01-01):** whatever comes from an app or its box is read at `connection.READ_LAST`, behind drawing; use it for every new source of the kind. No long work with the library's lock held: the helper waits for it on its main loop, with all windows. A window closed before the first picture just goes. The icons of eleven real apps were looked at and are right, one-colour ones too.
- `kd test` runs six containers at a time, the longest first (`PARTS_AT_ONCE`, `Part.minutes`): with all twelve, tests that wait for a window failed now and then.
- `kite-droid run ID` (what the menu entry runs) and `stop ID`. `client.py` asks `kite-droidd` on `$XDG_RUNTIME_DIR/kite-droid/control.sock`, one JSON line each way, this user's processes only; where nothing listens it starts one (log: `logs/helper.log` in the state folder). `packaging/systemd/` has the socket and service units; **nothing installs them yet** (M10).
- `daemon.py`: one window at once with the icon on the app's splash colour, then the box; `run` answers at the app's first picture, which also calls `library.started`. A start that fails says so in the window and keeps `previous`; **going back to it is nobody's job yet**. The helper ends 10 s after the last app.
- A running app holds a lock on `apps/<id>/running`, so `remove` cannot take it away: the command ends it first. `install` holds no lock while it asks the person.
- Code prepared for other Android parts is made again by `run`, before the helper is asked, so that start's window comes late.
- Not seen: a real desktop's menu, systemd's own socket, an activation token raising a window (the test desktop does not show it), the drawing path outside a container.

## Network (M3.6)

- An app with `INTERNET` gets a `wlan0` by `pasta` (`network.py`), with rules of `nftables` that close the computer's own addresses; [security.md](security.md) "The network" says what stays open. Every failure to read the addresses or set the rules takes the network away. `box.py` does it all before the gate opens; `box_inside.py` sets the rules.
- Names: Android asks `/dev/socket/dnsproxyd`; `names.py` answers with Gio's resolver, bounded. State: `connectivity.py` (netlink events, NetworkManager, systemd-networkd) to `services/ConnectivityHandler`. **Never validated without NetworkManager or networkd saying so.**
- Settings: `network` (also `--app ID`), `certificates` (off).
- **New needs:** `passt` and `nftables` (packaging, M10), `/dev/net/tun`. `doctor` checks both programs.
- **Cost:** starting the box takes about 33 ms more with a network (23 to 55 ms in the test container, without ART's own start), and `pasta` holds about 16 MB for each app (PSS).
- **A timing test under load:** `test_an_app_that_never_stops_talking_leaves_time_to_draw` got 45 and 49 redraws (it wants more than 50) in two full runs while the network tests had a part of their own, a container more at the same time. They now share the "installing" part, and it passes. Alone it passed 15 of 15.
- **Not seen:** a real desktop, its NetworkManager or networkd, its resolver, a real internet connection, a VPN, a computer without IPv6, `pasta` under Ubuntu's or Debian's AppArmor profile. **Organic Maps' download and map view (M2.7) were left to the reviewer.**

## Stopping, crashes and logs (M3.5)

- **Closing:** the window goes at once, the app gets `close` (its screens pause and stop, `window/Life`), and the box is killed two seconds later. It does not end by itself before that. `stop ID` answers when nothing is left, `--now` skips the wait; a `run` while an app is closing starts it anew afterwards.
- **A crash** is described by the app's own side: `start/Crash` (Java) and `runtime/native/crash.c` (signals, on real faults, stack overflows and `abort`; program counters and offsets, no names of functions) print after `KD-CRASH`. All of it is the app's text: `life.clean` cuts and clears it, the window has our title and buttons and no markup, and nothing starts again without a click. An end with code 0 is a normal one.
- **Not answering:** only after input (`ping`/`pong`, PROTOCOL.md), 5 s, never in a window out of sight. The app's main thread answers behind what it was given.
- **Logs:** `<state>/logs/<id>.log` and `.log.1`, 1 MB each, 0600 in 0700, written in pieces (32 KiB or 5 s): Android's messages from level I, what the box printed, and lines of the helper's own. `kite-droid logs ID`; `remove` deletes them.
- **Not seen:** a real desktop (the windows' looks, the launcher's grouping of them), a crash on a thread the app made itself in C, an app that fills its log for hours.

## Web pages (M3.7)

- **Apps show web pages,** drawn by a second process in a box of its own (`children.py`, [security.md](security.md)): the web view binds its service, `services/DrawingProcesses` asks the helper (`child`, PROTOCOL.md), and `start/ChildProcess` runs the service there. Binder is stood in for by `link/Relay`, which copies parcels word by word, with files and objects. So only `kite-droid run` shows pages; `kd run` has no helper and shows none.
- The web view is in the product image; `kd fetch` unpacks `product/app/webview` alone (316 MB). `android/product` belongs to the Android parts, beside `system` and `apex`.
- **Calls home:** a form in a page made it ask `content-autofill.googleapis.com`; `names.py` refuses that name. Nothing else was asked in the test's ten seconds. Metrics and safe browsing are switched off in every app's manifest data (`InstalledApp`), which no test sees.
- **Measured** (test container, hidden desktop): page shown 2.6 s after the click, app start included; PSS 230 MB the app and 166 MB its drawing process; a still page takes no processor time (0 to 20 ms in 5 s).
- **Not seen:** a real desktop or website, https, an app with two web views, a page's video or sound, typing into a page, AMD or NVIDIA, the memory limit (containers have no systemd), a computer under load where the 20 s wait for the process could run out.
- **Follow-up:** the two processes share memory through unlinked files in the app's cache (there is no ashmem); a memfd would keep it off the disk.

## Next

- Run `tools/plan.py next`
- **What runs today:** `platform/start.sh` starts Android in the test container, `python3 -m kitedroid.daemon --app SOCKET ID TITLE` is the desktop's side, and `tools/boxed.py` starts an app in its box beside it (`tests/desk/test_app_window.py` `open_app`). `kite-droid run` has to do both, sealed off
- **Organic Maps' map (M2.7):** on 2027-01-01, with a real internet connection, it downloaded its 62 MB overview map and drew it right; moving and zooming worked, the map was there after a restart, a still map took no processor time, and the app 397 MB (PSS). It showed that an app's part of external storage lay in the box's memory (64 MB, lost at the end): it is on disk now, `external`, `obb` and `media` in the app's data folder.
- **M8 (memory) is skipped for now**, on the owner's word; **M9 follows M7**

## Waiting for the owner

- **D1** renting a machine for a few hours to build Android: before M9. Development needs nothing: Google's ready-made build works
- **D14** the memory goal, 100 MB per app: before M8.2
- everything marked "Proposed" in [DECISIONS.md](DECISIONS.md): silence means the plan's choice stands

## Known gaps in what was proven

- **Only first screens were seen**, of ten apps and our own; nothing was pressed
- **Dialogs and popups** now get a window like any other and are drawn into the picture, but none was tried
- **No surfaces:** `SurfaceView`, `TextureView` and video draw nothing into the picture (M2, M5, M9). Windows are placed on a screen without bars, and nothing is told of focus, so no cursor blinks and no keyboard is asked for
- **Nobody is asked for a permission** (M6): the request is refused at once. An app that asks again every time it comes to the front would then do so without end; none of the ten does
- **No sensors** (`runtime/native/sensors.c`) until M6.5 makes them a service of ours
- **A screen paused under a see-through one takes a new size only when it is on top again**; a phone makes it anew at once
- **Back on the first screen closes it.** Android 12 moves the launcher's screen to the back instead; what Back does on a desktop is M2's to decide
- **Services, receivers and pending intents** are not there: with the last screen the app ends, whatever else it wanted to do (M7). K-9 Mail's first launch waits for one
- **One wake-up every 30 s while a screen is open**, from a thread of Android's tracing (`TracingMuxer`) that looks for a tracing service there is none of; most likely started by ProtoLog
- **Compressed native libraries are unpacked only by installing**; `kd run APP.apk` and the apps test start the file itself. `uses-library` is not filled in (`sharedLibraryFiles`)
- **Under `kd run` some twenty error lines `Found user/group name ... in '/etc/passwd'`** appear: Bionic reads the container's file. The box has none
- **`api.txt` holds what our code calls, not what it overrides or has to implement.** Handlers are checked against the running interfaces at every start (M1.4). Other overrides (`Binder.queryLocalInterface`) and callbacks are not
- **Every read of a setting logs an error** (`Failed to find provider info for settings`): the activity service gives no provider yet (M7; M1.6 did not include it). Opening a screen reads some twenty. Android answers with the default
- **An unanswered `float` is 0**, as the step says; the proof answered 1. If animations stand still once there are windows (M2), look at the window service's scales
- **What `kd build` compiles for the desktop's side is checked, not tested:** `kd test` builds `bridge/hello.c` again with the build container's newer compiler and loads that. The file made on glibc 2.36 was loaded once by hand
- **The bridge was tried with Intel's chip and without one.** NVIDIA's EGL opens more libraries by name than its files say they need, and `hostlibs.py` does not list those. Lists of drivers that name an absolute path (NixOS) are found, but the path does not exist in the box
- **Only the tests in `tests/desk/` and `tests/runtime/` get the graphics chip**, for those marked `needs_gpu`
- **On the hidden desktop the document portal does not work** (no FUSE in the container), and screen sharing was not tried, with or without the chip
- **`tools/kd test` takes three and a half minutes** (2027-01-01; it was 70 to 80 s when this was first written, and nobody looked why it grew) with the ten apps downloaded (`kd test apps` alone 18 s, three apps at a time). Without them that part says it is skipped, and why. A look at the desktop's screen costs about 0.8 s: 0.2 s to see that it is still, 0.5 s to read it
- **Images take about twice their size** under rootless Podman, which keeps a copy with other owners for `--userns=keep-id`
- `.github/workflows/check.yml` has never run: it assumes the hosted Ubuntu 24.04 runner has a Podman that works without root
- **M2.1 saw one Intel chip only.** AMD and NVIDIA were not there to try. NVIDIA's own driver may not wait by itself for a picture that is still being drawn: a fence has to come with it (M2.4), and GTK 4.18's builder has no place for one
- **M2.1 ran on an unreal screen** of about 62 Hz: no real monitor, no several windows on top of each other, no resizing, no window moving between screens. On X11 GTK gives no presentation times, so there "shown" means painted. A server of X11 alone (Xorg) was not tried, only Xwayland
- compiling against Android 17's real classes was never tried; the proof used an old set and home-made stubs. The jar was looked into: it holds the hidden classes the proof used (M0.4)
- on Google's build only three apps were tried, without sound, video, camera or web pages
- apps never talked to each other (M11)
- `tools/kd` was run with Podman and with the `docker` command talking to Podman; **real rootless Docker was not tried**, nor Fedora with SELinux, where the mounts may need a label option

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
