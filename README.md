# kite-droid

Android 17 apps as ordinary Linux programs: no emulator, no virtual machine, no kernel module and no root.

Each Android app runs in its own sandboxed process with Android's own runtime (ART) and framework. Small stand-ins
replace Android's system services, and the computer's own graphics driver, PipeWire and desktop portals do the rest. Every
app gets a normal window. A translator is only needed for apps that contain ARM code and nothing else.

> **State: planning.** There is no program to install yet. A working proof is in [`proof/`](proof/README.md); the
> product will be built from it step by step, following [the plan](docs/PLAN.md).

## What the proof showed (December 2026)

- 17 real apps open their first screen, 0.1 to 0.3 seconds after the runtime is ready (WhatsApp 0.6)
- graphics chip, typing, touch, dialogs, network, web pages, sound, 1080p60 video, files, camera and screen sharing work
- about 158 MB per app with six real apps open together, and no processor use while nothing moves
- everything ran in a container with made-up files, camera and screens; nothing was tried after signing in to an account

All figures, and how they were taken: [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md).

## Where it is meant to run

Any current Linux desktop with an x86-64 processor and an Intel or AMD graphics chip, on Wayland or X11. KiteOS is one
host among others: nothing here may need it. Closer KiteOS integration comes last, as a separate back end
([M13](docs/plan/M13-kiteos.md)).

## Packages

`tools/kd package` makes them in `build/packages/` after `tools/kd build`; none is published yet.

| For | Install |
|---|---|
| Debian 13, Ubuntu 24.04 and later | `sudo apt install ./kite-droid_VERSION_amd64.deb ./kite-droid-microg_MICROG_all.deb` |
| Fedora | `sudo dnf install ./kite-droid-VERSION-1.x86_64.rpm ./kite-droid-microg-MICROG-1.noarch.rpm` |
| Arch | `makepkg -si` with each built `PKGBUILD` and its archive, `kite-droid` first |
| others | unpack the archive and run `./install.sh` (to `~/.local`, without root) |

The second file, `kite-droid-microg`, is microG for apps that need Google's libraries; it has a version of its own.
Name both files, because nothing fetches the second by itself, or leave it out (`./install.sh --without-microg` for
the archive): kite-droid works without it. It is not made yet ([M11.3](docs/plan/M11-between-apps.md)).

Then `kite-droid doctor` and `kite-droid setup`. Removing a package keeps your apps, their data and Android.

## Android comes from Google

kite-droid does not contain Android and is not made by Google. `kite-droid setup` fetches Google's own build onto your
computer, after telling you what it is and asking. Its terms are between you and Google
(<https://policies.google.com/terms>); they are not kite-droid's to give.

## What it will not do

- run apps that insist on a certified device (most banking apps) or play protected films (Netflix and similar); it will never pretend to be certified
- ship Google's apps, Google's system images or closed ARM translators

## Documents

| Read | For |
|---|---|
| [docs/HANDOFF.md](docs/HANDOFF.md) | where the work stands and what is next |
| [docs/DESIGN.md](docs/DESIGN.md) | the parts and how they fit together |
| [docs/PLAN.md](docs/PLAN.md) | milestones, steps and how to work through them |
| [docs/PROTOCOL.md](docs/PROTOCOL.md) | what an app's box and the desktop side say to each other |
| [docs/TRAPS.md](docs/TRAPS.md) | faults already met once, by number |
| [docs/SERVICES.md](docs/SERVICES.md) | what the stand-ins for Android's services must answer |
| [docs/DECISIONS.md](docs/DECISIONS.md) | what is decided, and what waits for the owner |
| [docs/MEASUREMENTS.md](docs/MEASUREMENTS.md) | the proof's figures, which later work is compared with |

## Licence

MIT for the code in this repository ([LICENSE](LICENSE)). Android's own parts keep their licences (mostly Apache-2.0) and
are not in this repository.
What a package holds besides our code: [packaging/NOTICE](packaging/NOTICE).
