# M8: Lower memory

**From:** six real apps together 948 MB, 158 MB each. **Goal (proposed):** six apps at most 600 MB, 100 MB each, without slower starts. It is a goal, not a promise: M8.1 says whether
it can be reached, and the owner then keeps or changes it.

## Where the memory is, as far as the proof knows

| Area | Known | Idea | Step |
|---|---|---|---|
| Runtime, framework data and tables, once per app | small app: 30 MB own, of 62 | one shared parent: load once, share until changed | M8.3 |
| Boot image | 25.6 MB in one small app, 7.8 own | shared parent; a smaller image | M8.3, M8.7 |
| Android's and Mesa's libraries | 16 MB (processor) to 47–117 MB (chip) in one app, 5–9 own | shared parent; the desktop's own files, so that its programs share them | M8.3, M8.4 |
| Java heap | 6 to 22 MB own | tighter growth, compact when hidden | M8.2 |
| Native heap | the rest of 17 to 95 MB "unnamed" own memory | give back unused pages, one arena | M8.2 |
| Window pictures | **never counted**: 3 buffers of 1920 × 1080 are 25 MB | one while still, none while hidden | M8.5 |
| Frozen apps | keep all their own memory | compress it into swap | M8.6 |
| Web pages | 471 MB, 142 own | one drawing process fewer, ended when hidden | M8.8 |

"Known" comes from single runs of different apps: good for choosing where to look, not for promises. **Nothing in the "Idea" column has been measured.** The most a shared parent can save
is the part of those 30 MB that is the same in every app; for six apps, surely less than 150 MB.

## Rules for this milestone

1. **One change, one measurement.** `tools/kd measure six` before and after, three runs each, middle value. Both numbers and the difference go into `docs/MEASUREMENTS.md`.
2. A change stays only if it saves **5 MB per app or more** (or 20 MB once), does not make a start more than 20 ms slower, and costs no processor time while idle. Otherwise take it out again and write
   down that it did not help, so that nobody tries it twice.
3. What counts is *own* memory plus the app's part of shared memory plus graphics buffers, in three situations: shown, hidden, frozen.
4. Letting go of memory that is needed again a second later is not a saving: measure the time to come back as well.
5. Safety is not traded for memory. Page merging (KSM) is ruled out: it costs processor time and lets apps find out what others hold in memory.

## M8.1 Measuring properly
Status: open
Needs: M3.5
Model: Sonnet, then review
Proof: scripts/mem.py, scripts/anon.py, scripts/cost.py, scripts/many.sh

**Goal** One command gives a table that later steps can trust, with nothing left out.

**Read** The kernel's documentation of `/proc/PID/smaps_rollup`, `memory.stat` of cgroups, and `drm-*` lines in `/proc/PID/fdinfo`

**Files** `tools/measure.py`, `tools/kd` (`measure one APP`, `measure six`), `tests/unit/test_measure.py`, `docs/MEASUREMENTS.md`

**Do**
1. Per app: PSS, own, swap; by group: Java heap, native heap (Scudo names its areas), runtime tables, boot image, Android's libraries, the desktop's libraries, fonts, code files, stacks, the rest. "Unnamed" above 2 MB is a fault of the tool: turn on naming (`PR_SET_VMA_ANON_NAME`), or find out what it is.
2. **Graphics memory** from `fdinfo` (`drm-resident-*`, `drm-shared-*`): the proof left it out. Each buffer counts once, though app, helper and desktop all hold it.
3. The helper `kite-droidd`, and what the desktop itself grows by.
4. Six fixed apps (Fossify Notes, NewPipe, KeePassDX, AntennaPod, Organic Maps, Markor: no accounts needed, unlike the proof's set), in fixed windows, shown, hidden and frozen; the page cache in the same state each time.
5. Run the proof's set of open-source apps too, so that old and new figures can be put side by side.
6. From the table: how much is the same in all six apps? Compare own pages by content (hash of each page, read through `/proc/PID/mem` from the helper's side). That is the upper limit of what M8.3 can save.

**Watch out** T43. Reading `smaps` wakes nothing but takes time: never while measuring processor time.

**Done when** two runs of `kd measure six` differ by under 3 %; groups add up to the total within 2 %; the table and the page comparison are in MEASUREMENTS.md, with a word on whether 100 MB per app is realistic. **Show it to the owner before M8.2.**

## M8.2 Cheap settings
Status: open
Needs: M8.1, M7.2
Model: Sonnet
Proof: scripts/props.py, binder_shim.c (`trim`, `mallopt`), Stage.java

**Goal** Try the known switches one by one, and keep those that help.

**Files** `platform/props.toml`, `platform/start.sh`, `runtime/java/org/kitedroid/start/States.java`, `runtime/native/trim.c`

**Do** One at a time, by the rules above:
1. Java heap: `dalvik.vm.heapstartsize`, `heapminfree`, `heapmaxfree`, `heaptargetutilization`; the limit as on a phone with 4 GB. Watch how often it is cleaned.
2. Collect and compact when the window is hidden (`VMRuntime` calls Android itself makes for hidden apps), then give empty pages back.
3. Native heap: `mallopt(M_DECAY_TIME, 0)`, purge when hidden.
4. Large pages off for the app: done in M1.2 (`runtime/native/memory.c`), 9 MB saved. Left to try: set before `exec`, which may save 2 MB more (T58).
5. Runtime compiler: smaller cache, or none for apps prepared at install (`verify` against `speed-profile`: compare memory and processor time of both).
6. glibc's side: one arena (the proof had this), a smaller stack for partner threads, Mesa's shader cache on disk and not in memory.
7. Caches of Android's renderer: `trimMemory` when hidden, sizes that fit the window and not a phone's screen.

**Done when** every switch has a line in MEASUREMENTS.md: kept or not, and what it saved.

## M8.3 Experiment: one shared parent
Status: open
Needs: M8.1
Model: Opus
Proof: App.java (`run`), Services.java

**Goal** Know what a shared parent really saves, and whether it can be done without weakening the box. A phone does this: a parent process (Zygote) starts the runtime and loads what all apps need; each app is a copy of it,
and shares all pages neither side changes.

**Read** Android's `ZygoteInit.java` and `com_android_internal_os_Zygote.cpp`; M3.2's `docs/security.md`; `docs/bridge.md`

**Files** `experiments/parent/`, then `docs/parent.md`

**Do**
1. The parent does the stages of `AppStart` that do not know the app (`prepare()`, kept apart since M1.5): runtime, stand-in services, framework classes, fonts, resources. Then it copies itself on request, and the copy does `bind()`.
2. Measure for six apps: total, start time, and which pages stop being shared, and why. Android moves changed objects together before the first copy (`-Xzygote` and its heap): use that.
3. The hard part is the box. Two ways to compare:
   - **a** the parent lives in an outer box that already has every shared folder; the copy makes its own spaces (users, files, processes, network), hides the rest, and drops every right **before** it touches the app's code
   - **b** the parent stays outside, and the copy enters a box that `bwrap` has prepared (`setns`)
4. Only one thread may exist when copying: stop the runtime's helper threads as Android does. **The bridge to the desktop's C library may start only after the copy**, since its threads would be missing there.
5. All copies share one memory layout, so an app that learns its own addresses knows those of others. Phones accept that; write it into `docs/security.md` for the owner to decide.
6. The one wake-up every 30 s with a screen open: Android's tracing thread (`TracingMuxer`) looks for a service that is not there. Find what starts it and leave that out (M1.6).

**Watch out** Nothing the parent has open may reach an app: check every open file in the copy. The parent never reads a package or anything else from an app.

**Done when** `docs/parent.md` has savings per app, start time, both ways compared, and a recommendation. **Go on only with 20 MB or more per app; the owner decides.**

## M8.4 Building the shared parent
Status: open
Needs: M8.3
Model: Opus
Proof: -

**Goal** All apps start from the shared parent, with the same protection as before.

**Files** `runtime/java/org/kitedroid/start/Parent.java`, `runtime/native/parent.c`, `host/kitedroid/parent.py`, `host/kitedroid/box.py`, `docs/security.md`

**Do**
1. The parent starts with the first app and ends a minute after the last one: no cost when no app is open.
2. The old way (a fresh start) stays as a setting and as the way back when the parent fails.
3. Choose what to load by measuring: a class loaded before that no app uses costs memory too. Use a list made from what at least three of ten apps load.
4. `test_box_escape.py` runs for both ways of starting, plus: no foreign open file, no right left over, the parent cannot be reached from an app.
5. A new version of Android's parts or a changed setting (language, density) replaces the parent; running apps keep the old one.

**Done when** all tests pass both ways; the saving of M8.3 is confirmed by `kd measure six`; a stronger model has reviewed the diff.

## M8.5 Pictures of windows
Status: open
Needs: M8.1, M7.2
Model: Sonnet, then review
Proof: -

**Goal** A window that stands still or is hidden does not hold pictures it does not need.

**Files** `runtime/native/buffers.c`, `runtime/java/org/kitedroid/window/Presenter.java`, `host/kitedroid/layers.py`, `tests/desk/test_buffers.py`

**Do**
1. Still for 2 seconds: keep the shown buffer, free the other two. Hidden: the desktop side keeps a small copy for previews, the app frees all.
2. Make them again at the next picture, without a flash of white; measure how long that takes (it must fit into one frame).
3. Closed dialogs and menus free theirs at once.
4. Android's own caches of pictures of lists (hardware layers) go when hidden.

**Done when** a hidden app holds under 1 MB of graphics memory; opening it again shows its first picture within 50 ms; scrolling after a pause drops no picture.

## M8.6 Frozen apps
Status: open
Needs: M8.1, M7.2
Model: Sonnet, then review
Proof: -

**Goal** A frozen app's memory is compressed, when the computer has compressed swap.

**Read** The kernel's documentation of `memory.reclaim` (cgroup v2, kernel 5.19 or later)

**Files** `host/kitedroid/pressure.py`, `host/kitedroid/doctor.py`, `tests/unit/test_reclaim.py`

**Do**
1. Five minutes after freezing, or at once when memory is short: ask the kernel to move that app's memory out (`memory.reclaim` in its own cgroup).
2. Only with zram or zswap. **Never onto a plain disk or flash memory:** it wears out, and coming back is slow. `doctor` says what is there. We never set up swap ourselves.
3. Measure: size before and after, processor time for compressing, time until the app is shown again.
4. If showing it again takes over 300 ms: warm it when its icon is hovered over or pressed.

**Watch out** Passwords may be in that memory. Compressed swap in memory is as safe as memory; swap on disk is not. An app that asked for `FLAG_SECURE` or is a password manager stays out of it.

**Done when** six frozen apps take under half of their former memory on a test computer with zram, and come back in under 300 ms.

## M8.7 A smaller Android
Status: open
Needs: M8.1, M9.3
Model: Opus
Proof: scripts/bootimg.sh, scripts/bcp.py

**Goal** Parts no app needs are not loaded.

**Files** `platform/prepare.py`, `platform/files.toml`, `platform/aosp/`

**Do**
1. The boot image: profiles made from our ten apps instead of a phone's; a layout that puts what is written to together, so that fewer pages become own ones.
2. Boot class path without modules that make no sense here (telephone, Wi-Fi control, Bluetooth, NFC, car). Apps may still look for their classes: `ApiCheck` and the ten apps decide, class by class.
3. Native libraries with packed relocations, and laid out so that all apps use them at the same address (it makes relocated pages the same, and is only worth it with M8.4).
4. Fonts: load when first used, share the files' pages.

**Done when** each has its line in MEASUREMENTS.md; all app tests still pass.

## M8.8 Web pages
Status: open
Needs: M8.1, M3.7
Model: Sonnet, then review
Proof: Web.java

**Goal** A web page inside an app costs less than 250 MB (471 in the proof).

**Files** `runtime/java/org/kitedroid/services/WebViewHandler.java`, `host/kitedroid/children.py`

**Do**
1. Measure first: which of Chromium's processes and caches take how much, with one page and with none.
2. Chromium's own settings for computers with little memory; the size of its caches; no spare drawing process kept ready.
3. End the drawing process when the page has been hidden for a minute, and load the page again when it is shown. Android allows that, and Chromium handles it. Not while sound plays or a form has been filled in.
4. The library's relocated data shared between apps, as Android does with its "relro" file.

**Done when** the test page and Wikipedia's main page (saved copy) are measured before and after; an app with a hidden page is under 200 MB.

## M8.9 The desktop side
Status: open
Needs: M8.1
Model: Sonnet
Proof: scripts/door.py, scripts/windows.py

**Goal** The helper is small: under 60 MB with six windows, nothing when no app is open.

**Files** `host/kitedroid/`

**Do**
1. Load a part (file windows, settings, notifications) when it is first used.
2. Which renderer GTK uses changes a lot: compare `ngl`, `gl` and `vulkan`.
3. If Python and GTK together stay over 60 MB: write down what the same in C or Rust would save, from a small trial window, and let the owner decide (D5). Do not rewrite as part of this step.

**Done when** the figures are in MEASUREMENTS.md.

## M8.10 The result
Status: open
Needs: M8.2, M8.5, M8.6, M8.9
Model: Sonnet
Proof: -

**Goal** One honest table: proof, before M8, after M8.

**Files** `docs/MEASUREMENTS.md`, `README.md`, `tests/apps/test_memory.py`

**Do**
1. `kd measure six` and `measure one` for ten apps, shown, hidden and frozen.
2. A test that fails when an app or the six together grow by more than 10 % over the table, so that later work does not lose it again.
3. What did not help stays listed.

**Done when** the table is there, and the owner has seen it next to the goal.
