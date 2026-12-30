# M1: Runtime

Android's own runtime starts our code, then a real app; its first screen is written to a picture file. Drawn on the processor, no window yet, still in the build
container instead of the real box.

## M1.1 Reaching private members in one place
Status: done
Needs: M0.4
Model: Sonnet
Proof: App.java (`get`, `put`, `call`)

**Goal** One small class for the reflection that cannot be avoided, with errors that say what is missing.

**Read** CLAUDE.md "Style"

**Files** `runtime/java/org/kitedroid/Hidden.java`, `tests/unit/java/HiddenTest.java`, a small Java test runner (`tests/unit/java/Runner.java`, `tools/java_test.py`, `tools/kd test java`; plain JVM, no Android), `tests/runtime/ApiCheck.java`, `tools/api_check.py`

**Do**
1. `Hidden.field(Class<T> owner, String name)` returns a typed handle with `get(obj)` and `set(obj, value)`; `Hidden.method(owner, name, paramTypes...)` returns a handle with `call(obj, args...)`. Look them up once and keep them in `static final` fields of the class that uses them.
2. A missing member throws `MissingMember` with owner, name and the members of the same name or type that do exist.
3. Calls pass on the original exception, not `InvocationTargetException`.
4. Every handle registers itself, so `ApiCheck` (M0.4) can test them all at once. A handle only registers once its class is set up: `tools/api_check.py` writes every compiled class of ours to `build/classes.txt`, and `ApiCheck` sets each up before it asks. So a static initialiser of ours only makes handles and constants: it starts nothing and loads no library.
5. A missing member is therefore thrown at the first use, not while the class is set up, and is listed by `ApiCheck` with all the others.

**Watch out** The proof searches by name and number of arguments at each call. That is slow and picks the wrong overload when two match. Always give the parameter types.

**Done when** `tools/kd test java` passes for: private field in a superclass, static method, missing member's message, original exception.

## M1.2 The runtime starts
Status: done
Needs: M0.4, M0.5, M1.3
Model: Sonnet, then review
Proof: scripts/props.py, scripts/bcp.py, scripts/bootimg.sh, scripts/logd.py, scripts/ap.sh, scripts/box.sh, scripts/setup.sh

**Goal** `kd run --class org.kitedroid.Main` prints a line from inside Android's runtime, with our own boot image.

**Read** T1 to T9

**Files** `platform/props.py`, `platform/props.toml`, `platform/bootclasspath.py`, `platform/prepare.py`, `platform/logd.py`, `platform/start.sh`, `runtime/java/org/kitedroid/BootImage.java`, `runtime/native/memory.c`, `tools/kd` (`run`), `tests/unit/test_props.py`, `test_bootclasspath.py`, `test_logd.py`, `test_prepare.py`, `tests/unit/java/BootImageTest.java`, `tests/runtime/test_start.py`

**Do**
1. `props.py`: from `build.prop` files plus `platform/props.toml` (ours) to one property file. Port the layout from the proof with names for every offset. The product is "kite-droid", its fingerprint starts with `kite-droid/`: honest, never a phone's.
2. `bootclasspath.py`: read the `.pb` lists (T5).
3. `prepare.py`: linker configuration with Android's own tool, then the boot image, into `cache/prepared/<hash of inputs>/`. Skip when present.
4. `logd.py`: listen, write text with level and tag, filter by level.
5. `start.sh`: the environment (`ANDROID_ROOT`, `ANDROID_DATA`, `ANDROID_ART_ROOT`, `ANDROID_I18N_ROOT`, `ANDROID_TZDATA_ROOT`, `BOOTCLASSPATH`, `DEX2OATBOOTCLASSPATH`), then `app_process64 -Xgc:CC -Ximage:... -Xnorelocate /system/bin org.kitedroid.Main`.
6. Finish M0.4's `ApiCheck` test, now that it can run: `ApiCheck build/api.txt build/classes.txt`, with `kite-droid.jar` on its class path.

**Watch out** Always read the log listener's output when a start fails; the process itself says nothing. An unknown option to `dex2oat64` makes it end in 0.2 s without an image. Check in the log that the boot image is used, or everything still works, only slower and heavier.

**Needs the binder stand-in** `app_process64` opens the binder driver before our `Main` runs and ends the process if it cannot (`ProcessState.cpp`), so M1.3 comes first: `start.sh` loads `libkd_binder.so` with `LD_PRELOAD`.

**Done when**
- `tests/runtime/test_start.py`: the line appears; `ro.product.model` reads as set; no "boot image" warning in the log; a missing or wrong boot image is noticed
- `tools/measure.py` on the idle process, alone: own memory (private dirty) under 25 MB. Report PSS and private clean too, and the sum of the PSS of three idle processes run at once. The limit was "PSS under 45 MB (proof: 33)" until 2026-12-30: the proof's 33 MB was `dalvikvm64`, and under `app_process64` most of a lone process's PSS is clean file pages, which Linux can drop and which processes share. Own memory is what each app costs for good. Lowering it is M8
- `ApiCheck` reports no missing member

## M1.3 The binder stand-in
Status: done
Needs: M0.5
Model: Opus
Proof: binder_shim.c

**Goal** Android's native libraries find a binder driver that starts, and every call to a missing service ends at once.

**Read** T7, T8, T23; Android's `frameworks/native/libs/binder/IPCThreadState.cpp` and `ProcessState.cpp`

**Files** `runtime/native/binder.c`, `runtime/native/binder_protocol.h`, `tests/runtime/native/binder_test.c`, `tests/runtime/native/program.h`, `tests/runtime/test_binder.py`

**Do**
1. Named constants and structs for the protocol, sizes checked with `_Static_assert`.
2. Intercept `open`, `openat`, their `_2` and `64` names, `access`, `faccessat` and `ioctl` for the three binder devices; pass everything else through unchanged, **including the return convention** (`-1` and `errno`), which the proof ignored.
3. Answer version, ordinary calls ("dead"), one-way calls ("sent"), and the service list ("there, but empty"). A thread waiting for work sleeps without using the processor.
4. `getuid`, `geteuid`: 10100 only if M3 cannot give the process that number for real; leave a comment pointing to M3.2.
5. Read the command buffer with bounds checks.

**Watch out** The library is loaded before everything else, so it may not use thread-local data or `malloc` while starting.

**Done when**
- the test program asks for a missing service and gets an answer in under 5 ms
- `open` of a missing normal file still gives -1 and `ENOENT`
- an idle process with waiting threads has no wake-ups and uses no processor time (`tools/measure.py`; it sees what `strace -c` was to show, and needs no other tool)

## M1.4 Stand-in services
Status: done
Needs: M1.1, M1.3
Model: Sonnet
Proof: Services.java, Answers.java

**Goal** Every system service exists; each has a handler class for what must be answered; the rest is empty and counted.

**Read** docs/SERVICES.md, all of it

**Files** `runtime/java/org/kitedroid/services/Registry.java`, `Handler.java`, `Empty.java`, `CallLog.java`, and one handler each for `Display`, `Input`, `Locale`, `Users`, `Storage`, `Thermal`, `Autofill`; `tests/runtime/java/ServicesTest.java`, `tests/runtime/test_api.py` (runs it inside Android), `Main.java` (installs them), `runtime/java/build.py` (dex for Android 17)

**Do**
1. `Registry.install()` sets `ServiceManager.sServiceManager`. An interface's proxy finds its handler in a map by the interface's class.
2. A handler is a normal class with methods of the **same name and parameters** as the interface; `Handler` finds them once at start and calls them. A handler method that matches nothing in the interface is an error at start, not a silent miss.
3. A handler may leave out trailing parameters it does not need, but the name must match exactly.
4. `Empty.of(returnType)`: 0, false, null, empty arrays, empty `ParceledListSlice`, empty `AndroidFuture` completed with null.
5. `CallLog` counts unanswered calls per method, and prints them on request (`KD_CALLS=1`), sorted by count.
6. Exceptions inside a handler are logged with the interface and method name, then thrown on to the app as they would arrive on a phone.

**Watch out** Some services return another service's interface; hand out a proxy for it too, never null. `asBinder()` must always return the same object. `equals` and `hashCode` on proxies are needed by maps.

**Done when**
- the test asks for each service in SERVICES.md by its usual manager class (`DisplayManager`, `UserManager`, ...) and gets what the table says
- a handler with a wrong method name stops the start with a clear message

## M1.5 A real app starts
Status: done
Needs: M1.4
Model: Sonnet, then review
Proof: App.java (`main`, `run`), Packages.java

**Goal** `kd run app.apk --until application` starts a package the way Android does, up to its `Application.onCreate`.

**Read** T10 to T13; Android's `ActivityThread.handleBindApplication` and `LoadedApk`

**Files** `runtime/java/org/kitedroid/Main.java`, `Hidden.java`, `start/AppStart.java`, `start/PackageReader.java`, `start/Features.java`, `services/PackageHandler.java`, `services/PermissionHandler.java`, `tests/apps/hello/` (a tiny app of our own, built by `kd build`), `tests/runtime/test_app.py`

**Do**
0. `Hidden` gets two more kinds of handle, because the start needs classes that Java source cannot name (`ActivityThread$AppBindData`, `$ActivityClientRecord`) and their constructors: a class by name, and a constructor by parameter types. Both register, fail at first use and are listed by `ApiCheck`, as fields and methods are; a field or method of a class found by name can be used on its objects without a cast at each use. Tests in `HiddenTest`.
1. Build a test app: an activity with a text, a button, a text field; an `Application` class; a content provider; a service; a receiver; a string in two languages. Sign it with a test key made at build time.
2. `PackageReader`: `getPackageArchiveInfo` with all flags, then fill in `ApplicationInfo`: source folder, library folder, `dataDir`, uid 10100, `primaryCpuAbi`, process name.
3. `AppStart` in named methods, one per stage, in this order: shared settings block, `ActivityThread.systemMain()`, screen configuration, mainline modules, key store provider, features, fonts, package, bind data, `LoadedApk`, instrumentation, application, providers, `onCreate`. Each stage logs its name and time. Keep them in two halves: `prepare()` for everything that does not know which app it is, `bind(package)` for the rest. M8.3 (one shared parent) depends on that cut.
4. `PackageHandler` answers from the parsed package. It knows the app itself and nothing else.
5. `Features`: exactly the honest list at the end of SERVICES.md.
6. `kd run --calls` passes `KD_CALLS=1` in, so that the unanswered calls can be seen from outside.

**Found** The app, and Android's own checks, must see user number 10100 at once (T24): `checkSelfPermission` never asks anybody about number 0. So `runtime/native/binder.c` stands in for `getuid` and `geteuid` from this step on, and everything that holds code has to be read-only to the process (T61).

**Watch out** T10: the order is the whole difficulty. `mSystemThread` must be false and `sMainThreadHandler` set before the application is made. Providers start **before** `onCreate`.

**Done when**
- the test app's log shows provider, then application, then "started", in that order
- `getApplicationInfo().uid` is 10100 and `checkSelfPermission(CAMERA)` is denied
- an app that saves `SharedPreferences` from a second thread does not stop

## M1.6 Screens
Status: done
Needs: M1.5
Model: Sonnet, then review
Proof: Manager.java (`Screen`, `finish`, `opened`), App.java (`launch`), Outside.java

**Goal** Activities open, close, return results and restart as on Android, within one app.

**Read** T13; Android's `Activity.java` life cycle; "Tasks and back stack" in Android's documentation

**Files** `runtime/java/org/kitedroid/screens/ScreenStack.java`, `Screen.java`, `LaunchRules.java`, `services/ActivityHandler.java`, `services/TaskHandler.java`, `tests/unit/java/LaunchRulesTest.java`, test app activities

**Do**
1. `LaunchRules` is pure logic without Android's running parts: given the stack, the intent's flags, launch mode and task affinity, it returns what to do (new screen, bring forward with `onNewIntent`, clear above, clear all). Test it on the plain JVM: standard, singleTop, singleTask, singleInstance, `CLEAR_TOP`, `CLEAR_TASK`, `NEW_TASK`, `REORDER_TO_FRONT`.
2. `ScreenStack` drives the life cycle in Android's order: the old screen pauses, the new one is created, started and resumed, then the old one stops.
3. Results: `startActivityForResult`, `setResult`, `finish`, `finishAffinity`, `finishAndRemoveTask`.
4. Intents without a class: match against the app's own manifest. For anything outside the app return `START_INTENT_NOT_RESOLVED` for now; M4.5 adds the outside.
5. The last screen closing ends the app, unless a service still runs (M7).

**Watch out** A screen can finish itself inside `onCreate`; then it is never started. `finishAffinity`: T13.

**Done when**
- unit tests cover the eight rules
- the test app opens a second screen, gets its result, rotates (size change) and comes back with its text field's content kept

## M1.7 Its first picture
Status: open
Needs: M1.6
Model: Sonnet
Proof: App.java (`picture`), Win.java (constructor), Stage.java

**Goal** `kd run app.apk --picture out.png` writes what the first screen looks like. This is the milestone's check, and stays useful without a graphics chip.

**Read** T15, T17, T22, T42

**Files** `runtime/java/org/kitedroid/start/Changes.java`, `runtime/java/org/kitedroid/window/PictureWindow.java`, `services/WindowHandler.java` (smallest version), `tests/apps/known.toml`, `tests/apps/test_first_screen.py`, `tests/apps/fetch.py`

**Do**
0. Before any real app: Android's compatibility changes follow the app's target version (T69). Read the image's own list (`/system/etc/compatconfig/`), work out what is off for this app as `CompatConfig` does, and install it with `AppCompatCallbacks` in `bind()`, before the app's code runs.
1. Attach the decor view, measure and lay out at the given size and density, run the frame clock for a second, draw into a bitmap, save it.
2. `known.toml`: ten open-source apps by F-Droid id, version code and sha256, each with words its first screen must show. Start with Fossify Notes, Markor, KeePassDX, Aegis, AntennaPod, Tasks, NewPipe, K-9 Mail, Organic Maps, Breezy Weather.
3. The test runs each app, looks for its words with OCR, and prints a table: app, start time, own memory, result, unanswered calls.

**Watch out** Do not press anything that accepts terms or signs in. An app that fails goes into `known.toml` with its reason (rule 4 of the plan), and the test then expects that failure.

**Done when**
- a change that begins with a target version is on for an app that targets it and off for an older one; a disabled one is off
- `tools/kd test apps` shows at least 8 of 10 apps with the right words
- the table is in the hand-off
