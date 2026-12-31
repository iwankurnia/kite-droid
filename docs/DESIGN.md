# Design

## The idea in one paragraph

Android apps are written for ART and Android's framework, and both are open source and run on the Linux kernel. So
kite-droid starts ART as a normal process, puts stand-ins where the framework expects to reach Android's system services, and
connects the bottom (graphics, sound, files, camera) to what the Linux desktop already has. There is no second system to boot: one
app is one process tree, and closing the app frees everything.

## The parts

```
 Linux desktop                                     │  one box per app (bubblewrap)
                                                   │
 ┌───────────────────────────────────────────┐     │  ┌──────────────────────────────────────────┐
 │ kite-droidd  (host/, one for all apps)    │     │  │ app_process64: Android's runtime         │
 │  windows    one GTK window per app        │◀────┼─▶│  the app's own code                      │
 │  door       files, questions, sharing     │ one │  │  Android's framework (unchanged)         │
 │  life       start, stop, freeze, notify   │ unix│  │  runtime/java    stand-in services       │
 │  backends   generic | kiteos              │socket  │  runtime/native  binder and EGL stand-ins│
 └───────┬───────────────────────────────────┘     │  │  ── the bridge: a second C library ──    │
         │ portals, PipeWire, notifications        │  │  bridge/  sound, video, camera           │
         ▼                                         │  │  the computer's own Mesa, libva, PipeWire│
   the desktop, whichever it is                    │  └───────────────────┬──────────────────────┘
                                                   │                      ▼ /dev/dri/renderD*
```

| Folder | Language | What it is | Runs |
|---|---|---|---|
| `platform/` | Python, shell | gets Android's parts, checks and unpacks them, builds the boot image and settings | at build or install time |
| `runtime/java/` | Java | starts the app, answers as Android's services, connects media, files and camera | in the app's process |
| `runtime/native/` | C (Android's C library) | binder stand-in, EGL/GLES entry points, redirected native calls | in the app's process |
| `bridge/` | C (the desktop's C library) | loads Mesa; PipeWire sound; FFmpeg decoding; camera and screen pictures | in the app's process |
| `host/kitedroid/` | Python | the `kite-droid` command and the `kite-droidd` helper | on the desktop |
| `tests/` | mixed | unit tests, runtime tests in the box, real apps on a hidden desktop | in containers |
| `packaging/` | | .deb and others | |

## Inside the app's process

### Runtime
`app_process64` starts our `Main` class with a boot image we build ourselves for the concurrent-copying collector (T3). Settings that
Android's init would provide come from a prepared property file, module list and linker configuration (`platform/`).

### Services
Android code asks `ServiceManager` for a service and calls its interface. We set `ServiceManager.sServiceManager` to our own object. It
hands out Java proxies for each interface, so a call never leaves the process. Every interface has a **handler class**; a method without a
handler returns an empty value and is counted. [SERVICES.md](SERVICES.md) lists what must be answered and why.

Native code that opens `/dev/binder` directly meets a small preloaded library that plays the driver: it accepts every call and answers "that
process is gone", except for the service list, which is "there, but empty". Without that, native code waits forever (T7).

### Screens and windows
Android's own `ViewRootImpl` lays out every activity, dialog, menu and toast. Our window session gives each its place and a surface. Each surface is a
**layer** with buffers of its own. The app sends finished layers to the desktop side, which stacks them in the app's one GTK window.

### Graphics
Android's libraries use Bionic; the desktop's Mesa uses glibc. Two C libraries cannot share a thread's private data, so the **bridge**
does this:

1. It loads the desktop's `ld.so` by hand inside the process, which starts a tiny glibc program. That program opens Mesa.
2. For every Android thread that draws, it creates a partner glibc thread that only lends its thread register (FS) value.
3. Each driver call swaps the FS register, calls Mesa, and swaps back. That costs nanoseconds and needs the `FSGSBASE` processor feature.

To Android it looks like a phone maker's EGL driver. The same bridge carries sound, video and camera: a caller names
the library and the function. [bridge.md](bridge.md) has the details.

### Media
`MediaCodec`, `MediaExtractor`, `MediaPlayer`, `AudioTrack` and their native (NDK) versions are redirected to our code. Java's native
methods are registered again to our own; native library functions get a five-byte jump at their start (T20).

## On the desktop side

### One helper, `kite-droidd`
It starts with the first app and ends after the last one. It holds a socket per app, owns the windows, and asks the person. It
is one process for all apps, because every process costs memory.

### The window belongs to the desktop side
The app never gets the Wayland or X11 socket: with X11, that alone would let it read every key. GTK 4 gives us both display
systems, input methods, scaling, decorations and accessibility for free, and can show a graphics buffer without copying it.

### The door
An app asks for a file, the camera or the screen in one line of JSON. The person answers in a window of the desktop. The app gets
**open files or one PipeWire connection, never a path or a bus**. See [PROTOCOL.md](PROTOCOL.md).

### Back ends
Everything that differs between desktops sits behind one small interface, `host/kitedroid/backends/base.py`:

| Need | `generic` (every Linux) | `kiteos` (M13) |
|---|---|---|
| choose a file | file chooser portal | the same, asked in the app's name |
| allow camera or microphone | our own GTK dialog, our own store | KiteOS's Access card and permission store |
| share the screen | screen cast portal | the same, plus "Stop" on the sharing sign |
| notifications | `org.freedesktop.Notifications` | the same |
| stay awake, power state | logind and UPower | `org.kiteos.Power1`, power modes |
| install from | a file | a file, and the App Centre |

Features are found by asking (is this portal there, which version?), never by the distribution's name.

## The box

`bubblewrap`, rootless. What the app sees:

| Path | What | Writable |
|---|---|---|
| `/system`, `/apex`, `/linkerconfig` | Android's parts, shared by all apps | no |
| `/data/app/<id>` | the package and its prepared code | no |
| `/data/user/0/<id>`, `/data/user_de/0/<id>` | the app's private folders | yes |
| `/data/app-lib/<id>` | its native libraries, unpacked at the start until M3.3 | yes |
| `/data/boot` | the boot image | no |
| `/host` | the desktop's Mesa, libva and PipeWire libraries, one by one | no |
| `/kite` | our Java code, and the app's socket | no |
| `/data/kitedroid` | our native code: Android loads libraries only from under `/data` (T57) | no |
| `/dev` | null, zero, random, urandom, and the graphics chip's render node; an empty file for `binder`, Android's settings and the log's socket | no |
| `/proc` | its own, without the files that tell of the computer | |
| `/sys` | the few files by which Mesa knows the chip, and the list of processors | no |

It sees no home folder, no other app, no session bus, no display and no other process. It has its own process, user, IPC and
network spaces, no capabilities, a system-call filter, and limits on memory and processes. Its user number is 10100, because Android lets number 0 do everything without asking (T24). `host/kitedroid/box.py` builds it; [security.md](security.md) says why each part is there and what is not covered.

## What decides whether an app can work

| | |
|---|---|
| works as it is | needs only the framework, network, sound, files, a camera |
| works with M11 | needs Google's push or maps (microG), or talks to other apps |
| works with M12 | has ARM code only (8 % of F-Droid's 5,221 apps when counted) |
| does not | checks for a certified device, or plays protected films |

## Words used here

| Word | Meaning |
|---|---|
| ART | Android's runtime: runs an app's Java or Kotlin code |
| boot image | Android's framework, compiled and laid out ahead of time, shared by all apps |
| APEX | Android's package format for system modules |
| Bionic, glibc | Android's C library, the desktop's C library |
| binder | Android's way for processes to call each other |
| layer | one Android window (activity, dialog, menu) as a picture with a place and a size |
| the door | the app's only connection to the desktop side |
| PSS | a process's memory, with shared parts divided by the number of users |
| own memory | private dirty pages: what truly comes back when the app closes, and cannot be dropped earlier |
