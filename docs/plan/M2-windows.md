# M2: Windows

Real apps in real windows, drawn by the graphics chip, with mouse, touch and keyboard.

## M2.1 Experiment: a graphics buffer in a GTK 4 window
Status: done
Needs: M0.6
Model: Opus
Proof: -

**Goal** Know, before building on it, whether GTK 4 from Python can show another process's graphics buffers at 60 pictures a second, and at what cost.

**Read** DECISIONS D4, D5; GTK's documentation of `Gdk.DmabufTextureBuilder` and `Gtk.GraphicsOffload` (GTK 4.14 or later)

**Files** `experiments/dmabuf/` (thrown away afterwards), a result section in `docs/HANDOFF.md`, D4 updated

**Do**
1. A small C program makes three buffers with GBM on the render node, draws a moving pattern with EGL, and sends them over a unix socket.
2. A Python GTK 4 program shows them, and sends each back when GTK lets go of it (the texture's destroy callback).
3. Measure at 1080p60: processor time of both, lost pictures, memory. On Wayland (sway), on X11 (Xwayland or Xvfb with a chip), and with the software renderer.
4. Try 125 % and 150 % scaling: is a buffer of real pixels shown pixel for pixel? Compare a picture of the screen with the buffer, row by row.
5. If Python cannot build the texture or never gets the callback: try the same with a tiny C helper library loaded by Python, then with a window program in C. Report all three.

**Watch out** Without a fence the desktop may read a picture that is still being drawn. Intel and AMD wait by themselves (implicit sync); check for tearing in the pattern anyway.

**Done when** D4 is marked "Decided" with numbers, or replaced; the way back for computers without shared buffers (plain memory) has a measured cost too.

## M2.2 The bridge between two C libraries
Status: done
Needs: M1.3
Model: Opus
Proof: gl_bridge.h, gl_host.c

**Goal** Code compiled for the desktop's glibc runs inside Android's process, called from any Android thread, with the desktop's own libraries.

**Read** T23; DESIGN.md "Graphics"; how the kernel starts a program (`auxv`, initial stack)

**Files** `runtime/native/bridge.c`, `bridge.h`, `bridge_call.S`, `bridge/host.c`, `host/kitedroid/hostlibs.py`, `tests/runtime/native/bridge_test.c`, `docs/bridge.md`

**Do**
1. `docs/bridge.md` first: the start, the partner threads, one call step by step, the state each thread holds, what may not happen (signals, `fork`, thread end).
2. Port with names, and with the assembly in its own file. Save and restore everything the calling convention says, including the floating point control word.
3. Partner threads come from a pool and go back when the Android thread ends, after `eglReleaseThread`.
4. `hostlibs.py` finds the desktop's `libEGL`, `libGLESv2`, `libgbm`, driver files, `libva`, `libpipewire` and everything they need, by reading the ELF files (`DT_NEEDED`, run path) and the linker's cache, on any distribution's folder layout. It returns a list of files to show in the box under `/host`. It does not run `ldd` on anything.
5. The bridge starts when an app first draws or plays, never at process start (M8.3 depends on it).
6. Check for FSGSBASE (`AT_HWCAP2` bit 1) and give a clear message without it.

**Watch out** A signal that arrives during a call runs Android's handler with glibc's thread register. ART uses signals to find null pointers and to stop threads: block them for the length of the call or restore the register at the start of the handler. **The proof did not handle this.** Find out how often it matters, and test it with a thread that is hit by signals while calling.

**Done when**
- 64 threads making a million calls each, with 100 signals a second, give right results and no crash, three runs in a row
- a call costs under 100 ns
- `hostlibs.py` lists a working set in containers of Debian 13, Ubuntu 24.04, Fedora and Arch (Mesa starts and names its renderer)

## M2.3 The window session: layout
Status: done
Needs: M1.7
Model: Sonnet, then review
Proof: Win.java (`session`, `place`, `focus`, `config`)

**Goal** Android's `ViewRootImpl` runs unchanged: activities, dialogs, menus and pop-ups get their place and size, and the right one has the focus.

**Read** T15, T18, T19; Android's `WindowLayout.java`, `WindowManager.LayoutParams`

**Files** `runtime/java/org/kitedroid/window/WindowSession.java`, `Placement.java`, `Focus.java`, `AppConfiguration.java`, `tests/runtime/java/PlacementTest.java`, `tests/runtime/window/WindowsTest.java`

**Do**
1. `Placement` is pure: screen size, parent frame, gravity, margins, flags and asked size in; frame out. Test with a table of cases (full screen, dialog, drop-down near the edge, `FLAG_LAYOUT_NO_LIMITS`, sub-windows).
2. `WindowSession` answers `addToDisplay*`, `relayout*` and `remove`, fills in the result object, makes the input channel pair.
3. Focus goes to the topmost visible window that takes it (`FLAG_NOT_FOCUSABLE`), after every change.
4. System bars: none. Insets are zero, except the on-screen keyboard later.
5. A new size or density reaches the app as a configuration change; activities that do not handle it are made again (M1.6).

**Watch out** `relayoutAsync` may come from another thread. The result object's fields differ between Android versions: use the real class, not positions.

**Done when** `PlacementTest` passes; the test app's dialog, option menu and spinner appear in its picture at the right places, with darkening behind the dialog.

**As built** The rules inside `Placement` are Android's own `WindowLayout`, not a copy of them, so its table runs inside Android and not on a plain JVM.

## M2.4 The graphics driver Android sees
Status: done
Needs: M2.1, M2.2, M2.3
Model: Opus
Proof: gl_driver.c, gl_stub.c, gralloc.h, Gl.java (`layers`, `blank`)

**Goal** Android's own renderer draws every window with the desktop's Mesa into buffers that can be handed on.

**Read** T14, T17 to T22, T79, T80; Android's EGL loader (`frameworks/native/opengl/libs/EGL/Loader.cpp`)

**Files** `runtime/native/egl_driver.c`, `egl_config.c`, `native_window.c`, `buffers.c`, `runtime/java/org/kitedroid/window/Layers.java`, `tests/runtime/native/egl_test.c`, `tests/runtime/test_egl.py`

**Do**
1. Split the proof's one file by job: finding functions, configs, contexts and surfaces, native windows, buffers.
2. Each Android window gets a layer: three GBM buffers, each with a framebuffer object of its own (T14). `eglSwapBuffers` hands the finished one on and takes a free one; if none is free, it waits for `released`.
3. A fence travels with each picture (`EGL_ANDROID_native_fence_sync` when Mesa has it).
4. Buffers follow the window's size. Old ones are freed after `released`.
5. Extensions: pass on what Mesa has, minus what makes Android take a path that does not exist here, plus the ones Android needs. Keep the list in one table, with a reason for each.
6. `Layers.java`: Android's own screen layer calls do nothing.
7. Apps that write pixels themselves (`lockCanvas`, `ANativeWindow_lock`) get a plain buffer, copied by the chip.

**Watch out** T14 first, T21 always. `glBindFramebuffer(0)` must mean the window's own object, and asking which one is bound must answer 0.

**Done when**
- `egl_test`: two windows and a dialog in one context, 1,000 pictures each, every one with the right colour
- the ten apps of M1.7 look the same as on the processor (over 99 % of pixels within 8 of 255)
- a scrolling list holds 60 pictures a second at 1080p

## M2.5 The desktop side: `kite-droidd` and its windows
Status: done
Needs: M2.1
Model: Sonnet, then review
Proof: scripts/windows.py, scripts/board.py

**Goal** One helper shows a normal window per app, and speaks the protocol's window part.

**Read** docs/PROTOCOL.md "Lines" and "Windows"; T76 to T80

**Files** `host/kitedroid/daemon.py`, `connection.py`, `messages.py`, `window.py`, `layers.py`, `keys.py`, `tests/unit/test_messages.py`, `tests/unit/test_connection.py`, `tests/desk/test_window.py` with a made-up app written in Python

**Do**
1. `messages.py`: one dataclass per message with its checks (types, ranges, number of files). **Nothing else in the program reads raw JSON.**
2. `connection.py`: reading lines and files, limits, closing on bad input, on the GLib main loop without a thread.
3. `window.py`: an ordinary GTK 4 window with the desktop's own title bar. Its size is given to the app in real pixels, with the real scale of the screen it is on; both follow when the window moves to another screen.
4. `layers.py`: puts the layers on top of each other, with darkening. Buffers go back with `released` once GTK is done with them.
5. Input: mouse, wheel, touchpad, touch with several fingers, and keys through GTK's input method (`text`, `compose`); keys that are not text by the table in `keys.py`.
6. The window's app id is the desktop file's name, so docks and switchers show the right icon.

**Watch out** T16. The app is not trusted: every number is checked before it reaches GTK. A slow app must not hold up other apps' windows. Never block the main loop.

**Done when**
- unit tests: 30 bad messages each close the connection and leave no open file behind (count `/proc/self/fd`)
- desk test: the made-up app gets the right touch, scroll, text and key events; a resize gives the right pixel size at 100 %, 125 % and 200 %

## M2.6 Joining the two
Status: done
Needs: M2.4, M2.5
Model: Sonnet, then review
Proof: Win.java (`compose`, `input`)

**Goal** `kd run app.apk` opens the app in a window on the test desktop. It draws only when something changed and the window is visible.

**Read** T17

**Files** `runtime/java/org/kitedroid/link/Link.java`, `Message.java`, `window/Presenter.java`, `window/FrameClock.java`, `window/InputEvents.java`, `tests/runtime/java/LinkTest.java`, `tests/desk/test_app_window.py`

**Do**
1. `Link`: one connection, one reading thread, requests with an answer later (`CompletableFuture`), events to listeners on the main thread, files in and out. All later parts use it.
2. `Presenter`: after a change, tells the desktop side which layers there are, once per picture.
3. `FrameClock`: Android's `Choreographer` runs on the desktop's `frame` events, at the screen's real rate. No event, no work.
4. `InputEvents`: touch with several fingers, touch outside a pop-up, wheel as a scroll event, a long press by holding, right click as a long press or context click, keys, text through the field's input connection.
5. When the window is covered or on another workspace, the app gets no `frame` and stops drawing.

**Watch out** An app that asks for a frame while hidden must still get its other work done: `postDelayed` and threads go on. Text goes to the focused field of the focused window; ask for a new input connection whenever either changes.

**Done when**
- the test app: press, type "Grüße 你好", select all, delete, pinch, open and close a menu, resize; each checked by picture
- standing still for 10 s: under 0.1 % of a core and under 2 wake-ups a second, app and helper together
- all ten apps of M1.7 open a window with their words in it

## M2.7 Pictures inside a window
Status: doing (built; Organic Maps' map view comes only after a map download, which needs the network of M3.6)
Needs: M2.6
Model: Opus
Proof: Gl.java (`Inner`, `queue`, `house`, `sized`), gl_driver.c (the part for real `Surface` objects)

**Goal** `SurfaceView`, `TextureView`, `GLSurfaceView` and native activities work: maps, games and later video.

**Read** T18, T19

**Files** `runtime/java/org/kitedroid/window/InnerSurfaces.java`, `runtime/native/native_window.c`, test app screens, `tests/desk/test_surfaces.py`

**Do**
1. Give a `SurfaceView` a layer of its own under the window when the window has a hole there, so its pictures reach the desktop without another copy. Fall back to drawing it as part of the window when it is see-through or moves.
2. `TextureView` stays inside Android's own renderer.
3. Native code's `ANativeWindow_fromSurface`, `setBuffersGeometry`, `lock` and `unlockAndPost`.
4. Order and size stay in step with the window while scrolling and resizing: both change in the same `present`.

**Watch out** T18: check the offset with a test that fails loudly when Android's class changes, instead of trusting a number.

**Done when** test screens for each kind show moving colour in the right place while resizing; Shattered Pixel Dungeon and Organic Maps (map view) are drawn right.

## M2.8 Text, cursor, title and theme
Status: done
Needs: M2.6
Model: Sonnet
Proof: Win.java (`text`, `key`)

**Goal** The small things that make a window feel native.

**Read** PROTOCOL.md `text-input`, `cursor`, `title`, `configure`

**Files** `runtime/java/org/kitedroid/window/TextInput.java`, `Pointer.java`, `host/kitedroid/window.py`, `tests/desk/test_text.py`

**Do**
1. Input method windows of the desktop appear next to the text cursor. Password fields say so, and get no suggestions.
2. The on-screen keyboard of the desktop comes up on touch, and goes away with the field.
3. Mouse cursor shapes; the window's title and colour from the activity's task description.
4. Dark or light as the desktop is; font size from the desktop's text scale.
5. Escape and the mouse's back button go back. At the first screen, back closes nothing and puts the window in the background, as on Android.

**Watch out** On Wayland the on-screen keyboard is the desktop's business: only say that text is wanted.

**Done when** composing (`´` then `e`) gives `é` in the test app; switching the desktop to dark changes the app's colours without a restart.
