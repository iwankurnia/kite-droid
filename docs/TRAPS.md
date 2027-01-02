# Traps

Every one of these cost time in the proof. Steps name them by number; name them in code comments too. Add new ones at the end
of their group with the next free number, and never reuse a number.

## Runtime and start-up

- **T1 Settings file.** Android reads its settings (`ro.*` and others) from `/dev/__properties__`. A **single file** in the old one-area layout still works, no
  property service is needed. `proof/scripts/props.py` shows the layout.
- **T2 Module list and linker configuration.** The runtime wants `/apex/apex-info-list.xml`, which Android writes at boot. Write it first; then Android's own
  `linkerconfig` tool generates `/linkerconfig`. A hand-written configuration does not hold up.
- **T3 Boot image and memory cleaner.** The boot image Android ships is made for a collector that needs `userfaultfd`, which sandboxes refuse. Build our own with
  `dex2oat64` for concurrent copying (`-Xgc:CC`, `speed-profile` with Android's own two profiles, base `0x70000000`): 4 seconds. Without a boot image, memory and start time multiply.
- **T4 `-Xnorelocate`.** Without it the runtime makes a private, moved copy of the boot image: 14 MB more per app.
- **T5 Boot class path.** Its order matters: the runtime's own module, then the system, then the other modules by name. The lists are in each module's `etc/classpaths/bootclasspath.pb`. The compiled
  boot image covers it only up to `core-icu4j.jar`. The helper program Android has for this crashes outside Android; read the lists directly.
- **T6 Logging.** Without somebody listening on `/dev/socket/logdw`, every message is lost, crash reasons included. Listen from the very first run. Write on a second thread, or bursts are dropped. A network namespace of its own also has its own `net.unix.max_dgram_qlen`: 10, where the desktop has 512. `liblog` never waits, so the eleventh message in a burst is lost. The number counts in the network space that the *listening* socket was made in, so the box's log socket is made inside it (`box_inside.py`).
- **T7 Native calls to missing services.** Native code looks for services through the binder driver and waits five seconds each time. The stand-in driver answers "there is a service list, but it is empty" at once. For sound,
  the property `audio.service.client_wait_ms=1` ends another wait of five seconds. Two more
  waits have no end: before it opens `/dev/binder`, Android asks with `access` whether it is there, and tries again every second if
  not; and before that it waits for the setting `servicemanager.ready`.
- **T8 Shared memory.** Android falls back to an old shared-memory driver. The property `sys.use_memfd=true` switches it to normal Linux memory files.
- **T9 Prepared app code.** Run `dex2oat64 --compiler-filter=verify` once when an app is installed (1 to 4 seconds). WhatsApp's own memory went from 168 to 58 MB with it.
- **T56 The settings file must be user 0's.** Bionic takes `/dev/__properties__` only if, as seen inside, user and group 0 own it and nobody else may write it; otherwise Android has no settings at all. In
  the box everything of the person's belongs to 10100, and no other number exists, so `libkd_binder.so` answers `fstat` with user 0 for that one file. A program that runs without our libraries has no settings. A value of 92 bytes or more lies elsewhere in the file, **after** its record: bionic adds the offset as a number without a sign, and one before it crashes.
- **T57 Android's linker loads libraries from a few folders only.** Ours is refused with `is not accessible for the namespace` from `/src` or `/tmp` inside the container, and accepted from `/data` and from any folder that is
  in memory (tmpfs). So a trial from `/tmp` on the computer works and the same file in `build/` does not. `kd` mounts `build/native` at `/data/kitedroid`.

## Starting an app

- **T10 The order is fragile.** Follow `proof/src/App.java`, which follows Android's `ActivityThread.handleBindApplication`. Compare with the source before changing it.
- **T11 `sMainThreadHandler` must be set.** Otherwise the first app that saves settings from another thread stops.
- **T12 Shared settings block.** `ApplicationSharedMemory.setInstance(ApplicationSharedMemory.create())` before anything draws.
- **T59 A keyboard's layout cannot be loaded from its file.** `KeyCharacterMap.load(name, text)` does not load the text: it lays it over the virtual keyboard's map, which it asks the input service for, so inside that service it calls
  itself until the stack is gone. Make an empty full map from a parcel and lay Android's `Virtual.kcm` over it (`nativeObtainMapWithOverlay`); the text must say `type OVERLAY`.
- **T13 "Close this and those below".** `finishAffinity` may close only the screens that exist when it is called. The proof first also closed a screen opened a moment later, and WhatsApp's welcome page vanished.
- **T61 An app's number brings the app's rules.** Once `getuid` says 10100, ART refuses to load code from a file the process may write to: `Attempt to load writable dex file`, and the runtime does not even start when the file is our own jar.
  Our jar and the app's package must be read-only to the process: a read-only mount, or mode 0444 with no capability.
- **T62 "No answer" means "granted".** A call that returns a number gets 0 from an empty stand-in, and 0 is `PERMISSION_GRANTED`, `SIGNATURE_MATCH` and the request state "granted". Every service that decides what is allowed needs a handler:
  permission manager, permission checker (`checkOp` too), package manager, app operations (0 is "allowed"), and the activity service's `checkPermission*` and `checkUriPermission*`.
- **T63 `Map.copyOf` fails on Android's `ArrayMap`** with `UnsupportedOperationException`: its set of entries cannot be turned into an array. Use `new HashMap<>(map)`.
- **T64 A package file read the public way has no intent filters.** `getPackageArchiveInfo` drops them, so parse with `PackageParser2` and keep them (`PackageReader`). And what `PackageInfoCommonUtils` is asked for
  must include `MATCH_DIRECT_BOOT_AWARE` and `..._UNAWARE`, or the info holds no activity at all.
- **T65 A screen's token must not be a `Binder`.** `ActivityThread` takes a `Binder` for a token it made itself, and `Activity.recreate` then does nothing, without a word. Use an `IBinder` of another kind.
- **T66 `systemMain` makes no profiler.** After the first resume `ActivityThread`'s idle handler reads `mProfiler` and throws. Put one in.
- **T67 Without a surface, set `ThreadedRenderer.sRendererEnabled` false,** or Android looks for SurfaceFlinger. Setting the activity invisible does not work: `performResume` then insists it called `finish()`.
- **T68 A configuration change is counted with `diffPublicOnly`.** `diff` also reports the window's bounds, which no `android:configChanges` names, so every screen would be made anew on a resize.
- **T69 Without `AppCompatCallbacks` every compatibility change reads as on,** also those the image marks `disabled`, and whatever the app targets (`Compatibility.isChangeEnabled`). `start/Changes` puts it right: keep it before the
  app's first code. ART keeps a list of its own (`VMRuntime.setDisabledCompatChanges`).
- **T70 A real `ViewRootImpl` with no SurfaceFlinger needs two native answers** (`runtime/native/window.c`). `createSurfaceChecked` answers `NO_INIT`, which Java throws as an `IllegalStateException` nobody
  catches: answer `NO_MEMORY`, which `ViewRootImpl` expects, and it lays out without drawing. `Transaction::apply` then crashes (segmentation fault): make it do nothing. Since M2.4 the first makes a real `SurfaceControl` with a token nobody else knows, and the second forgets the changes.
- **T71 `ViewRootImpl` warms the graphics allocator at the first window,** on a thread of its own, and hwui aborts with `gralloc-mapper is missing` in a box with no graphics device. Set the private `sPreInitializedBufferAllocator` (T22).
- **T72 An app that targets 35 or later draws from edge to edge.** Its content lies under its own title bar unless it asks for room (`fitsSystemWindows` or an inset listener). A real phone does the same: not a fault of ours.
- **T73 The jar we compile against is an older Android 17 than the image,** so a class new in the image (`AddWindowResult`) is missing: add a stub in `runtime/stubs`, which is compiled but not packed. `tools/api_check.py` then holds it to the image.
- **T74 A native service that is not there is waited for.** libsensor asks `sensorservice` for five minutes and then ends the process, on the main thread, as soon as an app asks for the sensor manager; the log says nothing.
  Answered at libsensor's own methods (`runtime/native/sensors.c`). When an app stands still without a word, send the process `SIGQUIT` with `--log I` and read the main thread's stack.
- **T75 A permission request is an activity** (`android.content.pm.action.REQUEST_PERMISSIONS`), of an app that is not there: unanswered, `requestPermissions` throws `ActivityNotFoundException`.

## Windows and graphics

- **T14 A second off-screen surface.** In Mesa 25, a second EGL pbuffer in the same context silently loses all drawing: menus and dialogs are invisible. Give every Android window its own framebuffer object.
- **T15 Attach before measuring.** A window must be attached before its first measure, or pagers stay empty. `mDrawingTime` has to advance, or fades never become visible.
- **T16 Blurred text.** The app must draw at the screen's real density in real pixels (125 % is 200 dpi). A picture drawn at 100 % and enlarged by the desktop is soft.
- **T17 The frame clock.** `debug.choreographer.vsync=false` selects Android's built-in timer, which works without a display service. When M2.6 connects the desktop's frame events, that timer must no longer run beside them. The render thread has a clock of its own and aborts without SurfaceFlinger's; `HardwareRenderer.nSetIsolatedProcess(true)` gives it a timer, which does not work as it is (T93). With `debug.choreographer.vsync=true` the main thread's frames are `FrameClock`'s (M2.6).
- **T18 `Surface` objects keep reference counts and fields at fixed places.** In the pinned version, `Surface.isValid()` reads a field at offset 0xd0 of the native object. A home-made native window must leave that area alone. Check the
  offset again with every new Android version.
- **T19 Inner surfaces.** Since Android 17 a buffer queue's name tells what it is: real windows start with `VRI[`, everything else belongs to a view inside a window (video, maps, games).
- **T20 Redirecting native functions.** Some exported functions are only 8 bytes apart. A 12-byte jump overwrites the neighbour and crashes much later, somewhere else. Use a **5-byte** relative jump to a small
  table placed within 2 GB.
- **T21 Reading slow memory.** Reading a picture straight from graphics memory takes about 250 ms. Never read back on the processor. If you must, let the chip copy it first.
- **T22 Warm-ups and hints.** Turn off what looks for phone hardware: `debug.hwui.use_hint_manager=false`, `ro.hwui.use_vulkan=false`, and make `HardwareRenderer.preInitBufferAllocator` do nothing.
- **T23 The glibc side.** It needs `glibc.pthread.rseq=0`, because the kernel allows one such registration per thread and Bionic has it. Start it with all signals blocked. Every C library keeps its own thread data: never call a glibc function
  on an Android thread without the bridge, nor the other way round. `errno` does not cross.
- **T76 GTK's buffer callback from Python** (`Gdk.DmabufTextureBuilder.build(callback, data)`). The data is a bare pointer, not a Python object: with `None` or `0` GTK refuses to build and only logs it. Pass `1`, and keep what you need in the callback itself.
  Set the layout with `set_modifier()`: as a property, PyGObject calls most values out of range. Python's `socket.recv_fds` ignores its flags, so make the socket itself non-blocking.
- **T77 A picture under a title bar is blurred at 125 and 150 %.** GTK places widgets on its own units: a bar of 47 ends at 58.75 pixels. `Gtk.Picture` then mixes neighbouring pixels. Move the picture to the next whole pixel (upwards; downwards the bar covers half a row),
  and give the app that size.
- **T78 A new window's scale and size are wrong at first.** At 125 % GTK says 2.0 until the desktop has answered, and the desktop may move and resize the window after that. Follow the changes; make no buffers from the first answer.
- **T79 Without a chip, only BGRA is cheap.** GTK's Cairo renderer takes `B8G8R8A8_PREMULTIPLIED` as it is (29 % of a core at 1080p60); Android's own RGBA costs 192 %, and even `B8G8R8X8` 215 %. For graphics buffers it needs 263 % and still loses pictures: use plain memory there.
- **T80 Shared memory can be shortened by the app**, and the helper that maps it then dies of `SIGBUS`. Take only a memfd with `F_SEAL_SHRINK`, and check its size against rows times stride.
- **T81 A preloaded `sigaction` is not the last word.** ART's `libsigchain` offers one of its own and installs its handlers with the next one after itself, which is Bionic's: a preloaded library comes before it and is passed over. The bridge therefore redirects
  Bionic's own function. Whoever wraps handlers must give the real one back to those who ask: apps keep the old handler and call it, and would otherwise go round in a circle.
- **T82 `ld.so` counts on zeros behind its own data.** Its first `malloc` takes the rest of its last page and does not clear it, because the kernel has. A loader of one's own that clears only what the program header names works with most builds of glibc,
- **T83 Nothing answered is an answer too.** `hasNavigationBar` left at false means "this device has a menu key", and Android then leaves the three dots out of every action bar; `getPreferredOptionsPanelGravity` left at 0 puts a menu in the middle of the screen. Neither prints anything. When something is missing from an app's screen, look at `KD_CALLS=1` first.
- **T84 Focus has no caller here.** On a phone the input system tells a window that it has the focus. Without it no field shows a cursor and no menu closes by a tap beside it. `ViewRootImpl.windowFocusChanged` is what that call ends in; tell the one that loses it first.
- **T85 A reader's queue drops pictures.** `AImageReader` makes its queue "controlled by the app", and such a queue replaces a picture that was not fetched yet: of 1,000 fast ones 377 were gone. With any dequeue timeout set on the producer (`NATIVE_WINDOW_SET_DEQUEUE_TIMEOUT`), the drawing side waits instead.
- **T86 A window has two sizes.** After a resize `NATIVE_WINDOW_DEFAULT_WIDTH` still says the old one until the next buffer is taken; `NATIVE_WINDOW_WIDTH` says what an app set itself. Compare both with what they were when the last buffer came.
- **T87 The mapper's version decides who works out a buffer's rows.** As `GRALLOC_4` or later, libui asks for "plane layouts" in a coded form at every lock. As `GRALLOC_3` the answer to the lock says bytes per row itself.
- **T88 The room for a shadow.** A dialog or menu draws into a layer larger than its window. Only `ViewRootImpl.mWindowAttributes.surfaceInsets` says by how much; the attributes the app gave, which `WindowManagerGlobal` keeps, say 0, and the picture is then 40 pixels off.
- **T89 Android refuses a library it could write to.** `System.load` throws `Attempt to load writable file`. Under `kd run` ours are mounted read-only; a test that builds them itself takes the right to write away.
- **T90 An app that shows something in motion is never idle.** An idle handler on the main thread never ran while an endless progress ring was drawn on the processor. Whoever waits for rest needs an end to the waiting.
- **T91 Closing an `AImageReader` can wait for ever.** `AImageReader_delete` holds the reader's lock while it waits for the thread that calls the listener. If that thread is just asking for the next image, or giving one back, it waits for the same lock. An app that changed screens while a picture was on its way froze. Say "closing" under a lock of our own first, and call nothing of the reader's after that (`kd_window_close`).
- **T92 PyGObject gives the `event` signal's event as `None`.** `Gtk.EventControllerLegacy` hands over a `Gdk.Event`, which arrives as `None`: ask `controller.get_current_event()`.
- **T93 HWUI's own timer spins for ever.** `DummyVsyncSource` passes the largest number as each frame's deadline. The frame is then put decades ahead, the sleep until it overflows to nothing, and the render thread takes a whole core from the first animation on, which also never runs. `runtime/native/frames.c` replaces its two functions; they are not exported, so `tools/symbols.py` reads their places from the library's `.gnu_debugdata` at each build.
- **T94 A window is "GTK Application" at the desktop** unless `GdkWayland` is loaded in Python (without it the surface has no `set_application_id`) and the call comes after the first layout: earlier there is nothing at the desktop to name, and it is silently lost.
- **T95 Whatever brings a frame must be an asynchronous message.** A view root that wants a frame puts a barrier in the main thread's queue that holds every ordinary message until the frame is there. A frame delivered by an ordinary message therefore never comes, and nothing says so. `Handler.createAsync`.
- **T96 A dequeued buffer needs a reference.** The queue frees its buffers on a resize, also the one being drawn into; cancelling it then crashes the render thread inside `hook_cancelBuffer`, and the crash dump hangs, so the app only seems to have stopped. `egl_driver.c` takes a reference while it holds one.
- **T97 A window needs room for three pictures on the receiving side**: the one the desktop shows, the newest (not yet sent), and the next. With two, the drawing thread waits for a buffer, the main thread waits for it, and the only one who could send or release anything is the main thread. Seen as `dequeueBuffer failed, error = -110`.
- **T98 A hidden window stops the whole app.** The desktop paints nothing for it, the view root keeps waiting for that frame and, by its barrier (T95), so does every ordinary message: `postDelayed` stands still. After half a second without a frame `Presenter` sets the view roots' display state to off, which Android's `performDraw` honours, and `FrameClock` gives slow frames from a timer until the desktop paints again.
- **T99 Waiting for room in the queue holds up the main thread.** Whoever draws into a `SurfaceView` holds the lock of its Java `Surface` until the picture is handed over. The main thread asks for the same lock when it moves the surface, and it is the main thread that sends pictures. So the drawing side waits for one frame at most (`keep_pace`), and only longer while the window is hidden.
- **T100 GTK keeps a texture after it left the screen.** Its renderer has up to four frames, and clears one only when it draws into it again. A buffer that waits for GTK to let go may never come back, and the app stands still. The helper counts a buffer as read two ticks of the frame clock after the frame that no longer had it.
- **T101 A `SurfaceView` of a new size waits for a transaction for ever.** It calls `syncNextTransaction` and blocks its drawing thread until the next picture's transaction arrives. We have none to collect, so it gets an empty one at once.
- **T102 Android checks who closes a file.** GraphicBufferMapper's `lock` takes its fence as a `unique_fd`, which marks the number as its own (fdsan). A stand-in must take the mark off before it closes or passes on the file, or the app is ended.
- **T103 An `EGLImage` must keep its buffer.** `EGL_ANDROID_image_native_buffer` says so, and Android relies on it: `TextureView` recognises buffers by their address. Without the reference a new buffer comes to lie where an old one was, and the old picture returns again and again, after some of the changes of size. `eglCreateImage` takes a reference and `eglDestroyImage` gives it back.
  by luck, and stops with Ubuntu 24.04's (`l->l_prev == NULL` in `dl-load.c`).

## Permissions and safety

- **T24 User number 0 may do everything.** Android skips permission checks for 0. An app in a container sees itself as 0, and gets every permission silently. It must be 10100, for Java and native code.
- **T25 Permission requests need an answer to `getPermissionRequestState`.** Without it an app goes straight to the camera and never asks.
- **T26 Taking a permission back.** The app may still hold an open camera. Android ends the app; so do we, from the desktop side.
- **T27 One screen means no question.** Some desktops' screen pickers answer "yes" without a window when there is only one screen, because they trust the asking program to have asked. Always ask first, by the app's name.
- **T28 Read-only is not reported.** The general file chooser portal does not tell programs outside a sandbox that the person ticked "read-only". Test whether the file can be written.
- **T29 Saving where one may not.** The person can choose a folder that is not writable. Ask again with the reason; never fail silently. Open the chooser in Documents or the last folder, never at `/`.
- **T30 The desktop's own name for the app.** The portal knows a program outside a sandbox only if it registers itself first (`org.freedesktop.host.portal.Registry`, xdg-desktop-portal 1.19 or later), on a bus connection of its own per app.
  Without it, one yes or no counts for all apps.

- **T121 A descriptor opened for reading is not one that only reads.** Whoever holds it can open `/proc/self/fd/N` again for writing, or `fchmod` it,
  wherever the file is theirs, from inside a box too. Both are refused only for a file opened on a read-only mount (`door/readonly.py`).

- **T122 The GTK file window closed by its title bar or the desktop answers 2,** "other", not 1, "cancelled", like a window that could not be shown. Both must keep the next window from coming by itself.

## Media

- **T31 Effects.** VLC gives up its whole sound output if the `DynamicsProcessing` effect is refused. Accept effects and remember their settings even when they do nothing yet.
- **T32 ExoPlayer and Media3** need a session number from `IMediaMetricsManager` and information about `PendingIntent`s, or they stop.
- **T33 Sound focus.** `requestAudioFocus` must answer 1 (granted), and the greatest volume must not be 0. Players wait silently otherwise.
- **T34 PipeWire needs its converter.** A video stream needs the `spa/videoconvert` library in the box, or connecting fails with "no format".
- **T35 VLC's first start** builds a font cache for several seconds and does nothing meanwhile. That is not a hang.
- **T36 First key picture.** Selecting the sound track must not make the reader skip the video's first key picture.
- **T37 Screen sharing** needs `getForegroundServiceType` answered: -1 means "as in the manifest". Otherwise the app stops with "Initial foreground service type was not confirmed".
- **T38 The share ends elsewhere.** The desktop or the person can end it. Watch the PipeWire registry for the node going away, and tell the app each time.

## Testing

- **T39 A test person is faster than an animation.** Wait until the window has stopped changing before pressing. Most "faults" of the last proof round were presses that came too early or a little too low.
- **T40 Docker makes a folder** where a file to be mounted does not exist. If a build failed, the next run finds an empty folder with the file's name. Check it is empty and remove it with `rmdir`.
- **T41 An empty setting is still set.** `SOFT=` counted as "on". Compare with a value.
- **T42 The community image is a TV edition.** Its default theme lays bars over the content. Google's build (D1) is a phone edition. Test screens bring their own theme all the same.
- **T43 Memory of one app alone looks high.** Shared parts count fully for one app. Compare *own* memory, and six apps together.
- **T48 `docker` may be Podman.** Where the `docker` command talks to Podman's socket, it still refuses `--userns=keep-id`
  (`invalid USER mode`). `tools/kd` chooses by the command it runs, not by what is behind it: `--user 0:0` for `docker`, which without root is the person outside.
- **T49 `platform` is also a module of Python's.** Our folder `platform/` must never get an `__init__.py`, or it hides Python's own
  and odd things fail. Tests load its files by path.
- **T50 `debugfs` always reports success.** `rdump` ends with 0 even when the image cannot be opened. Read its error output: without
  root, only the lines about changing ownership are harmless.
- **T51 Some of Android's files are links that lead nowhere outside the box.** For one,
  `cache/android/apex/com.android.runtime/lib64/ld-android.so` points to `/system/lib64/`. Outside the box take the file from
  `cache/android/system/`, or the build fails with `ld-android.so ... not found` and `undefined reference to __loader_shared_globals`.
- **T52 A headless compositor has no pointer.** `swaymsg seat - cursor press` answers `success` and nothing is pressed. A test needs
  a virtual pointer of its own (`tests/desk/pointer.py`), made before the program starts.
- **T53 A keyboard that arrives with the first key loses it.** Each `wtype` brings a keyboard and takes it away again: `Hello` came
  out as `ello`. Keep one idle keyboard on the desktop.
- **T54 GTK 4 takes its settings from the portal.** A `settings.ini` is ignored where a portal runs, so the text cursor kept fading
  and a still picture took seconds. Set them in GSettings (`GSETTINGS_BACKEND=keyfile`).
- **T58 Huge pages move the memory figures.** With `transparent_hugepage` set to `always`, the idle runtime's own memory was 16.3 MB plus what the kernel had in huge pages at that moment, up to 29.5 MB, from the same files. With them
  off for the process (`prctl(PR_SET_THP_DISABLE)`, kept across `exec`) ten starts of ten read 16.3 to 16.6 MB. So `libkd_memory.so` switches them off. It is loaded after the first few pages are
  taken, and 2 MB more are often left (18.3); whoever starts the box could do it before `exec` (M3.2). Say with every figure which it was.
- **T55 Ending a program does not end what it started.** What sway runs with `exec` is in a session of its own, and lives or lies
  dead after sway is gone. Find processes by a mark in their environment, and count *all* of `/proc` when checking for leftovers.
- **T60 D8 drops every `assert`.** A test dexed without `--force-enable-assertions` passes whatever it finds. Our runner refuses to start then.
- **T104 A portal service without a desktop's part offers next to nothing.** `xdg-desktop-portal` alone answers on the bus and has no `Settings`, `FileChooser` or `ScreenCast` interface. So an error for one interface does not mean there is no service.
- **T105 `docker` in front of Podman takes no seccomp file** (`--security-opt seccomp=FILE` sends the text where a path is wanted). A test that needs calls refused sets its own filter (`tests/distros/doctor_check.py`).
- **T106 The box's first process is `bwrap`, and the app reads it.** `/proc/1/environ` and `/proc/1/cmdline` hold what bubblewrap was started with, whatever `--clearenv` says. Give it an empty environment, and its words through `--args`.
- **T107 `RLIMIT_DATA` is no wall.** Memory laid over a reserved place (`mmap` with `MAP_FIXED`) is not counted, and Android's allocator does just that. Only a control group limits memory.
- **T108 `strace` holds bubblewrap's pipes open too**, so whoever waits for the end of `--info-fd` waits for ever. Read until the message is complete.
- **T109 Android's package parsers ask services even to look at a file.** `ParseTypeImpl.forDefaultParsing` calls the service manager and ends in `ParcelFormatException: Not enough data` where no stand-in services are in place. `AppStart.prepare` first.
- **T110 A file the box wrote may be anything.** A link, a pipe, a device name: take only regular files of expected names, open with `O_NOFOLLOW | O_NONBLOCK`, and remove a folder a box wrote with `library.erase`, which gives itself the rights the box took away.

- **T116 `LocalSocket.writeInt` sends the files four times.** It writes four single bytes, and each write carries what was set to be sent: write the number in one piece. A `LocalSocket` made of a descriptor does not close it, and a `ParcelFileDescriptor` that nothing points to any more does.
- **T117 A parcel reads an object as noughts.** `readInt` on a binder or file in a parcel gives 0 and an error line; ask `readStrongBinder` and `readFileDescriptor` there.
- **T118 Android renames its processes:** the command line of an app's process is its package, not `app_process64 ... org.kitedroid.Main`. Tests find it by its parent, `bwrap`.
- **T119 The web view calls home by itself.** Forms in a page are described to `content-autofill.googleapis.com`, whatever the autofill manager says. It also needs `FLAG_INSTALLED` on its package and a list in `DisplayInfo.frameRateVelocityMapping`, and it always wants its drawing process (`isMultiProcessEnabled` is `true`).

- **T123 The GTK file window under `wtype`:** Return in its name field and `-M shift` or `ctrl` do nothing. Press its buttons, and draw a band with the pointer to choose several. Its question whether to replace a file may need a second press of Save, and the screen does not rest while it is up.
- **T124 Nothing may wait on the link's reader thread.** A `CompletableFuture` of `Link` completes there, and a further request from its callback waits for an answer that only that thread can read. Post to the main thread first (`files/Door.ask`).
- **T125 An app is made anew right after its start,** as the desktop's window size comes: its log has `stopped` and a second `onCreate` before anyone did anything. A test looks at what came after its own press.
- **T126 Apps look for a documents provider by its intent filter.** `DocumentsContract.isDocumentUri` (and so `DocumentFile`) asks `queryIntentContentProviders`, and `DocumentFile.canWrite` asks `checkCallingOrSelfUriPermission`: both must know of `org.kitedroid.files`.

- **T127 Refusing `ACCESS_MEDIA_LOCATION` beside the media permissions makes an app ask without end.** Fossify Gallery, given pictures and videos and refused this one, asked again as soon as it was answered. It is held with Pictures or Movies.
- **T128 Apps name many columns of MediaStore and Downloads.** One column the table has not, and the whole question fails (Fossify Music: `disc_number`; `DownloadManager`: its own names such as `local_filename` and `deleted`).
- **T129 An app looks for its own services before it has any use for them.** Fossify Music stopped in `onCreate` because `queryIntentServices` found nothing.
- **T130 A file in a folder that is shown for reading is there by its path before it can be written by it.** The app's own new picture lies in the person's read-only `Pictures`: the app's own files are opened through the desktop's side.

## Changes within Android 17

Found when the proof was moved from the community build (first Android 17) to Google's build of December (API 37.2). The changes that made it run are in `proof/google-build.patch`.

- **T44 Adding a window answers with one object.** `IWindowSession.addToDisplayAsUser` returns an `AddWindowResult`. The input channel goes in there; an empty `InputChannel` can no longer be made. "Visible" and "touch" are now the fields `appVisible` and `inTouchMode`, and `returnCode` is 0. Without `appVisible` the app runs without any error and never draws a picture.
- **T45 New native calls get our made-up handles.** `HardwareRenderer`'s `setCornerRadiiCallback` uses the picture queue, which is only a number of ours: a crash. Go through *all* native methods of a class we stand in for, and stop with a message at one we do not know.
- **T46 Never use fixed distances inside a library.** The proof's `hurry()` looked for a table at a measured distance and crashed on the next build. Use names of functions, or check first what is there.
- **T47 Ask Android why it does not draw.** `ViewRootImpl` keeps the reason in `mLastPerformTraversalsSkipDrawReason` and `mLastPerformDrawSkippedReason`.
- **T111 GTK takes a low descriptor at import.** Its connection to the desktop is made when `Gtk` is imported, and may get number 3: put a socket there (systemd's way) before that, or the window system's link is overwritten.
- **T112 The tests' reader of text finds nothing in bars across the screen.** A column of full-width buttons reads as nothing, or in part, light or dark. Make a test app's buttons as wide as their words.
- **T113 A program started from within a box's user space has lost the rights there.** Entering the space gives all of them, `exec` takes them away, as the number inside is not 0: nftables' `nft` then says "Operation not permitted". Use the library (`libnftables`) in the process that entered.
- **T114 What is sent to many comes back.** An app's UDP to `224.0.0.x`, sent on by `pasta`, reaches the computer's own listeners (mDNS among them). Closing the computer's addresses is not enough.
- **T115 `pasta` needs `/dev/net/tun`** and, as user 0 in our containers, `--runas 0:0`. Its `--help` ends in the middle in Debian 13's build: read the manual.
- **T120 `dex2oat` in a box without systemd spins for ever:** it reserves more than the 2 GiB that `RLIMIT_DATA` allows there, and asks again and again, at full processor load and with no word. The preparing box has 6 GiB (`setup.LIMITS`).
- **T131 A desktop entry's `MimeType` offers nothing until the list beside it is written anew.** GIO finds programs by type in `mimeinfo.cache`: `desktop_entry.Menu` runs `update-desktop-database` where there is one.
- **T132 Markor opens no file before it has the storage permission**, not even one handed to it by a `content:` address: it shows "Storage permission required". `kite-droid settings documents on` gives it.
- **T133 `IntentFilter` keeps `image/*` as `image`.** `Inspect` writes the `/*` back.
- **T134 A drag's shadow is drawn into a surface made from a `SurfaceControl`**, which libgui follows into an object that is not there: the app dies at the long press. `layers.c` gives `Surface.copyFrom(control)` one surface that leads nowhere.
- **T135 The Android we run differs from the `android.jar` we compile against:** `DragEvent.obtain` takes two numbers more, `IWindowSession.performDrag` one. Both the jar (`test_api`) and the image (`ApiCheck`) check `Hidden` members, so use only what both have.
- **T136 A program takes the clipboard only just after a click of its own** on the hidden desktop: one that sets it when its window gets the keyboard is ignored without a word (`tests/desk/clip_program.py`).
- **T137 A window without focus is drawn so faint** (GTK's backdrop) that the desk tests cannot read its buttons: focus it first. The screen is also only as tall as `Desk(size=...)` says.
- **T138 A screen reader's name can be checked only with `GTK_A11Y=test`**: without it `test_accessible_has_property` says no to everything.
- **T139 A made-up app (`daemon --app`) counts as asking for everything**, so a real app in such a test now gets the question for whatever it requests: Fossify Music asks to send notifications, and the window keeps the test's screen from resting. Put the answer into its `settings.json` beforehand.
- **T140 `shouldShowRequestPermissionRationale` takes `(String, String, int, int)`** in `IPermissionManager`, not a device's name as other calls do: a handler with another signature stops every app at its start, and `kd test` only says "it could not be checked: IllegalStateException".
- **T141 sway 1.10 never says that a window cannot be seen** (no `suspended`). The desk tests say it in the desktop's place (`tests/desk/test_life.py`).
- **T142 A GTK window shown again after `set_visible(False)` is a new window to the desktop** and has the program's name: its `app_id` is set again at each `map`.
- **T143 A frozen process reads nothing.** Whatever the helper sends it waits in the socket, and a full socket closes the link: `Installed.push` holds back or wakes.
- **T144 A player fails on no name.** `IMediaMetricsManager.getPlaybackSessionId` unanswered is null, and ExoPlayer's thread ends on it (`MediaMetricsHandler`).
- **T145 An app's own security provider makes keys that no parcel reads back.** Signing keys in a `PackageInfo` are written with the app's classes (AntennaPod's Conscrypt) and read with the system's: the app ends. The web view's record carries none.
- **T146 A web view reads the first entry of `getProcessMemoryInfo`** once its window has gone, and an empty answer ends the app.
- **T147 A finished receiver is named by the app's thread** (since Android 14), registered ones too: an ordered broadcast that waits for the receiver's own binder waits for ever.
- **T148 A screen stack restored without a window has tasks and no live activity.** "Nothing alive, and screens were made
  before" then reads as "the last screen closed", which forgets the saved state: ask whether there are tasks.
- **T149 Every method of a stand-in service that is not private is taken for one of Android's interface.** One more, such as
  an accessor or a `join`, stops every app at its start (`no method of that name`). Put our own work in a second class.
- **T150 javac cannot read some annotations in Android's classes** (`Icon`'s `RequiresPermission`), and `-Werror` makes
  that an error. Our runtime reaches such a class through `Hidden`; test apps are compiled with `-classfile` off.
- **T151 `MediaSession.setQueue` writes into a binder the session service hands out** (`getBinderForSetQueue`); answered with
  nothing, the app ends on a null. One that takes every transaction is enough.
- **T152 Some empty answers are lies or waits.** `canAuthenticate` unanswered is 0, which is "ready"; a biometric prompt and `Geocoder.getFromLocation` then wait for ever; `LocationManager` throws nothing and calls nothing.
- **T153 A stand-in for a service says that the hardware is there.** `BluetoothAdapter` is made wherever `bluetooth_manager` has a binder. Without Bluetooth the name must have none (`Registry.ABSENT`).
- **T154 Tests inside Android must call `ActivityThread.initializeMainlineModules()`**, as an app's process does: without it the Bluetooth, telephony and NFC classes find no service manager and answer differently from in an app.
- **T155 javac wants `androidx.annotation.RequiresApi`** to read Android's Wi-Fi classes under `-Werror`; it is a stub of ours (`runtime/stubs`).
- **T156 Android asks whether a pending intent is aimed at a package** before it takes one for location or USB (`isIntentSenderTargetedToPackage`). Unanswered, that is "no", and the call throws.
- **T157 Killing bubblewrap does not end a box that is still being made.** Its inner process takes up `--die-with-parent` only just before the app runs. Until then it goes on alone, and an opened gate lets the app run without limits. End the process group, before the gate opens (`box._kill_group`).
- **T170 A periodic job whose flex is its whole period** (Android's default) is due again the moment it ends unless the
  period has an end of its own that moves on (`Job.ends`). On a shown app, which nothing else spaces, that is a loop.
- **T171 An app sets alarms and jobs before the desktop's side has answered** (WorkManager from a content provider, before
  `Application.onCreate`): what is sent then must wait for the welcome (`Schedules.send`).
- **T172 GLib's timeouts stand still while the computer sleeps**, and know nothing of a clock that is set: alarms need
  `timerfd` on `CLOCK_BOOTTIME` and one with `TFD_TIMER_CANCEL_ON_SET` (`timers.py`).
- **T180 Google's SDK system image is a disk, not a file system:** a partition table, in it Android's `super` with `system`, `system_ext`, `product` and `vendor` (ext4). `system/system_ext` there is a link to a
  partition of its own. `platform/unpack.py` does not read this layout (D1).
- **T181 Android's `NOTICE.xml.gz` is not well-formed XML** (bytes an XML parser refuses): read it with patterns.
- **T182 In a git worktree `.git` is a file that names the main folder,** which the home-path rule refused: `tools/lint.py` leaves it out.
- **T190 A PipeWire connection cannot be made safe by permissions.** With reading on a speaker's node, which playing needs, an app
  records its monitor, also when the monitor's ports are hidden; the core object names the user; and the client can raise its own
  rights. Never hand one to an app: play, record and film on the desktop's side and share memory ([sound.md](sound.md)).
- **T191 `listAudioPorts` must give a generation that is not 0.** Android takes 0 for "never asked" and asks again at once, for
  ever: one thread of every app with a web page then used a whole processor. An answer of "nothing" from a replaced native method is
  not always harmless.
- **T192 A replaced native method can be put back, or never replaced, without a word.** A class whose static part loads a
  library of its own (`SoundPool`, `AudioEffect`) registers Android's methods over ours when first used: initialise it
  before `Replace.install`. And one type of ours that differs from Android's (`Object` for `Parcel`) leaves that method
  Android's; `tools/native_calls.py` prints every method it answers in another shape than the jar's.
- **T193 Vorbis starts from three headers** in one layout (2, two lengths, the three). Android's extractor and apps give
  two, without the comments: an empty comment header stands in.
- **T194 A `MediaCodec` callback gets the buffer's `BufferInfo`**, and a change of format as a callback of its own. A
  format passed in the info's place ends the app (`ClassCastException`), and so does an error that is not a
  `CodecException`.
- **T195 An app may give `AudioTrack.write` more than fits.** Without waiting it expects a smaller number back, not an exception.
  And no lock may be held while a write waits: VLC asks for the position from another thread.
- **T196 A codec is fed on one thread and fetched from on another.** What looks at a free slot, lets the lock go and then fills
  the slot needs a lock for the whole way, or two pictures land in one slot: VLC then showed 2.0, 2.7, 3.5, 2.8 s in turn.
- **T197 One refused `RegisterNatives` writes the whole class into the log**, 300 lines and more: eleven wrong types of ours made
  3,900 lines at each app's start. Write the image's own types (`AudioAttributes`, not `Object`).
- **T200 A `pw_stream` must be destroyed on the loop's own thread.** From another thread, also with the loop locked, a picture that waits there is
  delivered to what is gone, and the helper ends. Send it there with `bridge/errands.h`, not with `pw_loop_invoke` (T247).
- **T201 FFmpeg's `av_frame_ref` copies a frame that has no `buf[0]`.** For a surface of our own on the chip that fails with a bare "Invalid argument".
  Give an encoder surfaces from its own pool (`av_hwframe_get_buffer` with the encoder's `hw_frames_ctx`).
- **T202 Each `CameraMetadata` asks the phone's camera service for the maker's settings** and logs two errors when there is none: twice for each
  picture. `Replace.cameraService` takes the question away.
- **T203 Intel's driver hands out a JPEG's surface wrongly.** In three planes the two of colour are swapped, as NV12 it is nonsense, and both are called a
  success. Let the chip's copier make an ordinary NV12 surface of it first (`read_back` in `bridge/media/camera.c`).
- **T204 `CaptureResultExtras`' constructor leaves `multiResConcurrentReadersStartInfo` null**, and `CameraDeviceImpl` counts its entries.
- **T205 Camera apps crash without `CamcorderProfile`'s native methods**, also those that only take photos. An empty list is taken well.
- **T206 A native method of another shape in the image than in the jar is called with the wrong arguments** (T73): `Camera.setHasPreviewCallback` has three
  booleans in the image and two in the jar. `tools/native_calls.py` takes our class's shape where the name is the same: write the image's.
- **T207 Vorbis codec data is two headers to Android and three to us.** An app gives csd-0 (identification) and csd-1 (setup); our extractor adds a
  comment header in the middle. Lace the first and the last, the middle one empty; FFmpeg otherwise says "Third header is not the setup header".
- **T208 `pw-cat --playback --target=<a source>` plays to the speaker instead.** To speak into a made-up microphone start it with `--target=0` and link its
  ports into the node's `input_` ports with `pw-link` (`tests/desk/test_sound_door.py`).
- **T210 The files under `apex/` come out of the packages in `system/apex`,** which Android never opens at run time and `files.toml` does not list: whoever unpacks on a user's computer (M9.2) needs them once. The virtual machine module cannot be left out whole: its jar is on the boot class path.
- **T211 A library loaded by name shows in no `DT_NEEDED`** (NDK ones in `public.libraries.txt`, the framework's `*_jni.so`), and a missing font or language shows only as wrong text: `tools/files_used.py` has a rule for each.
- **T212 `debugfs rdump` writes outside its target** when a folder in the image holds an entry named like `../x`. Images are only ever unpacked inside bubblewrap, and the tree is checked afterwards (`images.py`).
- **T213 A module's `etc` is not only configuration:** without `com.android.virt/etc`'s flag files every package check ends in `ExceptionInInitializerError`, although nothing starts a virtual machine. Leave files out by name, and run an install after.
- **T214 The unpacked tree holds absolute links** (`/system/...`), which point at the desktop's own folders outside the box: never follow a link when walking it (`library.sync_tree`). Android's folders also carry modes for its own users (0750, 0751); they are set to 0755.
- **T215 A share's virtual display asks `getDisplayInfo` for its own number.** `createVirtualDisplay` answering a number that the display service then does not know gives the app a `null` display. And `new MediaProjection` calls `IMediaProjection.start` at once: refuse there what is to fail in `getMediaProjection`.
- **T220 `Binder.getCallingUid()` ends the process inside a call over RPC binder** (`LOG_ALWAYS_FATAL` in `IPCThreadState`): that way knows no caller. `ContentProvider` asks on every call.
- **T221 RPC binder wants a parcel made for its object** (`Parcel.obtain(binder)`): a plain one is refused, and one sent twice ends the process. The kernel's way takes both.
- **T222 A library loaded with `System.load` cannot link to `libandroid_runtime.so`** (the app's linker namespace does not show `libicu.so`): preload it.
- **T223 Bionic ends the process when a descriptor changes hands without saying so:** before handing a plain one to a C++ `unique_fd`, give it the owner's tag with `android_fdsan_exchange_owner_tag`.
- **T224 Objects of another process are let go only when the garbage collector runs:** 10,000 handed over are 10,000 held. A limit of 4,096 handles broke an honest app; Android itself warns at 5,000.
- **T225 The reply to handle 0 in our binder stand-in is a constant:** freeing it, as every other reply, ends the process.
- **T230 The runtime drops a translator without a word** in a program that Android's launcher did not start: `-XX:NativeBridge=` loads it, and the start unloads it again. `-Xforce-nb-testing` keeps it. What shows is only `is for EM_AARCH64 (183)` when the app loads its library.
- **T231 The runtime tells the translator its own processor,** `x86_64`, when no launcher named the app's; Teto refuses that, so ours takes the kind it was built for (`platform/translator/changes.toml`).
- **T232 `LD_PRELOAD` reaches the ARM64 linker too,** which cannot load our x86-64 libraries: the translator takes it and `LD_LIBRARY_PATH` out of the environment before its ARM64 side starts.

## Packages

- **T240 `tools/licences.py` decides what a package holds:** a folder that it does not name is left out without a word, and the package then fails at its first import. `tests/unit/test_package.py` fails for any file under `host/` or `platform/` that it does not name.
- **T241 The box's options reach bubblewrap through `--args`**, a descriptor, not the command line: a stand-in that changes them has to rewrite that descriptor (`tests/package/test_install.py`).
- **T242 `makepkg` writes the folder it builds in into the package** (`.BUILDINFO`): build in the same folder every time, or the same sources give other bytes.
- **T243 Files on their way through Unix sockets are counted for the person, over all programs and containers.** Above a sender's own limit on open files `sendmsg` says "Too many references: cannot splice". A test that fills sockets in a container with `--userns=keep-id` takes the desktop down: run such a one with `--user 1234` and without keep-id.
- **T244 Ubuntu 24.04's `pasta` has no `--map-host-loopback` and no `--map-guest-addr`**, and refuses to start with them. There `--no-map-gw` closes the first way alone, and the second came with its option. Ask with `network.closed_ways`, which refuses a version that closes nothing.
- **T245 GTK 4.14, which `doctor` promises, has no `black-background` on `GtkGraphicsOffload`** (4.16). Nothing else in `host/` is newer; what is can be seen from the `version` marks in GTK's `.gir` files.
- **T246 Fedora's GTK names for Python need `cairo-1.0.typelib`, and no package asks for it there:** it is in `gobject-introspection`. On Debian and Ubuntu (`gir1.2-freedesktop`) and Arch (`gobject-introspection-runtime`) it comes with what we require.
- **T247 PipeWire runs what waits in `pw_loop_invoke` in the middle of its own work:** taking a message apart it invokes itself (`pw_impl_node_remove_target`), and that empties the whole queue.
  A stream or connection that is destroyed there is then used and freed a second time. Use an event of your own (`bridge/errands.h`).
