# kite-droid: notes for Claude Code

Android 17 apps as ordinary, sandboxed Linux processes. No emulator, no binder driver, no root. Standalone on any Linux
desktop; KiteOS is one host among others.

## How a session goes

1. Read [docs/HANDOFF.md](docs/HANDOFF.md), then run `tools/plan.py next`. It names the next open step.
2. Read that step in `docs/plan/`, everything it lists under **Read**, and the numbered traps it names in [docs/TRAPS.md](docs/TRAPS.md).
3. Do **that one step**. No other step, no tidying of code the step does not touch.
4. Run every command under **Done when** and look at the output. A step is done when they pass, not when the code looks right.
5. Update: the step's `Status:` line, `docs/HANDOFF.md` (what changed, what was measured, what surprised you), and TRAPS or SERVICES if you learned something new.
6. **Stop and show the owner the uncommitted diff.** Commit only when the owner says so, push only when the owner says so.

If a step carries `Model: Opus`, do not start it with a smaller model: say so and stop.

**When stuck:** after two different attempts at the same fault, stop. Write what you saw (the exact error, what you tried)
into the hand-off and tell the owner. Do not widen the step, weaken a test, catch and ignore an error, or replace a
real check with a fixed answer to make it pass.

## Rules that are never bent

- **Commit gate:** no `git commit` before the owner has seen the diff and said to commit. One-line fixes too.
- **British English** in prose, comments, messages and UI text. Code identifiers keep the usual American spelling.
- **Standalone first:** nothing outside `host/kitedroid/backends/kiteos.py` may mention or need KiteOS.
- **The app is not trusted.** It never gets a path outside its own folder, the session bus, the display socket or PipeWire's own socket.
  Checks sit on the desktop side; a check inside the app's process is a courtesy, not protection.
- **No closed parts:** no image with Google's own apps, no Play services, Widevine, libhoudini or ndk_translation, not even for a test. Google's plain Android images are for building and testing only (D1).
- **No false identity:** never imitate a certified device, a real phone model or an integrity result.
- **Never sign in, create accounts or accept terms** while testing. Tests use a made-up camera, microphone, screen and files,
  and a silent speaker. Nothing opens on the owner's desktop unless the owner asks for it.
- **Builds and tests run in containers** without root (`docker` or `podman`). Install nothing on the computer itself.
- **Google's ready-made Android build** (see D1) is for development only, and so is the proof's community image. Neither may end up in anything released, nor in this repository.
- **Battery first:** wait for events, never poll. Nothing always-on without saying what it costs, measured.
- Downloads are pinned by checksum in `platform/pins.toml`. A changed checksum stops the build; never update one just to get past it.

## About `proof/`

It is the working proof everything here is built from: **a reference for how something works, not a style to copy.** Its code is
dense, uses one flat package and takes shortcuts. When a step says "Proof: Win.java", understand what it does and why, then
write it anew: small classes, real names, one job each, with a test. Never edit `proof/`; never import from it.

When the proof and Android's source disagree, look at the source for the pinned version: `https://android.googlesource.com/platform/...`, tag `android-17.0.0_r2`.

## Style

- Java 17 source, package `org.kitedroid.*`; compiled against Android 17's real classes, so use them directly. Reflection only
  for private members, through `Hidden` (step M1.1), never by hand.
- C: C11, `-Wall -Wextra -Werror`, one header per module, no global state without a comment saying which thread owns it.
- Python 3.11 or later, standard library plus PyGObject, type hints, `ruff` clean.
- A comment says *why*. Where code works around a trap, name it: `// T14: Mesa loses drawing on a second pbuffer`.
- Errors say what was attempted and what to do. No silent `catch`.

## Commands

`kd run --class CLASS` works since M1.2 and `kd run APP.apk` since M1.5; the others work since M0.

```bash
tools/plan.py next            # the next open step
tools/plan.py list            # every step and its state
tools/plan.py check           # is the plan itself in order?
tools/kd fetch                # download and check the pinned parts
tools/kd build                # build everything in containers
tools/kd test [NAME]          # run the checks
tools/kd run APP.apk          # start an app inside Android; --until application or screen ends there
tools/kd run APP.apk --picture OUT.png   # draw its first screen into a file
tools/kd test apps            # ten real apps (tests/apps/fetch.py gets them)
tools/kd test distros         # the bridge with other systems' Mesa (builds four images)
tools/kd run --class CLASS    # start a class of ours inside Android
tools/kd clean                # remove everything that was downloaded or built
```
