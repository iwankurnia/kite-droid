# The plan

Written so that a smaller model (Claude Sonnet) can build kite-droid one step at a time, in a fresh session each time, without the conversation
that led here. [CLAUDE.md](../CLAUDE.md) says how a session goes; this page says what is built, in which order, and how to read a step.

## Milestones

| | Milestone | At the end | Needs |
|---|---|---|---|
| [M0](plan/M0-ground.md) | Ground | one command fetches, builds and tests everything in containers | |
| [M1](plan/M1-runtime.md) | Runtime | a real app starts and its first screen lands in a picture file | M0 |
| [M2](plan/M2-windows.md) | Windows | real apps in real windows, drawn by the graphics chip, with touch and typing | M1 |
| [M3](plan/M3-box.md) | Box and install | `kite-droid install app.apk`, then it starts from the desktop's menu, sealed off, with network | M2 |
| [M4](plan/M4-files.md) | Files and desktop | open, save, share, links, copy and paste | M3 |
| [M5](plan/M5-media.md) | Sound and video | music, films and games are heard and seen, decoded by the chip | M3 |
| [M6](plan/M6-senses.md) | Camera, microphone, screen | each asks by the app's name, and can be taken back | M4, M5 |
| [M7](plan/M7-life.md) | Life of an app | several apps, background work, notifications, battery | M4 |
| [M8](plan/M8-memory.md) | Lower memory | measured savings per step, towards 100 MB per app | M7 |
| [M9](plan/M9-android.md) | Getting Android | `kite-droid setup` fetches and checks it from Google; no package holds any of it | M3 |
| [M10](plan/M10-release.md) | Release | a package other people can install on four distributions | M6, M7, M9 |
| [M11](plan/M11-between-apps.md) | Between apps | apps call each other, microG, push, a store | M7 |
| [M12](plan/M12-arm.md) | ARM apps | apps with ARM code only | M7 |
| [M13](plan/M13-kiteos.md) | KiteOS | kite-droid is part of the desktop there | M10 |

```
M0 ─ M1 ─ M2 ─ M3 ─┬─ M4 ─┬─ M6 ──┐
                   │      └─ M7 ──┼─ M8
                   ├─ M5 ─── M6   ├─ M11, M12
                   └─ M9 ─────────┴─ M10 ─ M13
```

M4, M5 and M9 can go on at the same time in separate branches. M8 can start as soon as M7 stands; its first step (measuring) may run at any time after M3.

**How sure is each part?** M1, M2 (except sharing buffers), M4, M5 and M6 repeat something that worked in the proof. M3's sandbox, M7 and M9 are normal
work that has not been tried here. M8, M11 and part of M12 hold real unknowns, so they begin with a small experiment that decides whether to go on. The later the
milestone, the coarser its steps; **before starting M8 or later, spend one planning session with a stronger model** to check its steps against what was learnt.

## How to read a step

```
## M2.3 Title
Status: open            open | doing | done | dropped
Needs: M2.2             steps that must be done first
Model: Sonnet           who may do it, see below
Proof: Win.java         where the working original is

**Goal**       one or two sentences: what exists afterwards
**Read**       what to read first (besides DESIGN.md, which every session reads)
**Files**      what the step makes or changes; nothing else is touched
**Do**         the work, in order
**Watch out**  traps by number, and mistakes that are easy to make here
**Done when**  commands and what they must show
```

| Model | Meaning |
|---|---|
| `Sonnet` | go ahead |
| `Sonnet, then review` | go ahead, then have a stronger model review the diff before it is shown to the owner. Used where a mistake is a security hole or a rare crash |
| `Opus` | low-level or design work where guessing is expensive. Do not start it with a smaller model |

One step is meant to fit one session. If it turns out larger, finish a part that passes its checks, split the rest into `M2.3b` in the same file with the same headings, and say so in the hand-off.

## Rules for every step

1. **Tests come with the code.** The tests a step names go into the same change.
2. **The checks of earlier steps still pass.** Run `tools/kd test` in full at the end, not only the new test.
3. **Measure where the step says so** and write the number into the hand-off, with the command that gave it.
4. **An app that fails is information.** Write its name, the error and the likely cause into `tests/apps/known.toml`; do not add code for that one app.
5. **No app names in code.** A fix for one app that does not follow from how Android behaves is wrong.
