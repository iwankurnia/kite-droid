# Life of an app

When an app runs, rests and ends. The rules are in `host/kitedroid/life_rules.py`, a part without clock or timer; the helper carries them out
(M7.2). The times below are the defaults of `Times` there.

## What you will notice

**Closing a window** puts the app to rest. It stays in memory for half an hour without doing anything, so opening it again is instant and shows
what you left. After that it is ended, and the next start takes a moment longer but still opens where you were.

**Music goes on** when you close the player's window, with its controls in the desktop's media player. Pause it, and after a while the app
rests; the play button wakes it. A game or a video stops when you close its window. Behind other windows, sound always goes on.

**A messenger in the background** may go on for half an hour after you last used it (ten minutes on battery). Then it rests, and you are asked
once: "Let Messages keep running in the background?" Without a yes, new messages arrive when you open it.

**A window you cannot see** (covered, minimised, on another workspace) goes on for a minute, then rests, and is back in a blink when you look
at it. Downloads and uploads that the app announces as such are given half an hour.

**On battery** hidden apps rest after 30 seconds, in the desktop's power saving mode after 10. What you hear, a call, and apps you have allowed
go on as before.

**When memory is short**, resting apps are ended, those without a window and unused for longest first. Never the one you see or hear.

**Logging out** or shutting down gives every running app up to five seconds to save, all at the same time. Resting apps have saved already.

**While the computer sleeps** nothing runs and no time counts.

## The owner's choices

Decided on 2027-01-01, all four as recommended. Everything else here follows from these, from Android, or from keeping costs low.

1. **Does closing a window keep the app in memory for a while?** *Recommended: yes, 30 minutes.* It costs memory (29 MB for our small test app,
   about 82 MB for real ones, measured in M7.2, and more on the graphics chip) and no processor time. The other choice is to end it at once: lightest, but each
   opening is a start.
2. **May an app run on in the background only after your yes?** *Recommended: yes, asked once per app when its time is used up.* Android lets
   most such apps go on without asking. This is the largest difference from a phone, and the one that saves the most battery.
3. **Do windows you cannot see rest too?** *Recommended: yes, after a minute.* A phone does the same, sooner. What is lost: an app behind other
   windows that is busy without saying so (a chess engine, a page that loads) stands still until you look.
4. **Do allowed apps start by themselves when you log in?** *Recommended: yes, those and no others.* Otherwise a messenger is silent after each
   restart until you open it. M7.3 builds it.

## The states

| State | When | What the app may do | What you see |
|---|---|---|---|
| shown | its window can be seen | everything | the window |
| hidden | it has a window that cannot be seen | goes on, draws nothing | its place in the taskbar |
| background | no window, but a reason to run (next table), or up to 10 s to finish | goes on | a quiet notification, or media controls, if it lasts |
| saving | about to be frozen or ended | saves, 5 s at most | nothing |
| frozen | it has saved, or its 5 s are over | nothing; keeps its memory | its window or its place in the taskbar, if it has one |
| ended | see below | nothing; no process | the same: a window that is still there stays, and starts the app when you look |

| From | To | What brings it there |
|---|---|---|
| ended | shown | you open it |
| ended | background | an alarm, a message, planned work, or a press on its notification |
| shown | hidden, background | the window cannot be seen any more, or is closed |
| hidden | background | its window is closed |
| hidden, background, saving, frozen | shown | you look at it |
| hidden, background | saving | no reason to run is left, memory is short, or you stop it or log out |
| shown | saving | you stop it or log out, or its window closes while it makes a sound that no service explains |
| saving | hidden, background | a reason to run has come after all |
| saving | frozen | it said that it has saved, or 5 s are over |
| saving | ended | the same, where it is to be ended |
| frozen | hidden, background | something has come for it, or you allowed it to run in the background |
| frozen | ended | it has saved, and: 30 min without use and without a window, or memory is short, or you stop it |
| frozen | saving | the same, but it had not answered when it was frozen: it is asked once more |

## The reasons to go on running unseen

| Reason | Who knows it | How long |
|---|---|---|
| camera, microphone or screen in use | the desktop's side | as long as it lasts |
| sound | the desktop's side | as long as it lasts |
| a foreground service, and your yes for this app | the app, and you | as long as it has the service |
| woken by an alarm, a message or your press | the desktop's side | 30 s |
| woken for planned work | the desktop's side | 10 min |
| the desktop is in the middle of something for it: a question, a copy, a paste | the desktop's side | 10 min |
| a foreground service, without your yes | **only the app** | 30 min; on battery 10; in power saving 5 |
| nothing | | hidden 60 s, on battery 30, in power saving 10; closed 10 s |

**With its window closed**, camera, microphone and sound count only if the app has a foreground service too. That is Android's sign that an app
means to go on, and it tells a music player from a game.

The microphone is stricter than this table: an app that is not seen records silence unless its service is for the microphone and you let it run in the
background ([sound.md](sound.md)).

## The rules and their reasons

**An app's word alone buys only a fixed time.** A foreground service is a claim. An app that claims one for ever gets its 30 minutes, counted
while it lives on nothing but that claim, and is then frozen. Ending the service and starting it again brings no new time, nor does a claim
made while it is asked to save, nor an alarm. Only you give new time: by looking at the app, or by pressing its notification or a media key. An
app that was started by an alarm or for planned work has no such time at all. (Android 15 limits some kinds of services in a like manner, to six
hours a day.)

**What an app can still do:** play silence for ever. We see that it plays, not what. It is then in the desktop's list of players and in its
volume control, where you can see and stop it. Measuring the loudness of every app would cost battery for all.

**Your yes is not a licence to run.** An allowed app runs only while it has a foreground service, and is frozen like any other without one.

**30 minutes for a claim** is enough for an upload, and covers a paused podcast and gaps in a radio stream. 10 on battery: ten minutes of
network cost little, hours do not.

**60 seconds hidden, 10 closed.** On a computer people go back and forth between windows, so a hidden one waits longer than on a phone.
Closing is a clear sign; 10 seconds let it finish sending. They are the same on battery, as cutting that off would save nothing.

**30 minutes frozen, then ended.** Here light and quick pull apart. A frozen app costs memory but no battery; a start costs battery. So the
time is the same on mains and on battery, and short memory ends apps sooner. It counts from your last use, or from when the app last went on
for sound, a recording, or its service; being woken does not prolong it.

**A window is a promise.** An app whose window is still there is not ended after a time, only when memory is short, and then last.

**An app started for work is ended after it**, not kept: nobody is waiting to see it again. Several wakes in a row add up to 10 minutes at
most.

**Short memory ends one app at a time**, then looks again. First what is frozen, then what runs only on its own word. Never what is shown, heard
or recording, woken for something, in the middle of something with the desktop, or allowed by you. If that is not enough, the kernel decides.

## What is never lost

- Every app is **asked to save before it is frozen**, so ending a frozen one loses nothing. It has five seconds, on mains and on battery, and
  rests as soon as it says that it has finished. Files and databases it has written are on the disk anyway.
- One that does not answer is frozen all the same, and asked once more, for five seconds, before it is ended.
- **What can be lost:** what an app does not save when Android asks; what it did after a crash, a power cut or the kernel's own end for want of
  memory; and what an app that does not answer had not saved.
- If the computer falls asleep while an app is saving, the app has its five seconds anew afterwards.

## For those who build on it

**M7.2, the helper** (built: `keeper.py`, `daemon.py`, `freezer.py`, `pressure.py`, `start/States.java`)
- **Which desktops say that a window cannot be seen:** only those that send xdg-shell's `suspended`. The tests' desktop, sway 1.10, does not: there
  a covered window or one on another workspace goes on running, and only closing rests an app. KiteOS sends it (its Wayfire plug-in
  `kite-away`, by its source; not tried with us). Which others do was not checked.
- `kite-droid stop`, clearing data and uninstalling throw the saved state away, as Android's "Force stop" does. Logging out keeps it.
- Until M5 and M6.2 nobody says `sound` or `recording`.
- Start at login is one file in the desktop's autostart folder (`autostart.py`), which desktops read with systemd and
  without. It is there only while an app has the yes, and runs `kite-droid login`.
- A stopped `pasta` costs nothing, so it is stopped with its app's box and its connections are left to the other end.
- `CLAIM_SPENT` is the moment for the question about the background: once per app, kept like the other answers (`settings.py`).
- Saved state is thrown away at an update of the app, when its data is cleared, and when it crashes while being restored.
- Before logging out: systemd must leave the helper more than five seconds (`TimeoutStopSec`).
- The times are not yet in `settings.py`, which knows only on and off.

**Notifications (M7.4)** An app's notifications are shown only after the person's yes, asked at the first one from an app that has had a window; a
foreground service's follows the same yes. A press wakes the app (`PRESSED`), also a frozen or an ended one.

**What runs unseen is said.** A claim (a service, sound, a recording) with no window and no service notification of the app's own on the screen gets a
line of ours after the ten seconds of closing: "Running in the background", with "Stop". So an app without the permission cannot run unseen. The line
shows whether or not the app may notify, and goes with the claim, the window coming back or the box.

**Which notifications go.** With the box: a service's. Stopped by the person, removed, or the permission taken back: all. The helper ending: all, as a
press on them could reach nothing. Ended for memory or for being unused: the others stay, and what a press on one means travels with it (as much of
the intent as can be written down, at most 6,000 bytes; one that cannot be does nothing once the app has ended, though the app is started).

**Media keys (M7.4).** An app with an active session that offers something is a player of the desktop's (MPRIS), gone with its box. A key or the
player's buttons are the person's press (`PRESSED`): they thaw a frozen app and bring no window; `Raise` opens it. That a session says "playing" is the
app's claim and keeps nothing awake: only a foreground service does, and from M5 the sound.

**Alarms and jobs (M7.5, `schedule.py`).** They are Android's and need no yes of yours: a reminder rings for an app that may not run in the background,
and that changes none of the four choices. Such a wake is bounded like any other: 30 seconds for an alarm, 10 minutes at most for a job, no window,
then the app rests, or is ended where it was started for this. It gives the app no new time of its own.

- **How often** an app with nothing on the screen is woken: exact alarms a minute apart at least, everything else 15 minutes apart, as Android
  spaces them while a phone rests. Alarms that may wait ring with whatever wakes us first.
- **Exact alarms** are for clocks and calendars, and apps made for before Android 13 that ask; otherwise on your yes (the settings window, or
  `kite-droid settings exact_alarms on --app ID`), from the app's next start.
- **Jobs** wait for what they ask for (network, charger, your being away as logind says it). On a battery those of all apps run together, at most
  every 15 minutes; in power saving only for an app that is on the screen.
- `kite-droid stop`, clearing data and uninstalling forget an app's alarms and jobs, until you open it again.
- **While the helper does not run**, a timer of your own systemd starts it. **It cannot wake a sleeping computer** (that needs rights which your
  systemd does not have), so there is no such switch: what was due rings once when the computer wakes. Without systemd the helper stays while
  something is planned, and after a restart plans go on when the helper next starts.
- **After a restart** the plan holds, where Android would drop it. An app that may run in the background hears `BOOT_COMPLETED` and sets its
  alarms again: the same alarm replaces itself, so none rings twice. Jobs that did not ask to be kept are dropped.