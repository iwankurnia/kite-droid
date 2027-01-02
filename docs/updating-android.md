# Updating Android

kite-droid does not ship Android: each computer fetches Google's build ([DECISIONS](DECISIONS.md), D1). Google deletes old
builds, so moving to a newer one is routine, not an emergency, if the steps below are kept up.

## What is pinned where

- `host/kitedroid/data/android.toml`: the builds that users fetch, newest first. Setup takes the first that Google still has.
  **Only a build that passed all tests may be named there.** Nothing newer is ever taken unpinned.
- `platform/pins.toml`, `android-dev.*`: the Android that our tests run on. Keep it the same as the first build above.
- `platform/files.toml`: the files we keep. It is one list for every named build, so each must pass with it.

## What of ours depends on the build

HWUI's three unexported functions are looked up in the Android that is there, when its parts are prepared
(`platform/symbols.py`, handed over as `KD_HWUI`), and our library takes no address outside libhwui's code. No
address of one build is in what we ship. What stays tied to an Android **version**, and is to be looked at when that
changes (a newer build of the same version has not changed them so far):

- `frames.c` takes the render thread as the second word of HWUI's `DummyVsyncSource`, unchecked.
- `buffers.c` stands in for libui's `GraphicBufferAllocator` and `GraphicBufferMapper`: their functions' names and
  signatures, and the fields of the objects laid over them.
- `graphics.h`'s window and buffer structures are the platform's published ones.
- Functions found by their C++ names (`redirect.c`, `sensors.c`, `layers.c`, `symbols.py`): a name that has gone is
  said, or the stand-in is not used. `libmediandk`'s functions are looked up by name at run time; one that has gone
  answers nothing.

## Noticing

Every Monday `.github/workflows/android-build.yml` asks for the first byte of each pinned build and fails when one is gone
(`tools/newer_build.py --still-there` does the same by hand). A gone build is answered with a page that names no file, or
with 404 or 410. Only that leads setup to the next build; a wrong checksum or size stops it.

## Moving to a newer build

`tools/api_diff.py OLD.jar NEW.jar` says first what differs, in what we use, between two jars of Android's classes.

1. `python3 tools/newer_build.py` (`--build N` for a particular one). It fetches about 1.1 GB of images and 33 MB of lists
   into a copy of the repository under `build/newer/N`, pins them there and runs `kd fetch`, `kd build` and `kd test`. The
   copy is of the last commit, so commit what it should contain first. It commits nothing.
2. If the build fails for a missing or new file, make the file list again ([the list's tool](../tools/files_used.py)) and
   check that the **older named builds still pass** with it; if they cannot, remove them from `android.toml`.
3. Read `git diff` in the copy. Take `android.toml` and `pins.toml` over, and commit them yourself. Keep one or two older
   builds in `android.toml` while Google still has them.
4. Put your own copy of the four new `android-dev` files in your backup, then remove `build/newer/N`.

## How security fixes reach users

They come in Google's newer builds. A user gets one when a kite-droid release names it and they run `kite-droid setup`,
which asks before fetching. Nothing is fetched unasked. `doctor`, `list` and `setup` say when their Android is older than
the package's; starting an app does not.

## What broke last time

Nothing has broken yet. The first trial, 2027-01-02: build 17364428 (17174557 pinned) was fetched and pinned by the tool;
`kd build`, `test_api` and the full `kd test` ran on it and no test failed. Only `lint` did, on a line that the tool itself
had written too long, since mended. Many tests were skipped: the copy has no fetched test apps or films. It is therefore
**not named** in `android.toml` yet.

## If Google stops offering builds: building our own (D1)

- **Target:** `aosp_cf_x86_64_only_phone-userdebug` from the public source, tag of the release.
- **Machine:** about 16 processors, 64 GB of memory and 400 GB of disk (Hetzner CCX43 or the like: about 0.38 euro an hour
  without tax on 30 December 2026; its 360 GB disk needs a checkout without history, or a volume added).
- **Time:** 2 to 5 hours for a full build, an estimate; GitHub's free machines are far too small.
- **Then:** we may pass it on, with the sources that its licences ask for, and `android.toml` would point at our own server.

The Android 17 image of Google's SDK also works (D1, M9.1a), as a second place to fetch from; each person would have to
accept its licence, and unpacking a disk image would have to be written.
