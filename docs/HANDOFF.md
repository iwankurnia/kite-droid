# Hand-off

**Read this first. Keep it short: replace the state below, add one entry to the log.**

## State (2026-12-30)

- The proof is finished; its source is in `proof/`. The Android files, apps and containers it used were deleted. `proof/README.md` says how to rebuild it.
- The design and the plan are written. **No product code exists yet.**
- Next: `tools/plan.py next`, which is **M0.1**.

## Waiting for the owner

- **D1** renting a machine for a few hours to build Android: before M9. Development needs nothing: Google's ready-made build works
- **D14** the memory goal, 100 MB per app: before M8.2
- everything marked "Proposed" in [DECISIONS.md](DECISIONS.md): silence means the plan's choice stands

## Known gaps in what was proven

- the proof ran in a rootless Docker container; `bubblewrap` was never tried (M3.2)
- pictures went through a shared file; sharing graphics buffers with GTK 4 was never tried (M2.1)
- compiling against Android 17's real classes was never tried; the proof used an old set and home-made stubs. The jar was looked into: it holds the hidden classes the proof used (M0.4)
- on Google's build only three apps were tried, without sound, video, camera or web pages
- apps never talked to each other (M11)

## Log

- **2026-12-30** Repository made: proof imported, design and plan written (84 steps, lower memory included as M8). `tools/plan.py` and its tests are the only code.
- **2026-12-30** Repository published. Google's own ready-made Android 17 build found and tried: Fossify Notes, Fossify Gallery and AntennaPod run on it after four small changes (`proof/google-build.patch`). It replaces the community build for development.
