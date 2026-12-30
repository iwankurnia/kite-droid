# M0: Ground

One command fetches, builds and tests everything, in containers, the same way on any computer.

## M0.1 The build container and the `kd` command
Status: done
Needs: -
Model: Sonnet
Proof: box/Dockerfile, box2/Dockerfile, scripts/make.sh

**Goal** `tools/kd` runs every later command in one container image, without root and without installing anything on the computer.

**Read** CLAUDE.md, proof/README.md

**Files** `tools/kd` (Python, no dependencies), `tools/container/Dockerfile`, `tools/container/desk.Dockerfile` (empty stage for M0.6), `tests/unit/test_kd.py`

**Do**
1. `kd` finds `podman` or `docker` (`KD_ENGINE` overrides) and refuses with a clear message if neither works without root.
2. Image `kite-droid-build` from `debian:trixie`, pinned by digest: `openjdk-21-jdk-headless gcc libc6-dev make pkg-config python3 python3-gi python3-pytest shellcheck erofs-utils e2fsprogs unzip aapt binutils ca-certificates`, and `ruff` as the wheel from PyPI, pinned by checksum (Debian 13 has no `ruff`). Its tag is a hash of the Dockerfile, so it is rebuilt only when that changes.
3. Commands as subcommands with one function each: `build`, `test [NAME]`, `fetch`, `run`, `clean`, `shell`. Those that come later answer "comes with M0.3" and end with code 2.
4. Every container run: `--rm --network none` (only `fetch` and building the image have a network), the repository mounted read-only, `build/` and `cache/` writable, and what they write belongs to the caller. `kd build` has nothing of ours to compile yet: it writes the tools' versions to `build/tools.txt`.
5. `kd clean` removes `build/`, `cache/`, `out/` and images named `kite-droid-*`. It lists them with sizes first and asks; `--yes` skips the question.

**Watch out** T40, T41. With rootless Docker, user 0 in the container is the person outside; with Podman use `--userns=keep-id`. Files in `build/` must belong to the person in both cases.

**Done when**
- `tools/kd test` runs the unit tests in the container and passes
- `tools/kd build && ls -ln build` shows files owned by the caller
- after `tools/kd clean`, `git status` shows nothing that `kd` made, and there is no `kite-droid-*` image

## M0.2 Checks on every change
Status: done
Needs: M0.1
Model: Sonnet
Proof: -

**Goal** Style and simple mistakes are caught by one command, on the computer and on GitHub.

**Read** .editorconfig

**Files** `tools/lint.py`, `ruff.toml`, `.github/workflows/check.yml`, `tests/unit/test_lint.py`, `tests/conftest.py` (the markers), `tools/kd`

**Do**
1. `kd test lint`: `ruff check`, `ruff format --check`, `shellcheck`, `tools/plan.py check`, and that no file outside `proof/` has a line over 110 characters (`.md` excepted). `kd test` without a name runs this and then all tests.
2. Our own rules in `tools/lint.py`, `proof/` left out: no path into somebody's home folder (`/home/` and a name); the word "kiteos" in `host/`, `runtime/` or `bridge/` only in `host/kitedroid/backends/kiteos.py`; no import from `proof`.
3. The workflow runs `kd test` on push and pull request, with `permissions: contents: read` and actions pinned by commit. Tests that need Android's files are skipped there by a marker, **and the run says how many were skipped**.

**Watch out** A hosted runner has no graphics render node; mark those tests `needs_gpu`.

**Done when**
- `tools/kd test lint` passes, and fails for each rule when a bad file is added (tested in `test_lint.py`)

## M0.3 Fetching Android's parts, pinned
Status: done
Needs: M0.1
Model: Sonnet
Proof: scripts/fetch.sh, scripts/apex.sh, scripts/apexlist.py

**Goal** `kd fetch` downloads every outside part once, checks it, and unpacks Android into `cache/android/`.

**Read** docs/DECISIONS.md D1; T2, T5

**Files** `platform/pins.toml`, `platform/fetch.py`, `platform/unpack.py`, `tests/unit/test_fetch.py`, `tests/unit/test_unpack.py`, `tools/kd` (the `fetch` command)

**Do**
1. `pins.toml`: one table per downloaded file with `url`, `file` (its name in `cache/downloads`), `sha256`, `size`, `licence`, `use` (`dev` or `release`). Start with:
   - `android-dev`: Google's build 17174557, target `aosp_cf_x86_64_only_phone-userdebug`, `use = "dev"`. Two files out of `aosp_cf_x86_64_only_phone-target_files-17174557.zip` (2.6 GB): `IMAGES/system.img` (788 MB to download, 1,195,532,288 bytes unpacked, sha256 `a38f852ed2014de49703bb58f75dc36c323434a010192089a03207e164940a67`) and `IMAGES/product.img` (233 MB, holds the web view; write down its checksum). Also `manifest_17174557.xml` and `sbom/sbom.spdx.json`
   - `android-classes`: `https://repo1.maven.org/maven2/org/robolectric/android-all/17-robolectric-16653203/android-all-17-robolectric-16653203.jar`, sha256 `60f983b8bf180fa0790596c22a130c79ecf18b6d991b719de23100d4d6ff61a1`, 231,203,411 bytes, Apache-2.0
   - `r8`: a fixed version from Google's Maven repository. Take the newest once, and write down its checksum
   - How to get at it: `https://ci.android.com/builds/submitted/17174557/aosp_cf_x86_64_only_phone-userdebug/latest/view/FILE` is a page that contains `"artifactUrl":"..."`. That address answers `Range` requests, so Python's `zipfile` over a small reader fetches single files out of the big archive. The address runs out after a while: ask for it anew each time.
   - **Google deletes old builds.** After the first download keep the files in the owner's own backup. If they are gone, take the newest build of the branch `aosp-android-latest-release` and run all tests on it.
2. `fetch.py`: continues a broken download, checks size and sha256, writes to a temporary name and renames, shows progress, does nothing when the file is there and right.
3. `unpack.py`: `system.img` (erofs: `fsck.erofs --extract`; Android's files are in its folder `system`), then every `system/apex/*.apex`. A module's inner image is erofs or ext4 (`debugfs rdump`); a compressed module has `original_apex` inside. Result: `cache/android/system`, `cache/android/apex/<name>`, `apex-info-list.xml`, and `cache/android/manifest.json` with every file's size and sha256.
4. Unpack into a new folder and rename at the end, so a broken run leaves nothing half done.

**Watch out** An archive may hold paths such as `../x`: refuse any entry that leaves the target folder, and test it. The unpacked modules are named without version numbers. Unpacked files keep strict rights (`build.prop` is 0600): they must belong to the user who starts the box, or Android starts without any settings and stops with "abilist64 is not expected to be empty".

**Done when**
- `tools/kd fetch` twice: the second run takes under 5 seconds and downloads nothing
- `ls cache/android/apex | wc -l` says 39 (38 modules and the list)
- changing one digit of a checksum in `pins.toml` makes `kd fetch` stop with the part's name (unit test)

## M0.4 Compiling Java against Android 17's real classes
Status: done
Needs: M0.3
Model: Sonnet
Proof: scripts/build.sh, stubsrc/

**Goal** Our Java code uses Android's hidden classes directly, and a check finds every one that the running Android does not have.

**Read** T5

**Known** (looked up in the jar's index on 2026-12-30, nothing compiled yet): 63,199 classes, API 37, build `CLR2.260407.049`, hidden members included (`ActivityThread.sMainThreadHandler`, `ServiceManager.sServiceManager`, `IActivityManager`). The class files are **Java 21** (version 65), so an older `javac` cannot read them. **They are older than our Android:** API 37.0 against 37.2. Classes such as `AddWindowResult` are missing: use a newer jar if there is one (on 2026-12-30 there was none), otherwise make a small one from the running Android's own classes (`dex2jar` is not needed: empty versions of the few missing classes are enough, as in `proof/stubsrc/`), and let `api_check.py` find them.

**Files** `runtime/java/build.py`, `runtime/java/org/kitedroid/Main.java` (prints one line), `tools/api_check.py`, `tests/runtime/test_api.py`, `tests/runtime/ApiCheck.java`, `tools/kd` (`build` runs both scripts)

**Do**
1. Compile with JDK 21's `javac --release 17 -proc:none -cp android-classes.jar` (our code stays Java 17, only the compiler is newer), then D8 (`--min-api 34 --lib android-classes.jar`) into `build/kite-droid.jar` (a dex file in a zip).
2. `android.*` comes from the jar, `java.*` from the JDK. Android's own additions to `java.*` and `dalvik.*` are seldom needed: reach a hidden `java.*` member through `Hidden` (M1.1). If D8 refuses the jar as `--lib`, give it as `--classpath`, and write down in the hand-off which worked.
3. `api_check.py`: list every Android class, method and field our classes refer to (from the class files' constant pool, read directly: a member inherited from Android is named under our own class, and finding where it comes from needs each class's supertypes and members), write them to `build/api.txt`, one per line in JVM notation.
4. `ApiCheck.java` (test code, runs inside Android once M1.2 works) reads that list and looks each one up in the running classes. Until then the test is marked as waiting for M1.2.

**Watch out** The jar was built from a different Android 17 build than our image; small differences are likely. That is what the check is for: a missing method must be found here, not by a crash in an app.

**Done when**
- `Main.java` refers to `android.app.ActivityThread` and `android.os.ServiceManager` without reflection and compiles
- `build/kite-droid.jar` contains `classes.dex`
- `build/api.txt` lists those classes

## M0.5 Compiling C for Bionic and for glibc
Status: done
Needs: M0.3
Model: Sonnet, then review
Proof: scripts/cc.sh, scripts/gl.sh, scripts/media.sh

**Goal** Two clean ways to compile C: for Android's side and for the desktop's side, with warnings as errors.

**Read** T23, DESIGN.md "Graphics"

**Files** `runtime/native/Makefile`, `runtime/native/include/bionic.h`, `runtime/native/hello.c`, `bridge/Makefile`, `bridge/hello.c`, `tests/runtime/test_native.py`, `tests/runtime/load.c`, `tools/container/bridge.Dockerfile`, `tools/glibc_check.py`, `tests/unit/test_glibc_check.py`

**Do**
1. **Android's side:** Debian's `gcc` with `-nostdlib -ffreestanding -fno-builtin -fno-stack-protector -U_FORTIFY_SOURCE -mfsgsbase -fPIC -fvisibility=hidden`, linked against the unpacked `libc.so` of the runtime module, `-Wl,--hash-style=both,-z,max-page-size=16384,-z,defs` (a function no library has stops the build). No NDK: Google's licence for it is a separate question, and this is enough.
2. `bionic.h` declares the few functions we use. Declare them by hand with a comment naming the Bionic header they come from. Never include glibc headers in this folder; the Makefile uses `-nostdinc` with GCC's own include folder only. `-ffreestanding` above is for that: without it GCC's `stdint.h` looks for glibc's and the build stops.
3. **The desktop's side:** normal compile, in a container with an **older glibc** (`debian:bookworm`, 2.36), so the result runs on every distribution named in D7. `kd build` checks with `objdump -T` that no symbol newer than `GLIBC_2.36` is used.
4. A `hello` library on each side, with a test that loads it. Android's linker loads the one for Android's side without the box: `linker64 /full/path/program` with `LD_LIBRARY_PATH` set to the runtime module's `lib64/bionic`. It warns that it has no `ld.config.txt`; that is expected there.

**Watch out** GCC calls `memcpy` and `memset` on its own: copying a large structure becomes a `memcpy` even with `-fno-builtin` (which, with GCC 14, does stop a plain loop becoming `memset`). Provide `memset`, `memcpy` and `memmove` from Bionic, never your own copy with the same name.

**Done when**
- `tools/kd build` makes `build/native/libkd_hello.so` with `readelf -d` showing only `libc.so` as needed
- the glibc check fails when a newer symbol is used on purpose (unit test)

## M0.6 The hidden test desktop
Status: done
Needs: M0.1
Model: Sonnet
Proof: scripts/desk.sh, scripts/desk-inside.sh, scripts/yes.py, scripts/mover.py, scripts/viewer.py, scripts/mem.py, box3/Dockerfile

**Goal** A desktop in a container that nobody sees, on which tests open windows, press, type and take pictures.

**Read** T39, T27, T34

**Files** `tools/container/desk.Dockerfile`, `tests/desk/desk.py`, `tests/desk/person.py`, `tests/desk/test_desk.py`, `tools/measure.py`, `tests/desk/pointer.py`, `tests/desk/programs.py`, `tests/desk/window.py`, `tests/unit/test_measure.py`

**Do**
1. Image `kite-droid-desk`: `sway grim wtype wlr-randr xwayland dbus pipewire wireplumber xdg-desktop-portal xdg-desktop-portal-gtk xdg-desktop-portal-wlr gir1.2-gtk-4.0 python3-gi tesseract-ocr tesseract-ocr-eng fonts-dejavu-core python3-pytest libgl1-mesa-dri libegl-mesa0`. Without the font GTK draws boxes in place of letters.
2. `desk.py` is a context manager: starts a private session bus, PipeWire with a silent speaker, portals, and `sway` headless; with `gpu=True` it uses `/dev/dri/renderD128` and the gles2 renderer. `kd` passes that device into the container, for the tests marked `needs_gpu` only. It ends everything it started, also after an error. A headless sway has no pointer and no keyboard: the desktop brings its own (T52, T53).
3. `person.py`: `picture()`, `wait_still()` (two equal pictures 200 ms apart, at most 10 s), `find_text(text)` (OCR, returns a place), `press(x, y)` or `press("Allow")`, `type(text)`, `key(name)`, `drag(...)`. Presses always wait for a still window first (T54).
4. `measure.py PID`: PSS, own, and the groups of `proof/scripts/mem.py`; processor time and wake-ups over a given time; JSON output.

**Watch out** `sway` headless without a graphics chip gives formats the screen cast portal refuses; screen sharing tests need `gpu=True`.

**Done when**
- a test opens a small GTK 4 window, types into it, reads the text back by OCR and passes five times in a row
- after the tests, `docker ps -a` shows nothing of ours
