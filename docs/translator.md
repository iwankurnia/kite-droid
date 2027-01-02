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
tools/kd translator   # fetches 5 GB of pinned sources once, then compiles some 1,100 files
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
- `-Dkitedroid.translated=arm64-v8a`. `PackageReader` then gives the app its ARM64 libraries.

The package is at `/data/translator` inside the box. In a phone it is part of `/system`; here `/system` is the user's own
Android, unchanged, and Android's linker takes libraries from `/data` too (T57).

Android's launcher tells the runtime of a new app which processor the app is for. We start the runtime without that
launcher, and it would pass its own, `x86_64`, which the translator refuses. The proof stepped in at that call.
Here the translator itself is changed: it is only ever started for ARM64 apps.

## What is left out

- `libicu.so`, which apps may use from Android 12 on, and libraries that are not for apps (`libcrypto`, `libssl`, `libsqlite`).
- `libcompiler_rt.so`: Android 17 has it no more.
- 32-bit ARM code.
