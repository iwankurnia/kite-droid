# M3: Box and install

`kite-droid install app.apk`, then the app is in the desktop's menu and starts sealed off, with network.

## M3.1 The command, folders and settings
Status: done
Needs: M2.6
Model: Sonnet
Proof: -

**Goal** The `kite-droid` command with its folders, and a check of the computer.

**Read** DECISIONS D7

**Files** `host/kitedroid/cli.py`, `paths.py`, `doctor.py`, `settings.py`, `tests/unit/test_paths.py`, `tests/unit/test_doctor.py`

**Do**
1. Commands: `install`, `remove`, `list`, `run`, `stop`, `info`, `logs`, `doctor`, `settings`. Plain words in every message, `--json` for programs.
2. Folders by the XDG rules: apps and their data in `$XDG_DATA_HOME/kite-droid/apps/<id>/`, settings in `$XDG_CONFIG_HOME`, sockets in `$XDG_RUNTIME_DIR/kite-droid/`, logs in `$XDG_STATE_HOME`, shared Android parts in `/usr/lib/kite-droid/` or the user's folder.
3. `doctor` checks and explains: kernel version, FSGSBASE, user namespaces allowed (also Ubuntu's AppArmor limit), render node usable, Mesa found, GTK 4.14, portals and their versions, PipeWire, `bwrap`, `pasta`. Each with "what it means" and "what to do", and what still works without it.

**Watch out** App ids come from packages: allow only `[A-Za-z0-9_.]`, no leading dot, at most 255 characters, before one becomes part of a path.

**Done when** `kite-droid doctor` in the four test distributions (containers) reports the truth for what was removed there on purpose.

## M3.2 The box
Status: done
Needs: M3.1
Model: Opus
Proof: scripts/box.sh, scripts/ap.sh

**Goal** Every app runs in a `bubblewrap` sandbox as described in DESIGN.md "The box".

**Read** T8, T24; DESIGN.md "The box"; DECISIONS D6; `man bwrap`

**Files** `host/kitedroid/box.py`, `seccomp.py`, `packaging/apparmor/kite-droid`, `docs/security.md`, `tests/unit/test_box.py`, `tests/runtime/test_box_escape.py`

**Found in M1.2** Bionic takes the property file only if, as seen inside, it belongs to user and group 0 and nobody else may write it (`prop_area.cpp`, `map_fd_ro`). Without it Android has no settings at all. The containers of M1 therefore run as user 0 inside, which is the person outside. With 10100 inside, the file must still appear as owned by 0: with rootless namespaces a file of the person's shows the number the person is mapped to, so settle this before building the box (map a second number, or check what `bwrap` can show), and test it.

**Do**
1. `docs/security.md` first: what is protected from whom, what is not (a fault in the kernel or in the graphics driver), and why each part is there.
2. `box.py` builds the command line as a list from a small description, with a test that compares it with the expected one. User and group number 10100 inside. New spaces for users, processes, IPC, names and network. No capabilities, `--die-with-parent`, `--new-session`, `--as-pid-1` weighed against a small first process that collects ended children.
3. System calls: start from an allow list recorded by running the ten apps, plus Android's own list for apps (`bionic/libc/SECCOMP_ALLOWLIST_APP.TXT`). Refuse with `EPERM` or `ENOSYS`, as Android's callers expect; log refusals in development.
4. `/dev`: a small private one, plus the render node. `/dev/binder` is an empty file. `/proc` is the box's own; `/sys` shows only what Mesa needs for the chip.
5. Limits through `systemd-run --user --scope` when systemd is there (memory, processes), otherwise `prlimit`.
6. Remove the `getuid` stand-in (M1.5, `runtime/native/binder.c`), now that the number is real.
7. Ubuntu refuses user namespaces to unknown programs: ship an AppArmor profile for our own copy of the call, and let `doctor` tell when it is missing.

**Watch out** Without its own network space, an app reaches abstract sockets of the desktop (X11's among them): never share it. Files from `hostlibs.py` are shown one by one, read-only.

**Done when**
- `test_box_escape.py`, from inside: no home folder, no other app's data, no session bus, no display, no other process, no abstract socket, no `ptrace` of the helper, no new user namespace, `id -u` says 10100
- the ten apps still open; start time grows by less than 50 ms

## M3.3 Installing a package
Status: done
Needs: M3.2
Model: Sonnet, then review
Proof: scripts/install2.sh, Packages.java

**Goal** `kite-droid install FILE` checks, copies and prepares a package; a broken or false one changes nothing.

**Read** T9; Android's documentation of APK signature schemes v2, v3 and v3.1

**Files** `host/kitedroid/install.py`, `runtime/java/org/kitedroid/tools/Inspect.java`, `host/kitedroid/bundles.py`, `tests/unit/test_install.py`, `tests/runtime/test_inspect.py`

**Do**
1. `Inspect` runs **inside a box without data or network** and prints JSON: id, name in the desktop's language, version, SDK numbers, permissions, features, processor kinds, signer certificates (checked by Android's own `ApkSignatureVerifier`), icon as PNG.
2. The desktop side never parses the package itself, except for the outer zip of `.apks`, `.xapk` and `.apkm` bundles: choose the base, x86-64, density and language parts.
3. Rules: signature valid; an update has the same signer (or a proven key change) and not a lower version; x86-64 or no native code (otherwise say "needs the ARM translator", M12).
4. Copy into a new folder, unpack native libraries, run `dex2oat64` (T9), rename at the end. Keep the old version until the new one has started once. Then look at Organic Maps' map view, which M2.7 still waits for.
5. Show before installing: name, version, who signed it (new or known), what it may ask for.

**Watch out** A package is untrusted input: size limits, no path from it is used as a path. Prepared code must be made again when Android's parts change: keep their hash beside it.

**Done when** tests: normal, broken zip, changed byte, other signer, older version, ARM only, bundle, disk full (small tmpfs) each give the right message and leave the old version working.

## M3.4 Menu entry, icon and start
Status: done
Needs: M3.3
Model: Sonnet
Proof: -

**Goal** Installed apps are in the desktop's menu with their icon, and start with a click.

**Read** freedesktop's desktop entry and icon theme specifications

**Files** `host/kitedroid/desktop_entry.py`, `icons.py`, `daemon.py`, `packaging/systemd/kite-droidd.socket`, `kite-droidd.service`, `tests/unit/test_desktop_entry.py`, `tests/desk/test_launch.py`

**Do**
1. `kite-droid-<id>.desktop` in the user's applications folder, with names in all languages of the package, categories guessed from Android's own, `StartupWMClass`, and `X-KiteDroid-Id`.
2. Icons: adaptive icons drawn with the desktop's usual rounded shape at 48 to 512 pixels, and the single-colour version when the app has one.
3. `kite-droid run ID`: starts the helper when it is not there (systemd user socket, or directly), then the app. A second start brings the running window forward, with the desktop's activation token.
4. A window appears at once with the icon and the app's splash colours, and is filled by the app's first picture.
5. The helper ends 10 seconds after the last app.

**Watch out** Names from a package may contain line breaks or `%`: escape by the specification, and test it.

**Done when** `desktop-file-validate` accepts the entries of all test apps; a desk test starts one through its entry, twice, and has one window.

## M3.5 Stopping, crashes and logs
Status: open
Needs: M3.4
Model: Sonnet
Proof: scripts/logd.py, scripts/ap.sh

**Goal** An app that stops or hangs is noticed, explained and leaves nothing behind.

**Read** T6

**Files** `host/kitedroid/life.py`, `logs.py`, `runtime/java/org/kitedroid/start/Crash.java`, `tests/desk/test_crash.py`

**Do**
1. Closing the window: pause, stop, two seconds to save, then the box ends. `kite-droid stop --now` skips the wait.
2. Uncaught Java errors and native crashes: a readable log with the app's name, version and stack. The person sees "Notes stopped" with "Open again" and "Details".
3. Not answering for 5 seconds after input: "Notes isn't responding" with "Wait" and "Close".
4. Logs per app, at most 1 MB, two kept. They stay on the computer; nothing is ever sent.

**Watch out** Logs hold private text. File mode 0600. `kite-droid logs` says so when it prints them.

**Done when** the test app's four buttons (Java error, native crash, endless loop, `System.exit`) each give the right window, and `ps` shows no leftover afterwards.

## M3.6 Network
Status: open
Needs: M3.2
Model: Sonnet, then review
Proof: Net.java, scripts/dns.py

**Goal** Apps reach the internet, not the computer's own services, and know whether there is a connection.

**Read** SERVICES.md "connectivity"

**Files** `host/kitedroid/network.py`, `runtime/java/org/kitedroid/services/ConnectivityHandler.java`, `runtime/native/dns.c` or `host/kitedroid/names.py`, `tests/runtime/test_network.py`

**Do**
1. The box's own network space, connected by `pasta`. Ports of the computer itself (localhost) are **not** reachable. No incoming ports.
2. Name lookups: Android asks a service over `/dev/socket/dnsproxyd`; answer by the desktop's resolver, IPv4 and IPv6, with errors in Android's numbers.
3. State from NetworkManager's or systemd-networkd's bus names, otherwise from routes (netlink): connected, metered, VPN, Wi-Fi or cable. Changes reach the app's callbacks.
4. An app without `INTERNET` in its manifest gets no network at all. A setting per app can switch it off too.
5. Certificates: Android's own store, plus the desktop's extra ones only if the person switches that on.

**Watch out** The callbacks are messages with fixed bundle keys (the class names); see the proof. Do not claim "validated" when the desktop says the connection has no internet.

**Done when** tests with a local server in the container network: page loads by name over IPv4 and IPv6; `127.0.0.1` of the desktop is refused; cutting the connection reaches a callback within 2 s.

## M3.7 Web pages inside apps
Status: open
Needs: M3.6
Model: Sonnet, then review
Proof: Web.java, Answers.java (the `IWebViewUpdateService` line)

**Goal** Android's web view shows pages inside apps, with its own separate process.

**Read** SERVICES.md "WebView update"; Android's `WebViewFactory.java`

**Files** `runtime/java/org/kitedroid/services/WebViewHandler.java`, `start/ChildProcess.java`, `host/kitedroid/children.py`, `tests/desk/test_webview.py`

**Do**
1. Name the image's own web view package as the provider, and load it. Claim `FEATURE_WEBVIEW` in `Features`.
2. First with everything in one process, as the proof did.
3. Then the drawing process separately, as Chromium wants it: a second box with even less (no network, no data folder), started by the helper at the app's request, connected by a socket that is handed over. This is the first case of an app with two processes: write `ChildProcess` so that `android:process` in M7.3 can use it.

**Watch out** The web view needs a yes from the thermal service, and the video decoder list (empty until M5).

**Done when** a local test page with text, a picture, a form and a script works in the test app; the drawing process has no network (checked from outside).

## M3.8 Preparing Android's parts on the person's computer
Status: open
Needs: M3.3
Model: Sonnet
Proof: scripts/setup.sh

**Goal** The first start prepares what depends on the computer, once, with progress, and again only when needed.

**Files** `host/kitedroid/setup.py`, `platform/prepare.py`, `tests/desk/test_first_start.py`

**Do**
1. What must be made on the computer: linker configuration, boot image (if the package does not carry one), prepared apps, shader cache folder. What can be made at build time goes into the package.
2. Compare the boot image made at build time for all processors with one made here: size, start time, own memory. Keep the simpler one unless the difference is over 10 %.
3. A small window with progress and "Cancel" when it takes over 2 seconds.
4. After an update of Android's parts, prepare each app again when it is next started.

**Done when** a first start in a clean container works; a second one prepares nothing; power loss in the middle (kill -9) leads to a clean new preparation.
