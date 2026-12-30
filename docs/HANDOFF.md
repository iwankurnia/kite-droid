# Hand-off

**Read this first. Keep it short: replace the state below, add one entry to the log.**

## State (2026-12-30)

- The proof is finished; its source is in `proof/`. The Android files, apps and containers it used were deleted. `proof/README.md` says how to rebuild it.
- The design and the plan are written. **No product code exists yet**; `tools/kd` (M0.1) builds and tests in a container, and checks style and our own rules (M0.2). `tools/kd fetch` gets the pinned parts and unpacks Android into `cache/android/` (M0.3). `tools/kd build` compiles our Java into `build/kite-droid.jar` and lists what it needs from Android in `build/api.txt` (M0.4). It also compiles C on both sides (M0.5): `build/native/` against Bionic, `build/bridge/` in a second image with Debian 12's glibc 2.36, which `tools/glibc_check.py` then holds it to. `tests/desk/` has the hidden test desktop (M0.6): a headless sway in its own image, with someone who looks, reads, presses and types. **M0 is complete.** M1.1: `Hidden` is the one way to private members.
- Next: `tools/plan.py next`, which is **M1.2**.
- **D8 accepts the classes jar as `--lib`**, without a warning; `javac --release 17` takes it on the class path.
- For M1.2: turn `tests/runtime/ApiCheck.java` into dex, run it in the box as `ApiCheck build/api.txt build/classes.txt` with `kite-droid.jar` on the class path, and take the skip off `InsideAndroidTest`. Until then nothing checks our references or `Hidden`'s handles against the Android that runs.
- `tools/kd test` runs its five parts at the same time and prints each whole, in a fixed order. `tools/kd test java` runs the Java tests alone.
- In `cache/downloads/`: `system.img`, `product.img` (not unpacked yet; M3.7), `manifest.xml`, `sbom.spdx.json`, `android-classes.jar`, `r8.jar`.
- **`tools/kd clean` deletes the downloads too** (1.7 GB). Google deletes old builds, so a checked copy of the first four files is in the owner's home folder, in `kite-droid-backup/android-17174557/`. Put them back into `cache/downloads/` and `tools/kd fetch` accepts them. The copy is on the same disk: it does not protect against a disk failure. Do not change or delete it.
- A test that needs Android's files is marked `needs_android`, one that needs the graphics chip `needs_gpu` (`tests/conftest.py`). `ruff`'s rules are the pinned version's own defaults.

## Waiting for the owner

- **D1** renting a machine for a few hours to build Android: before M9. Development needs nothing: Google's ready-made build works
- **D14** the memory goal, 100 MB per app: before M8.2
- everything marked "Proposed" in [DECISIONS.md](DECISIONS.md): silence means the plan's choice stands

## Known gaps in what was proven

- **M1.2 is half done and stopped on a question (2026-12-30).** `app_process64` ends at once without a binder driver (`ProcessState.cpp`: fatal under `__ANDROID__`), before `Main` runs; the stand-in is M1.3. Tried once with the proof's `binder_shim.c`, built outside the repository: `Main` prints its line with our boot image, so nothing else blocks. Idle, alone, it was 124 to 127 MB PSS (18 to 24 MB private dirty), against the step's 45; the proof's 33 MB was `dalvikvm64`, which alone gave 70 MB here. Written: `platform/` (properties, class path, prepare, log listener, start script), the boot image check. Not yet: `kd run`, tests of `platform/`, `ApiCheck` inside Android
- **`Hidden` has no handle for a constructor, nor for a class that Java source cannot name** (`ActivityThread$AppBindData`, `ActivityClientRecord`; App.java needs both). Proposed: add them in the step that first needs them, M1.5, so that `ApiCheck` counts them too
- **`api.txt` holds what our code calls, not what it overrides or has to implement.** A callback that Android 17.2 renamed would never be called, and an interface method it added would be missing only when called. Think of this at M1.4 (stand-ins for Android's interfaces)
- **What `kd build` compiles for the desktop's side is checked, not tested:** `kd test` builds `bridge/hello.c` again with the build container's newer compiler and loads that. The file made on glibc 2.36 was loaded once by hand
- **The glibc check is given `build/bridge/*.so` only.** A step that builds a program for the desktop's side must add it in `tools/kd`
- **Only tests in `tests/desk/` get the graphics chip.** A `needs_gpu` test elsewhere is skipped on every computer; the step that writes one must give its run the device (`tools/kd`)
- **On the hidden desktop the document portal does not work** (no FUSE in the container), and screen sharing was not tried, with or without the chip
- **`tools/kd test` takes 18 to 20 s** (27 s one part after another), and about as long as the desktop's tests: 17 to 19 s beside the others, 14.8 s alone. On two processor threads it took 23 to 25 s. A look at the screen costs about 0.8 s: 0.2 s to see that it is still, 0.5 s to read it
- **Images take about twice their size** under rootless Podman, which keeps a copy with other owners for `--userns=keep-id`
- `.github/workflows/check.yml` has never run: it assumes the hosted Ubuntu 24.04 runner has a Podman that works without root
- the proof ran in a rootless Docker container; `bubblewrap` was never tried (M3.2)
- pictures went through a shared file; sharing graphics buffers with GTK 4 was never tried (M2.1)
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
