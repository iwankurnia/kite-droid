# Hand-off

**Read this first. Keep it short: replace the state below, add one entry to the log.**

## State (2026-12-30)

- The proof is finished; its source is in `proof/`. The Android files, apps and containers it used were deleted. `proof/README.md` says how to rebuild it.
- The design and the plan are written. **No product code exists yet**; `tools/kd` (M0.1) builds and tests in a container, and checks style and our own rules (M0.2).
- Next: `tools/plan.py next`, which is **M0.3**.
- A test that needs Android's files is marked `needs_android`, one that needs the graphics chip `needs_gpu` (`tests/conftest.py`). `ruff`'s rules are the pinned version's own defaults.

## Waiting for the owner

- **D1** renting a machine for a few hours to build Android: before M9. Development needs nothing: Google's ready-made build works
- **D14** the memory goal, 100 MB per app: before M8.2
- everything marked "Proposed" in [DECISIONS.md](DECISIONS.md): silence means the plan's choice stands

## Known gaps in what was proven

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
