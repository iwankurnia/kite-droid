# M10: Release

A package other people can install.

## M10.1 The security review
Status: open (waits for M6.4, M11.2 and the long fuzzing)
Needs: M6.4, M7.3
Model: Opus
Proof: -

**Goal** Someone who did not write it tries to get out of the box.

**Files** `docs/security.md`, `tests/fuzz/`, fixes where needed

**Do**
1. Go through every message in PROTOCOL.md, every file the desktop side reads from an app or a package, and every PipeWire connection given out. Write the attack, the check that stops it, and its test.
2. Fuzz: the message reader, package inspection, bundles, decoders, `openat2` paths under change.
3. The system call list and the box's mounts again, against what the apps really use now.
4. What remains open (graphics driver and kernel faults) is written in plain words for users.

**Done when** each finding is fixed or accepted by the owner in writing; an hour of fuzzing per target finds nothing new.

## M10.2 Packages
Status: done
Needs: M9.4
Model: Sonnet
Proof: -

**Goal** A `.deb` for Debian 13 and Ubuntu 24.04 and later, and an archive for the rest; then RPM and an Arch recipe.

**Files** `packaging/deb/`, `packaging/archive/`, `packaging/rpm/`, `packaging/arch/`, `tools/kd package`, `tests/package/test_install.py`

**Do**
1. One package, `kite-droid`: the host part and our code. Android's parts are fetched by `kite-droid setup` (M9.2); `kd package` stops when one of them, or something made from them, would go in.
2. Installed files go to `/usr/lib/kite-droid`, with the user services, the AppArmor profile and shell completions. Nothing starts by itself.
3. The same sources give the same bytes: fixed times, sorted lists, checked by building twice.
4. Removing the package leaves the person's apps, data and the fetched Android, and says where they are and how to free the room.

5. A second package, `kite-droid-microg`, with its own version (`packaging/microg/pins.toml`), made with `--microg`; the main one recommends it and works without it.
6. FFmpeg's source and our files that build it lie beside the packages.

**Done when** in containers of the four distributions: install, `doctor`, `setup`, install the test app, run it on the hidden desktop, remove.

## M10.3 Real computers
Status: open
Needs: M10.2
Model: Sonnet
Proof: -

**Goal** What containers cannot show: a real camera, speaker, touch screen, several screens, sleep, battery, an AMD chip.

**Files** `docs/real-hardware.md`

**Do** Write a list the owner can go through in 30 minutes per computer: what to press, what should happen, a place for yes or no. Everything with an account is the owner's to do. Then turn each "no" into a step with its cause.

**Done when** the list is filled in for at least one Intel and one AMD computer, on GNOME, KDE and one wlroots desktop.

## M10.4 The first release
Status: open
Needs: M10.1
Model: Sonnet
Proof: -

**Goal** Version 0.1.0, with honest notes.

**Files** `docs/release-notes/0.1.0.md`, `.github/workflows/release.yml`, `README.md`

**Do**
0. The first release does not wait for a real computer (M10.3): the owner releases once the tests pass on exactly the released version, marked as untested on real computers. M10.3 stays open for afterwards.
1. A tag builds the packages in CI from pinned sources, and signs a checksum list.
2. Notes: near the top, that it is an early preview, tested only in containers and never on a real computer, which leaves unproved the real camera, microphone and speakers, sleep, battery, touch screens and AMD and NVIDIA chips. Then what works, what does not (certified apps, protected films), which computers it was tried on, how to report a fault without private data. Known limits to name: an app may have 640 files open at once, in each of its processes.
3. An update notice: only when the person asks (`kite-droid doctor --updates`), never on its own.

**Watch out** Tag and publish only on the owner's word, each time.

**Done when** a clean Debian 13 machine installs the published package and runs the test app.
