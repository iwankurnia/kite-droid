# M9: Getting Android

Each user's computer fetches Google's own ready-made Android from Google (D1, decided 2027-01-01). kite-droid's packages hold none of it. This milestone makes that one short, safe step, and
prepares for the day Google deletes the build. First it looks at a second place to get it from, whose parts might go into our package (M9.1a, owner's word of 2027-01-01);
if that is what the owner chooses, M9.2 to M9.4, M10.2 and M13.2 change with it.

## M9.1a The Android 17 image of Google's SDK
Status: done (the owner kept D1)
Needs: M3.8
Model: Sonnet, then review
Proof: -

**Goal** Know whether Google's SDK image can take the place of the build server's, and whether its parts may go into our package.

**Read** DECISIONS D1

**Files** `platform/pins.toml`, `tools/kd`, `platform/unpack.py`, `docs/DECISIONS.md`, `docs/TRAPS.md`

**Do**
1. **Ask the owner first:** the download asks for the Android SDK licence to be accepted, which only the owner can do. Wait for the yes, or for the file.
2. Take `system-images;android-37.2;default;x86_64` from https://dl.google.com/android/repository/sys-img/android/sys-img2-5.xml (revision 8, 1,070 MB); `aosp_atd` beside it is smaller, made for automated tests, and may lack parts such as the web view. Pin it with its checksum next to the present build, not in its place.
3. Run `ApiCheck` and all tests on it. Compare with build 17174557: jars, libraries, web view, fonts, security patch.
4. Go through the licences of what we would keep, from the image's own notices: for each part its licence, and whether it may be passed on. One that is not clearly open source is named and not kept.
5. Write into D1 what was found, for and against: in our package, or fetched by each computer, and from which of the two places. **The owner decides.**

**Watch out** The SDK licence forbids passing the SDK on (3.4) and says that parts under an open-source licence follow that licence alone (3.5). Tinydroid ships a cut-down Android 11 image on that
reading. It is a reading, not legal advice: say so to the owner. Nothing of the image goes into the repository or a package before the decision.

**Done when** all tests have run on the image, each difference is explained, and D1 has the comparison and the owner's word.

## M9.1 The list of files we really need
Status: done
Needs: M9.1a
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

## M9.2 Fetching Android on the user's computer
Status: done
Needs: M9.1
Model: Sonnet, then review
Proof: -

**Goal** `kite-droid setup`, or the first app, fetches Android from Google, checks it and unpacks only what is needed.

**Read** DECISIONS D1; `tools/kd fetch` (M0.3); `host/kitedroid/setup.py` and `progress.py` (M3.8)

**Files** `host/kitedroid/fetch.py`, `host/kitedroid/images.py`, `host/kitedroid/cli.py`, `host/kitedroid/data/android.toml`, `tests/unit/test_fetch.py`, `tests/desk/test_first_start.py`

**Do**
1. Before anything is fetched, say what it is, that it comes from Google and not from us, its size, the disk it needs, and where Google's terms are. Go on only after a yes (`--yes` for scripts). Nothing is fetched in the background.
2. Fetch over https from the pinned address, in pieces, going on after a break. The checksums are in our package: whatever does not match is removed and never unpacked.
3. Unpack without root and without mounting, only the files of M9.1, as M3.8 makes its folder: new folder, lock, check, rename. The fetched file is removed afterwards.
4. `--from FILE` takes a copy the person already has, checked the same way.
5. `kite-droid remove-android` frees the room; apps and their data stay.

**Watch out** The image readers now read a file from outside: sizes and offsets are checked, names go through the same rules as a package's (M3.3). A computer with a metered connection: say so and ask (NetworkManager tells).

**Done when** on a container with nothing but the package, setup fetches, checks and unpacks, and the test app opens; a break, a wrong byte, a full disk and a cancel each leave nothing half made; the
download size and disk use are in MEASUREMENTS.md.

## M9.3 When Google deletes the build
Status: done
Needs: M9.2
Model: Sonnet, then review
Proof: -

**Goal** Losing one build does not stop new users, and moving to the next one is routine.

**Files** `tools/newer_build.py`, `.github/workflows/android-build.yml`, `host/kitedroid/data/android.toml`, `docs/updating-android.md`

**Do**
1. `android.toml` may name several tested builds, newest first. Setup takes the first that is still there; when none is, it says so plainly, names `--from`, and installed computers go on working.
2. `tools/newer_build.py` finds the newest good build of `aosp-android-latest-release`, pins it in a working copy and runs `ApiCheck` and all tests on it. It never accepts a build by itself: a person commits the new pins.
3. A weekly check, with the repository's own machines, only asks whether the pinned files still answer, and fails loudly when they do not.
4. `docs/updating-android.md`: the steps, what broke last time, how security fixes reach users, and the way back of building it ourselves (D1: target, machine, cost).

**Watch out** Only a build that passed all tests may be named. A newer build found on a user's computer is never taken unasked or unpinned.

**Done when** a made-up server that has lost the first build gives the second; one that has lost all gives the plain message; `newer_build.py` has been run once against the real server.

## M9.4 Licences and keeping up
Status: done (the owner answered the questions of NOTICE, 2027-01-02)
Needs: M9.3
Model: Sonnet
Proof: -

**Goal** Our own packages may be given to others, and nobody is misled about Android's part.

**Files** `packaging/NOTICE`, `tools/licences.py`, `README.md`

**Do**
1. Collect the notices of what our packages do hold; offer the source of LGPL and GPL parts (FFmpeg) as their licences ask.
2. README and the setup text say: Android comes from Google, is not part of kite-droid, and its terms are between the user and Google.
3. A script compares two versions' classes for everything in `build/api.txt` and lists changes: the first look at how big an update will be.

**Done when** `tools/licences.py` fails when a file in a package has no licence, and when any of Android's files, or something made from them, would go into one; the owner has read NOTICE.
