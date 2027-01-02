# M7: Life of an app

Several apps at once, work in the background, notifications, and a battery that lasts.

## M7.1 States and rules
Status: done
Needs: M3.5
Model: Opus
Proof: Manager.java

**Goal** A written and tested set of rules for when an app is shown, in the background, frozen or ended.

**Read** Android's documentation on process states, background limits and foreground services; PROTOCOL.md "Life of an app"

**Files** `docs/life.md`, `host/kitedroid/life_rules.py`, `tests/unit/test_life_rules.py`

**Do**
1. `docs/life.md`: a table of states, with what brings an app from one to the next, and what the person sees. Start from this:

   | State | When | What it may do |
   |---|---|---|
   | shown | its window is visible | everything |
   | hidden | covered, minimised or on another workspace | goes on, draws nothing |
   | background | window closed, but a foreground service, sound or a call is active | goes on, a notification says so |
   | frozen | window closed or hidden for 30 s, nothing active | nothing; keeps its memory |
   | ended | frozen for long, or memory is short | nothing; starts again quickly with its saved state |

2. `life_rules.py` is pure: events and time in, state changes out. No timers inside it.
3. Every rule has a reason and a test. Times are settings, with different values for battery saving.

**Done when** the owner has read `docs/life.md` and said yes; tests cover each transition.

## M7.2 Freezing and ending
Status: done
Needs: M7.1
Model: Sonnet, then review
Proof: binder_shim.c (`trim`), Stage.java (`trim`)

**Goal** The helper carries out the rules.

**Files** `host/kitedroid/life.py`, `host/kitedroid/pressure.py`, `runtime/java/org/kitedroid/start/States.java`, `runtime/native/trim.c`, `tests/desk/test_life.py`

**Do**
1. Tell the app (`onPause`, `onStop`, `onTrimMemory`), let it save, let go of unchanged file pages, then freeze with the scope's cgroup (`systemctl --user freeze`, or `cgroup.freeze`); without systemd, stop its processes with a signal.
2. Thaw on a press, a notification, an alarm or a message for it.
3. Memory pressure (`/proc/pressure/memory` or systemd's own notice): end frozen apps, the least recently used first.
4. Saved state goes to disk before an app is ended (`onSaveInstanceState`), and comes back at the next start.
5. The PipeWire streams and network connections of a frozen app are closed first, or left if they cost nothing; measure and decide.

**Watch out** An app must not be frozen while it holds something others wait for (an open question, a file being written, the clipboard).

**Done when** ten apps open, nine hidden: under 0.3 % of a core for all together; a frozen app is back on the screen in under 100 ms; ended and started again, the test app shows the same screen and text.

## M7.3 Services, broadcasts and several processes
Status: done
Needs: M7.2, M3.7
Model: Sonnet, then review
Proof: Manager.java (services, broadcasts, `sendIntentSender`)

**Goal** Services, bound services, broadcasts and `android:process` work inside one app.

**Read** Android's "Services overview"; M3.7's `ChildProcess`

**Files** `runtime/java/org/kitedroid/services/ServiceRunner.java`, `Broadcasts.java`, `PendingIntents.java`, `start/ChildProcess.java`, `tests/runtime/java/ServiceTest.java`

**Do**
1. Started and bound services with Android's order of calls, restarts (`START_STICKY`), foreground types (T37).
2. Broadcasts: registered and from the manifest, ordered ones with results, sticky battery and connection state from the desktop.
3. Pending intents, with the rules for changing them (`FLAG_IMMUTABLE`), equality and one-shot.
4. Parts of an app with their own process run in a second process **in the same box**. Calls between them need real transport: use the experiment of M11.1 if it exists; until then put them into one process, and log that.
5. The question "Let Messages keep running in the background?", once per app, when its time on its own word is used up (`Why.CLAIM_SPENT`); a switch for it in the settings window and `kite-droid settings`.
6. At login the apps that have that yes are started without a window, one after the other, and no others; taking the yes back ends that. Nothing of ours starts at login while no app has it.

**Done when** the test app's service cases match a table written from Android's documentation; AntennaPod keeps playing after its window is closed; KeePassDX makes a vault in Documents and opens it again after a restart.

## M7.4 Notifications
Status: done
Needs: M7.3
Model: Sonnet
Proof: Notes.java

**Goal** An app's notifications are the desktop's notifications, with pictures, buttons and replies.

**Files** `runtime/java/org/kitedroid/services/NotificationHandler.java`, `host/kitedroid/notifications.py`, `tests/desk/test_notifications.py`

**Do**
1. Title, text, icon, picture, up to three buttons, progress, replacing and removing; groups with a summary; silent channels.
2. Direct reply where the desktop supports `inline-reply`; otherwise the button opens the app.
3. A foreground service's notification shows quietly and stays as long as the service runs.
4. Pressing one starts or thaws the app, then sends its pending intent.
5. Android 13's permission: ask at the first notification. A switch per app and per channel in the app's settings.
6. Media sessions become MPRIS players, so media keys and the lock screen control them.

**Watch out** Text comes from the app: escape markup. Limit to 10 a second per app.

**Done when** desk tests with a made-up notification service check text, buttons, progress, a press on a frozen app and on an ended app; AntennaPod is controlled by `playerctl`.

**Proved (2027-01-02)** AntennaPod plays a made-up episode of a local folder: "Playing" on a private bus, the position goes on, Pause and Play work,
and it plays on, not frozen, with its window closed (`tests/desk/test_real_media.py`). The bus was pressed by a program of ours: `playerctl` itself
and a real desktop's media keys are not tried.

## M7.5 Alarms and scheduled work
Status: done
Needs: M7.2
Model: Sonnet, then review
Proof: Manager.java (`alarm`)

**Goal** Reminders ring on time, also when the app is closed; background work runs when it costs least.

**Read** Android's `AlarmManager`, `JobScheduler`; `systemd.timer`

**Files** `runtime/java/org/kitedroid/services/AlarmHandler.java`, `JobHandler.java`, `host/kitedroid/schedule.py`, `tests/unit/test_schedule.py`, `tests/desk/test_alarm.py`

**Do**
1. The list lives on the desktop side, on disk, and holds after a restart of the computer. One timer for all apps, for the nearest time.
2. Exact alarms at their time (does the computer wake up? only as a setting, off at first). Inexact ones together with others.
3. Jobs: need network, need charging, idle, periodic (15 minutes at least), with back-off. On battery they wait for each other and run together, at most every 15 minutes; in battery saving, only when the app is open.
4. An app that is started for work gets no window, 10 minutes at most, then it is ended.
5. `kite-droidd` need not run for this: a systemd user timer starts it; without systemd it stays only while something is planned.

**Done when** an alarm of the test app fires within 1 s with the app ended and the helper stopped; five apps with jobs every 15 minutes cause one wake-up, not five.

**Measured (2027-01-02)** An exact alarm rang 26 ms late with the app ended and the helper stopped, started by a stand-in for systemd's timer.
Five copies of one app with a job every quarter of an hour, on a battery and with quarter hours run as quarter minutes, were woken together twice
in a row. Point 2's setting to wake the computer is left out: `WakeSystem=` needs rights that a person's systemd does not have.

## M7.6 A whole day
Status: open (run once: counts are flat, memory needs the hour again with swapped memory counted)
Needs: M7.3, M7.4, M7.5
Model: Sonnet
Proof: scripts/cost.sh, scripts/cost.py

**Goal** Know what kite-droid costs over hours, and that nothing grows.

**Files** `tests/long/day.py`, `docs/MEASUREMENTS.md` (new section)

**Do**
1. Six apps for one hour, in the container: opened, used by the made-up person now and then, hidden, closed, opened.
2. Every minute: memory, open files, threads, processor time, wake-ups, sockets, size on disk.
3. The table and the slope per hour go into MEASUREMENTS.md, next to the proof's figures.
4. Write down for the owner what only a real laptop can tell: battery drain with six apps in the background for two hours, against none.

**Done when** nothing grows by more than 1 % in the last half hour, or the step that must fix it is written down.
