# M9: Our own Android

Until here, Android's files are Google's own ready-made build. It is not cleared for passing on (D1), so before a release we build the same source ourselves, on a machine rented for a few hours.

## M9.1 The list of files we really need
Status: open
Needs: M3.8
Model: Sonnet
Proof: scripts/setup.sh

**Goal** An exact list of Android's files kite-droid uses, checked by running with only those.

**Files** `platform/files.toml`, `tools/files_used.py`, `tests/runtime/test_files_used.py`

**Do**
1. Record which files under `/system` and `/apex` are opened while the ten apps start, play, show a web page and install (`strace -f -e trace=file` or `fanotify` in the container).
2. Add what is needed but not seen (fonts for other scripts, time zones, languages, certificates), each with its reason.
3. `kd build` makes a tree with only the listed files; all tests run on that.
4. For each file: which AOSP project builds it, its licence, and its size.

**Watch out** A missing font or language shows only as wrong text, not as an error: test Arabic, Hindi, Chinese, Japanese and emoji by picture.

**Done when** all tests pass on the reduced tree; its size is in the hand-off (the whole image unpacked is over 2 GB).

## M9.2 Trying the build
Status: open
Needs: M9.1
Model: Opus
Proof: -

**Goal** Know what a build of Android 17 needs, before paying for a machine: time, disk, memory, and which targets are enough.

**Read** DECISIONS D1; https://source.android.com/docs/setup/start/requirements ; `manifest_17174557.xml` from M0.3

**Files** `platform/aosp/README.md`, `platform/aosp/manifest.xml` (our reduced one), `platform/aosp/build.sh`

**Do**
1. **Ask the owner first** (a rented machine costs money, and the account is the owner's to open). Name the machine, its price per hour and the most it can cost, and wait for a yes. Say how it is deleted again: a machine that is only switched off may still cost money.
2. While waiting, work out from the source which modules make the files of M9.1: the framework jars, ART, `libhwui`, `libandroid_runtime`, Bionic, ICU, conscrypt, fonts, the web view package. A partial checkout (`repo init --depth=1`, only those projects and what they need) may need far less.
3. Build the same target as Google's build, `aosp_cf_x86_64_only_phone`, from the commits in its manifest. **Compare the two file by file:** what differs beyond dates and signatures needs an explanation. A small product of our own can follow later.
4. Build in a container described by a Dockerfile. Fetch the result, then delete the machine.

**Watch out** Google now publishes source only a few times a year. Security fixes in between come as bulletins and patches: note how they would reach us.

**Done when** `platform/aosp/README.md` names the targets, the projects, the disk, memory and hours one build took, and the build's checksum list.

## M9.3 Changing over
Status: open
Needs: M9.2
Model: Sonnet, then review
Proof: -

**Goal** All tests pass with our own build, and Google's ready-made build is gone from the release's `pins.toml`.

**Files** `platform/pins.toml`, `platform/files.toml`, `docs/TRAPS.md`, wherever a test finds a difference

**Do**
1. Run `ApiCheck` (M0.4) and all tests on the new files. For each difference: is it theirs, ours, or a different Android 17 version?
2. Things that may be set at build time now, instead of being worked around: our properties, no hardware warm-up, the boot image, native libraries laid out for sharing (M8). Take each only if it removes code of ours.
3. **Patches to Android stay few.** Each is a file in `platform/aosp/patches/` with its reason and what breaks without it. Prefer a stand-in in our code over a patch.
4. Replace `android-classes` with the classes of our own build.

**Done when** `kd package` stops when a part marked `use = "dev"` would go in; all tests pass; every file in the package has a source and a licence in `files.toml`.

## M9.4 Licences and keeping up
Status: open
Needs: M9.3
Model: Sonnet
Proof: -

**Goal** The package may be given to others, and it is clear how it follows Android's updates.

**Files** `packaging/NOTICE`, `tools/licences.py`, `docs/updating-android.md`

**Do**
1. Collect all notices; offer the source of GPL and LGPL parts (FFmpeg, and what Android itself carries) as their licences ask.
2. `docs/updating-android.md`: how to move to the next tag, from fetching to tests, with what broke last time.
3. A script compares two versions' classes for everything in `build/api.txt` and lists changes: the first look at how big an update will be.

**Done when** `tools/licences.py` fails when a file in the package has no licence; the owner has read NOTICE.
