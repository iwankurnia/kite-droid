# The translator for ARM64 apps

Some apps hold native code for ARM64 processors only. Such code can run here through a translator, which turns it
into x86-64 code while the app runs. It is a package of its own: nobody gets it who does not need it, and an app
that has x86-64 code never loads it.

## What it is

**Teto** (`github.com/denialwm/teto`, Apache-2.0): Google's Berberis, which is part of Android's sources and translates
RISC-V, with an ARM64 front end added. Checked on 2027-01-02: last change 2026-12-12, not archived, licence as in D11.
Its `NOTICE` names Android's authors, utzcoz and the authors of Droidloom, and goes with the package.

No closed translator is used or looked at: neither libhoudini nor ndk_translation.

## Building it

```bash
tools/kd translator   # fetches 5 GB of pinned sources once, then compiles some 1,300 files
```

| File in `platform/translator/` | What it does |
|---|---|
| `sources.toml` | Each project, its commit and the folders that are needed. The commits are those of Android build 17174557 |
| `fetch.py` | Fetches those, checks the commit, and makes the changes below |
| `changes.toml` | What is changed in the sources, each with its reason. A text that is no longer there stops the build |
| `package.toml` | Which libraries the package holds, and the choices Android's own build would make |
| `blueprint.py`, `choose.py`, `generate.py` | Read the `Android.bp` files and write a build for `ninja` |
| `ours/` | What stands in for parts that would need a Rust compiler or much more of Android |
| `build.py` | Compiles, lays the package out in `build/translator`, and checks it |

Android's own build system (Soong) is not used: it wants all of Android's sources, some 100 GB, and more memory than
an ordinary computer has. Ours reads the same `Android.bp` files, and only those of the projects that are needed.
The compiler is the one that Android 17 is built with; `libc++` and `libunwind` come from its package, as in Android.

**Nothing of Google's ready-made Android is in the package, or is linked with.** The x86-64 side is linked against empty
libraries of the right names. `build.py` then holds every function that is asked for against the Android that is there,
and every ARM64 library against the package itself. Something that is missing stops the build.

The package holds 59 libraries and programs, 12 MB. The build needs 3 GB of memory and 5 GB of disk. Its image holds Go
as well: Android's source of the Vulkan wrappers is written by a small Go program. The licences go along, in `licences/`.

Android's build has rules that no file states, and a build that misses one fails far away from it, or builds something
else. Those that were learnt here are in the comments of `generate.py` and `choose.py`; the ones to know first:

- A module of a shared library may have a second version for translated apps (`libnative_bridge_guest_*`). A static one has not.
- `__ANDROID_NATIVE_BRIDGE__` makes weak what a translator replaces. Without it Android's linker holds functions twice.
- Assembler files get none of a module's `cflags`.
- `libunwind-exported.a` is not a copy of `libunwind.a`: only its functions can leave a library, and the C library has to
  offer them.
- What `generate.py` does not know in an `Android.bp` it passes over without a word. `linker_scripts` was lost that way, and
  the library for translated code came out empty. After a change of the sources, look for properties that are new.

## The two sides

The translator expects **both** of what the plan asked about:

- **Real ARM64 libraries** for what has to be ARM64 code: Android's linker, `libc`, `libm`, `libdl`, `libc++`, `liblog`, `libz`
  and a few more. They are compiled from Android's sources.
- **Wrappers** for everything that talks to Android: graphics, windows, sound, media, camera, Vulkan. The ARM64 library
  holds only a stub for each function, and a `libberberis_proxy_*` on the x86-64 side calls the real one. So these
  calls arrive at the same libraries as those of any other app.

## How an app is started with it

`platform/start.sh` does it when `KD_TRANSLATOR` names the package's folder (`kd run --translated APP.apk`):

- `-XX:NativeBridge=libberberis_arm64.so`. The runtime takes a name and no path; `LD_LIBRARY_PATH` says where it is.
- `-Xforce-nb-testing`. Without it the runtime unloads the translator again, without a word, in a program that Android's
  launcher did not start (T230).
- `-Dkitedroid.translated=arm64-v8a`. `PackageReader` then gives the app its ARM64 libraries.

The package is at `/data/translator` inside the box. In a phone it is part of `/system`; here `/system` is the user's own
Android, unchanged, and Android's linker takes libraries from `/data` too (T57).

Android's launcher tells the runtime of a new app which processor the app is for. We start the runtime without that
launcher, and it would pass its own, `x86_64`, which the translator refuses. The proof stepped in at that call.
Here the translator itself is changed: it is only ever started for ARM64 apps.

## What was seen

`tests/runtime/test_translator.py` runs `tests/apps/arm`, whose only native code is ARM64. It asks for its processor
(aarch64), adds whole numbers and mixed ones, calls Java, throws an exception that Java catches, and calls Java from a
thread of its own. The first start took 0.8 s on the development laptop.

Not tried: the wrappers for graphics, sound, media and camera, a real app, speed, memory and battery (M12.2), and code
that an app writes while it runs, and faults (M12.3).

## What is left out

- `libicu.so`, which apps may use from Android 12 on, and libraries that are not for apps (`libcrypto`, `libssl`, `libsqlite`).
- `libcompiler_rt.so`: Android 17 has it no more.
- 32-bit ARM code.

## For the next step

`Build.SUPPORTED_ABIS` names x86-64 alone (`platform/props.toml`). An app that asks for it before it loads its code may
refuse to start, and adding ARM64 for everybody would tell every other app something that is only true with the translator.
