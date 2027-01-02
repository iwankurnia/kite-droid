# M13: KiteOS

On KiteOS, Android apps feel like part of the desktop. All of it sits in one back end and one KiteOS package: kite-droid itself stays the same everywhere. The KiteOS package is built and released in this repository
and reaches the desktop only through KiteOS's add-on interface (the owner, 2027-01-02). What concerns other programs too is work in the **kite-os** repository, under its own rules (`CLAUDE.md`, `docs/HANDOFF.md`).

## M13.1 The back end
Status: open
Needs: M10.4
Model: Sonnet, then review
Proof: scripts/door.py (`window`, `do_permission`, `do_screen`)

**Goal** Questions appear as KiteOS's own cards, and answers live where KiteOS's Settings can show them.

**Files** (kite-droid) `host/kitedroid/backends/kiteos.py`, `tests/desk/test_kiteos.py`

**Do**
1. Chosen when the KiteOS portal back end is on the bus, not by the distribution's name.
2. Permission questions through the back end's `org.freedesktop.impl.portal.Access`, the answer in the desktop's permission store (table `devices`).
3. File windows asked from the GTK back end in the app's name. It also tells whether the person ticked "read-only" (T28).
4. Power: `org.kiteos.Power1` for keeping the screen on; its power modes (`saving`, `balanced`, `ac`, `full`) select M7's times.

**Done when** the desk tests of M4 and M6 pass with both back ends.

## M13.2 The package
Status: open
Needs: M13.1, KiteOS's add-on interface and its list of apps (kite-os, `docs/APPS-PLAN.md`, parts 1 to 3)
Model: Sonnet
Proof: -

**Goal** "Android apps" is an entry in the App Centre: one press installs it, one removes it, and a new version comes without a KiteOS release.

**Files** `packaging/kiteos/`, `packaging/package.py`, `.github/workflows/`, `tests/package/`

**Do**
1. The owner decided on 2027-01-02 that KiteOS's extras live in repositories of their own, and that kite-droid follows. So the KiteOS package is built, tested and released **here**, with the workflow that `kite-apps` shares, and stands in that list. Nothing named after kite-droid goes into kite-os.
2. It is M10's `.deb` with the add-on folder `/usr/lib/kite/addons/kite-droid/`, or a small package beside it that depends on it: whichever lets other systems install the first without KiteOS's parts.
3. Its `Depends` names the interface with the least version it uses (`kite-addons-1 (>= 1.N)`, `kite-ui-1` if it uses the window toolkit). Never the newest by habit: this decides which computers get it.
4. None of Android's files are in it: `kite-droid setup` (M9.2) fetches them from Google, with the size shown and the question asked first.

**Watch out** An earlier Android extra (Waydroid) was taken out of KiteOS for its memory use. It is not in the standard installation, and nothing of ours starts before the first app is opened: the add-on has no part that runs with the desktop.

**Done when** installing, updating alone, updating with KiteOS, and removing pass in KiteOS's own test rig.

## M13.3 Part of the desktop
Status: open
Needs: M13.2
Model: Sonnet
Proof: -

**Goal** Android apps look and behave like the others in Start, the taskbar, Task view, Task Manager and Settings.

**Files** `packaging/kiteos/addon/`, `host/kitedroid/window.py`; (kite-os) only what helps every program, and does not name us

**Do** What a desktop file, a cgroup's name or the bus can say needs no add-on, and is done that way first:

1. Icons in KiteOS's shape, badges from notifications, window previews: through the desktop file and the notification's `desktop-entry`.
2. Task Manager: one row per app with its memory and processor time. Our helper owns every app's window, so Task Manager cannot go by the window's process. Each box's scope is to be named after its desktop file, as the freedesktop.org rule has it (`app-ID-NUMBER.scope`, today `kite-droid-NUMBER`), and Task Manager is to put a window with that app id and that scope together, for every program. "End task" ends the box, never the helper.
3. `.apk` files: our desktop file takes their kind, so Files opens them with us.
4. Removing an app from Start, and the room that Android apps take in Settings > Storage: through the interface.
5. A phone app and an Android app of the same name are told apart ("on your phone"): a general rule of Start for two entries with one name.
6. The title bar follows the app's colour, as KiteOS's own windows do.

**Done when** pictures of each are taken with KiteOS's picture tool and the owner has seen them.

## M13.4 Signs and stopping
Status: open
Needs: M13.2
Model: Sonnet
Proof: scripts/door.py (`stop_all`)

**Goal** KiteOS's signs for camera, microphone and screen sharing name the Android app and can stop it.

**Files** `host/kitedroid/bus.py`, `packaging/kiteos/addon/`; (kite-os) `packages/kite-shell/usr/lib/kite/shell/kiteshell/screenshare.py`, `privacy.py`, only for what every program gains

**Do**
1. A small bus name, `org.kitedroid.Control1`: list of running apps, what each uses now, `StopSharing`, `Stop`. Only our add-on calls it.
2. The names come from our streams themselves (`application.name`, the app's id), which KiteOS's signs read for every program.
3. "Stop sharing" on the red sign is KiteOS's own, for every program, and was made in M13.5.

**Done when** the desk test stops a share from the sign, and the app is told.

## M13.5 The findings in KiteOS itself
Status: done (kite-os, branch `wip/kite-droid-findings`, not released; 2 and 5 are limits of the portals and stay)
Needs: -
Model: Sonnet, then review
Proof: -

**Goal** Five things the proof found in KiteOS are fixed there, because they concern other programs too.

**Files** (kite-os) `packages/kite-shell/`

**Do** Each is a separate small change with a test:
1. The camera portal knows no name for programs outside a sandbox: one yes or no counts for all of them, and "no" is stored when a program closes during the question.
2. The general file portal does not pass on "read-only".
3. With one screen, `kite-share-picker` says yes without a window: right for a browser that has asked already, wrong for any other program.
4. The sharing sign has no "Stop" button (M13.4).
5. `max_fps=30` for screen sharing had no effect in the proof's test desktop (60 a second came): measure on the real desktop first.

**Done when** each has a test that failed before and passes now.
