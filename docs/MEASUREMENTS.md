# Measurements from the proof

## Preparing on the person's computer (M3.8, 2027-01-01)

`setup.py` in the test container, the same laptop (`avx2`, `avx512f`). "Made here" is dex2oat told `--instruction-set-features=runtime`, "for all" is `default`, which a build could ship.

| | for all processors | made here |
|---|---|---|
| `boot.oat`, `boot.art` | | **identical, byte for byte** |
| size of `boot/` | 38.9 MB | 38.9 MB |
| start of the test app to its first screen, middle of 20 | 405 ms (384 to 428) | 399 ms (383 to 433) |
| own memory (private dirty), 8 starts | 56.6 MB (56.4 to 56.7) | 56.5 MB (56.4 to 83.9) |

So it is built for all processors and their features are not part of what is compared. The preparation is still made on the computer where the package carries no `android/prepared`: that takes 3 to 3.6 s once, nearly all of it dex2oat, and 40 MB; carried in the package it takes nothing (M10's choice). A start that finds nothing to do adds about 6 ms (10 to 15 the first time in a process).


Taken on 30 December 2026 on one laptop: Intel Tiger Lake, 8 threads, 8 GB of memory, Debian 13. The proof ran in a rootless container.
**PSS** divides shared memory by its users. **Own** is private dirty memory: what nobody else can use.

Everything here was a first screen or a few presses, without an account. The camera, microphone, screens, files and speaker were made up.

## Memory

| What | PSS | Own |
|---|---|---|
| the runtime alone (started by `dalvikvm64`, not by `app_process64`) | 33 MB | |
| small test app, drawn on the processor, in use | 62 MB | 30 MB |
| three of those together | 110 MB | |
| Telegram, first screen, drawn on the processor | 110 MB | 43 MB |
| WhatsApp, welcome screen, drawn on the processor | 201 MB | 58 MB |
| a real app alone, graphics chip | 188 to 252 MB | 65 to 120 MB |
| **six real apps together** (WhatsApp, Telegram, Notes, NewPipe, KeePassDX, AntennaPod) | **948 MB, 158 each** | |
| WhatsApp alone, graphics chip | 441 MB | |
| a web page in Android's WebView | 471 MB | 142 MB |
| what sound, video, files and camera support adds to an app that uses none | about 1 MB | |
| the desktop-side helper, for all apps | 16 to 20 MB | |

Where it goes, small test app after unused file pages were let go (the first column adds up to 62):

| | PSS | Own |
|---|---|---|
| boot image | 25.6 | 7.8 |
| unnamed: Java heap, native heap, runtime tables | 16.8 | 16.8 |
| native libraries | 16.2 | 5.1 |
| code files | 3.1 | 0 |
| everything else | 0.3 | 0.1 |

## Speed

| What | Result |
|---|---|
| small app: process start to first picture | 60 ms |
| real apps: runtime ready to first screen | 100 to 300 ms, WhatsApp 600 ms |
| preparing a package at install | 0.6 to 4 s |
| an app that shows nothing new | 0 % of a core; the small app woke once in 6 s in the background |
| a picture to the window, through a shared file | 1 to 8 ms |
| ARM code through the translator | 1.7 to 2.1 times slower; a call into it 0.6 µs instead of 0.015 |

## Sound and video

| What | Result |
|---|---|
| 1080p H.264, 60 pictures a second, graphics chip | 600 of 600 shown, none late, 18 % of one core |
| the same on the processor | 74 to 87 % of one core |
| picture against sound | MediaPlayer 3 ms, VLC 5 ms, Gallery 2 ms (up to the silent speaker) |
| VLC playing, graphics chip | 12 to 17 % of one core, 414 MB |
| camera preview, 720p at 30, in the proof | about 50 % of one core; half of it is resizing on the processor |
| the same since M6.2, on the chip (2027-01-02) | 13 to 15 % of one core at half its highest clock: app 7.7 %, helper 6.6 %, of which the helper's is the window. At the lowest clock the same work is 17 to 19 %, at 70 % about 10 %. 16 % beside other tests; the test's alarm is at 20 % |
| of that, one picture into the window | 1.3 ms of processor time: 0.8 ms mapping the chip's memory, 0.2 ms the copy, 0.3 ms the chip's copier |
| screen sharing | 43 to 46 % of one core, the same reason |

## Apps that opened with a correct first screen

Fossify Notes, Fossify Gallery, NewPipe, Mastodon, Markor, K-9 Mail, Organic Maps, Breezy Weather, F-Droid, Tasks, KeePassDX, Aegis, AntennaPod, VLC,
Shattered Pixel Dungeon, Telegram, WhatsApp. Later rounds added Fossify Music, Open Camera, Binary Eye and ScreenStream.

## Not measured

**Graphics buffers are missing from every memory figure above.** On a computer whose chip uses the main memory they are real memory: three pictures of 1920 × 1080 are 25 MB. M8.1 counts them.

A real speaker, microphone, camera or screen; anything after signing in; battery life; an AMD or NVIDIA chip; any other distribution; hours of use.

# Measurements of kite-droid

## The bridge (M2.2, 2026-12-31)

`kd test bridge` repeats these. 8 threads of an Intel Core of the 11th generation, Mesa 25.0.7.

- **One call** that does next to nothing (`ffsll`): 11 ns, control words of the floating-point units kept.
- **64 threads, 20 million calls each**, 100 signals a second asked for: 3.7 to 3.9 s, 45 to 128 signals arrived, no wrong result, three runs in a row.
- **64 threads, a million calls each**, signals as fast as one thread sends them: 0.2 to 0.3 s, some 150 signals, no wrong result in 25 runs.
- **1,000 threads one after the other** use one partner.
- **`hostlibs.py`:** 87 files in 0.07 s.
- **Mesa inside Android**, without the chip: Debian 13, Ubuntu 24.04, Fedora 43, Arch (2026-12-28). With it: "Mesa Intel(R) Iris(R) Xe Graphics (TGL GT2)", this computer's own.

## The first picture (M1.7, 2026-12-31)

`tests/apps/hello` inside the container, the same laptop, a real window without a surface.

| | |
|---|---|
| process start to "first screen resumed", middle of 20 starts | 219 ms (210 to 288); M1.6: 187 ms |
| `Main` begins to first screen; "started" to resumed | 87 ms (M1.6: 73); 11 ms (M1.6: 9) |
| the compatibility rules, a stage of its own | 2.3 ms; the other stages add up to what they did at M1.5 |
| own memory (private dirty), one screen, 8 starts | 32.9 MB (32.8 to 32.9); M1.6: 31.0 |
| PSS (middle) | 190 MB; M1.6: 185 |
| idle from 3 s after the start, three times 30 s | 7, 3 and 1 wake-ups, no processor time, 15 threads |
| ten real apps | [HANDOFF.md](HANDOFF.md): first screen 290 to 500 ms, own memory 46 to 67 MB |

The M1.6 figures were not measured again on the same day; how much of the 30 ms of process start is the machine's is not known.

## Screens of the test app (M1.6, 2026-12-31)

As below. No window yet: nothing is measured or drawn.

| | |
|---|---|
| "started" to the first screen resumed, middle of 20 starts | 9 ms (8 to 11); `Main` begins to first screen 73 ms (72 to 79) |
| process start to "first screen resumed" | 187 ms (185 to 216) |
| own memory (private dirty), one screen, 8 starts | 31.0 MB (30.9 to 31.2); the app with no screen (M1.5) 28.0 to 30.2 |
| own memory, two screens (the first stopped), 8 starts | 31.2 MB (31.1 to 31.2) |
| PSS, one and two screens (middle) | 185 MB |
| 30 s idle from 3 s after the start | 5 to 8 wake-ups, no processor time, 11 threads |
| idle later, one screen, up to 8 minutes | 1 wake-up every 30 s (`TracingMuxer`, Android's tracing); the runtime alone: none |

## Starting the test app (M1.5, 2026-12-31)

`tests/apps/hello`, inside the container, the same laptop, huge pages off for the process. Times are the middle of 20 starts.

| | |
|---|---|
| process start to the "started" line | 195 ms (190 to 203); 69 ms of it after `Main` began |
| `kd run ... --until application`, from the host | 0.78 s (5 starts) |
| own memory (private dirty), the app idle, 12 starts | 28.0 to 30.2 MB |
| the runtime alone by turns | 16.7 to 18.7 MB (M1.4: 18.5 to 18.8) |
| PSS, the app idle (middle) | 175 MB (alone 126) |
| three apps at once | 232 MB PSS together (77, 77, 78) |
| 30 s idle | 2 wake-ups, no processor time, 10 threads |

| Stage | ms | |
|---|---|---|
| stand-in services | 3.8 | `prepare()`: the same for every app |
| shared settings block | 0.1 | |
| activity thread | 20.5 | |
| screen configuration | 0.3 | |
| mainline modules | 0.0 | |
| key store provider | 0.1 | |
| features | 0.0 | |
| fonts | 25.6 | |
| package | 6.8 | `bind()`: this app |
| bind data | 0.3 | |
| loaded apk | 0.0 | |
| instrumentation | 0.0 | |
| application | 3.5 | |
| providers | 0.8 | |
| onCreate | 0.9 | |
| all stages | 62.7 | |

The fonts stage costs 4.4 MB of own memory (30.0 MB with it, 25.6 without, 6 starts by turns) and 21 MB of PSS. Android does the same in an app's process that is handed no font map; a phone hands every app one shared map. For M8: build it once and share it.

The `getuid` stand-in costs nothing that can be seen: the runtime alone, 25 starts by turns, 123 ms with it and 122 ms without.

## The stand-in services (M1.4, 2026-12-31)

The same process with and without `Registry.install()`, by turns in one container, the same laptop. Nothing has asked for a service yet, so this is the price of the handlers alone.

| | without | with |
|---|---|---|
| start to the printed line, 20 starts (middle) | 119 ms (116 to 122) | 122 ms (119 to 125) |
| own memory, 6 starts | 18.3 to 18.6 MB | 18.5 to 18.8 MB |
| PSS (middle) | 124.8 MB | 126.1 MB |

With them: three at once 167 MB PSS together; 2 wake-ups and no processor time in 30 s idle; 9 threads.

## The runtime alone (M1.2, 2026-12-30)

`app_process64` with our boot image and the binder stand-in, `Main --stay`, nothing else in it. The same laptop, `transparent_hugepage` set to `always`.

| What | Result |
|---|---|
| own memory (private dirty), one alone | 16.3 MB + its huge pages; read between 16.3 and 29.5 MB |
| by group, without huge pages | boot image 7.0, native libraries 4.8, unnamed (Java and native heap, tables) 4.4 to 4.7 |
| the group that moves | unnamed: 4.4 to 15.5 MB. The other two stayed to 0.1 MB |
| PSS, one alone | 122 MB (132 at 27.4 own) |
| private clean, one alone | 104 to 106 MB |
| three at once | 166 MB PSS together (61, 53, 53); private clean under 2 MB each |
| 30 s idle | 1 wake-up, no processor time, 9 threads |
| start to the printed line | 0.12 s inside the container; `kd run` 0.7 s; the first time 3.8 s (3.1 s of it preparing) |
| boot image | 41 MB, 14 of the 52 boot jars |

Huge pages: for a while every one of some thirty starts read 27.4 to 27.7 MB; later the same evening five read 16.3, 18.3, 18.3, 20.3 and 18.3; with `PR_SET_THP_DISABLE`, 16.3 to 16.6 in ten starts.

With and without them, by turns in one container (`libkd_memory.so` left out or in; middle values):

| | huge pages | without |
|---|---|---|
| own memory, 6 starts | 27.4 MB (18.3 to 27.4) | 18.3 MB (16.3 to 18.6) |
| PSS | 132 MB | 124 MB |
| start to the end of `Main`, 12 starts | 126 ms | 126 ms |
| make 600,000 small objects | 3.7 ms | 3.7 ms |
| follow 3 million links in random order | 257 ms (92 to 272) | 269 ms (121 to 276) |
| make 200,000 arrays of 2 KB | 28 ms | 29 ms |

Kept: 9 MB less, and nothing slower by more than the runs differ among themselves.

Where the 105 MB of clean file pages are (what Linux can drop, and processes share):

| Files | Resident | Why |
|---|---|---|
| Android's libraries | 45 MB (`libart` 7.8 of 14, `hwui` 2.1 of 12) | touched as they load |
| boot jars in the image (14, 63 MB on disk) | 29 MB (`framework.jar` 22 of 43) | |
| boot jars outside the image (38, 12.5 MB) | 12.3 MB: all of them | ART checks each whole file at every start: with `-Xverify:none` (a trial, not for use) 5.7 MB |
| boot image | 17 MB | |

Reading ahead: 134 `madvise(WILLNEED)` calls, about 16 MB, all on the boot image's `.oat` files. That fills the page cache, not the process's tables, so it is no direct part of the figures above. No
`MAP_POPULATE`. The linker's own calls could not be seen this way, and `-Xnorelocate` was not varied (without it, 14 MB more: T4). Reducing any of this is M8: more jars in the boot image would spare the check.

# Pictures of another process in a GTK 4 window (M2.1)

31 December 2026, the same laptop (Intel Tiger Lake), on the hidden desktop at 1920 x 1080, full screen: GTK 4.18.6, sway 1.10, Mesa 25.0.7. A C program draws a simple moving pattern into three buffers 60 times a second; a Python GTK 4
program shows them. Three measurements of 5 s each: middle value (lowest to highest). Processor and chip are in percent of one core and of the chip's time. The chip changes its speed, so its percentages say little.

| Way | Pictures a second | Window: processor | Window: own memory | Producer: processor | Never shown |
|---|---|---|---|---|---|
| Wayland, `Gtk.Picture` | 60.1 | 4.8 (4.6 to 5.8), other runs 5.8 and 6.2 | 73 MB | 1.2 | 0 of 907 |
| Wayland, on whole pixels (T77) | 60.0 | 6.4 (6.4 to 6.4) | 75 MB | 1.4 | 0 of 904 |
| Wayland, `Gtk.GraphicsOffload` | 60.1 | 4.0 (3.8 to 4.2), chip 0 | 51 MB | 1.2 | 0 of 905 |
| Wayland, whole pixels and offload | 60.0 | 4.2 (4.0 to 4.4), chip 0 | 52 MB | 1.2 | 0 of 904 |
| Wayland, GTK's Vulkan renderer | 60.0 | 6.0 (5.8 to 6.6) | 59 MB | 1.4 | 0 of 904 |
| Wayland, buffers without tiles (linear) | 59.9 | 5.4 (5.2 to 5.8) | 73 MB | 1.2 | 0 of 903, two gaps over 25 ms |
| X11 (Xwayland) | 60.0 | 6.2 (6.2 to 6.6) | 73 MB | 1.2 | 0 |
| X11, Vulkan renderer | 60.0 | 7.6 (7.4 to 7.8) | 57 MB | 1.4 | 0 |
| graphics buffers, Cairo renderer | **50.2** (47.0 to 50.7) | **263** (259 to 263) | 76 MB | 1.0 | 30, and 145 not drawn: no buffer free |
| **plain memory**, chip in the window, Wayland | 60.1 | 17.6 (16.2 to 18.0) | 83 MB | 36.6, painting | 0 of 904 |
| plain memory, chip in the window, X11 | 59.9 | 16.0 (15.8 to 16.0) | 82 MB | 32.6, painting | 0 |
| **plain memory, no chip**, BGRA | 60.0 | 29.0 (27.8 to 30.0) | 145 MB | 28.8, painting | 0 of 903 |
| plain memory, no chip, RGBA | 60.0 | 192 (191 to 200) | 147 MB | 19.2, painting | 0 of 903 |
| plain memory, no chip, OpenGL in software | 59.9 | 328 (207 to 353) | 216 MB | 29.2, painting | 0 of 902 |
| a picture that does not change | - | 0 | 74 MB | 0 | |

- **From sent to painted by GTK:** about 1 ms on Wayland, 9 to 10 ms on X11, 3 ms from plain memory, 5 ms without a chip (middle values).
- **sway** took 1.2 to 1.4 % with GTK's own drawing and 2.4 to 2.6 % with offload. In most runs its chip time was 0, because a lone full-screen window goes to this unreal screen without being drawn again; a real desktop with several windows draws.
- **Memory held steady** over 15 s (900 pictures) in every way but one: `B8G8R8X8` without a chip fell while it ran, most likely because the laptop was short of memory.
- **Pixel for pixel** at 100, 125 and 150 %, row by row against the buffer: every row equal without a title bar, in all renderers. With one, `Gtk.Picture` has 8 of 1,021 rows right at 125 % and 4 of about 1,010 at 150 %; the picture on whole pixels has all of them.
  An X11 window on a scaled Wayland desktop is enlarged by the desktop: no row is right, and GTK cannot help it.
- **Offload** happened where the picture lies on whole GTK units (also at 125 %), and not under the title bar at 125 %; GTK then draws the picture itself, without a word.
- **Torn pictures:** none in 40 looks for each of seven ways (Vulkan, linear and X11 included), with pictures sent while the chip still had some 6 ms of drawing to do. A fault made on purpose was found in 40 of 40, and in 36 of 40 in a second run.

## Android draws with the chip (M2.4)

One Intel laptop, Mesa 25.0.7, `tools/kd test test_layers` and `tools/kd test apps`, 2026-12-31. Nothing was shown on a screen yet.

- **A list of 1,000 lines in a window of 1920 x 1080** that moves 24 pixels a frame: 240 frames, 240 pictures, 98.4 a second. Android's own timer asks for a frame every 10 ms, so that is its limit, not the chip's.
- **Own memory of an app** at its first screen, chip against processor: Fossify Notes 74 and 54 MB, Markor 83 and 61, KeePassDX 95 and 76, Aegis 78 and 59, AntennaPod 99 and 70, Tasks 94 and 74, NewPipe 99 and 80, Breezy Weather 85 and 65.
- **Alike within 8 of 255**, chip against processor: 99.82 % (NewPipe) to 100 % (Fossify Notes) of the pixels.

## Starting in the box (M3.2)

`org.kitedroid.Main` from start to end, 40 times by turns, nothing else running, 2027-01-01.

| | Middle | Least |
|---|---|---|
| `platform/start.sh`, no box | 147 ms | 143 ms |
| in the box | 193 ms | 190 ms |
| in the box, without the filter for system calls | 194 ms | 189 ms |

- **46 ms for the box.** About a third is the 88 files of the desktop's libraries: bubblewrap reads the whole list of mounts again after each. In the container that list is longer than on a desktop, because `kd` shows the same files one by one too.
- The log's socket and the limits are made while bubblewrap does its part. When it waited for them first, it was 54 ms.
- Nothing of it stays: afterwards there are two sleeping `bwrap` processes.

## Freezing (M7.2)

`tools/kd test life-numbers`, about 90 s: ten of the pinned apps in the helper, all windows but one hidden, in a container without systemd (so
frozen by signal), 2027-01-01, one Intel laptop. Nine hidden, eight frozen: Fossify Gallery had its permission question open, so it ran on.

| | Measured | Goal |
|---|---|---|
| processor time of helper, ten boxes and their `pasta`, over 15 s | 0.000 to 0.067 % of a core (0 or 1 clock tick), four runs | under 0.3 % |
| thawed app's next picture, its window being there | middle 3 ms, most 62 ms | under 100 ms |
| `kite-droid run` of a frozen app until the command returns with the window there | 97 to 112 ms, of which the command's own start is 96 to 99 ms | under 100 ms |
| ended for short memory, started again | same screen and typed text, 0.4 s | the same screen and text |

- Memory of the eight frozen apps: 649 to 660 MB that only they hold, 824 to 828 MB with their share of what is shared.
- **Letting go of file pages was tried and left out.** `MADV_PAGEOUT` on every mapped file that cannot be written gave 488 MB instead of about
  655 (about 21 MB per app), but the next picture after reopening took 47 to 58 ms instead of 1 to 3, and a start after ending 0.8 s instead of 0.4.
  Clean pages are what the kernel takes first, and reads back only if it had to, when memory is really short.

## A whole day in an hour (M7.6, 2027-01-02)

`tools/kd test day`: Notes, Markor, KeePassDX, AntennaPod, Fossify Gallery and Breezy Weather, in the container with the graphics chip. Each
minute one of them was opened and scrolled, then left hidden or had its window closed, in turn; one sample at the end of each minute, sixty in
all. Means of the twelve samples at the start and at the end of the last half hour, all six apps and the helper together:

| What | Start of the last half | Its end | Change | Per hour |
|---|---|---|---|---|
| processes | 22 | 22 | 0.0 % | 0 |
| threads | 274 | 274 | 0.0 % | 0.2 |
| open files | 769 | 769 | 0.0 % | 0.0 |
| sockets | 62 | 62 | 0.0 % | 0 |
| size on disk | 212.6 MB | 212.8 MB | +0.1 % | 0.4 MB |
| memory of their own, resident only | 531 MB | 425 MB | -20 % | -389 MB |
| memory with their share of the shared (PSS), resident only | 740 MB | 626 MB | -16 % | -417 MB |
| of which the helper's own | 100 MB | 78 MB | -22 % | -78 MB |
| processor time a minute | 0.30 s | 0.34 s | +12 % | |
| wake-ups a minute | 1,309 | 1,334 | +1.9 % | |

- **Memory is not settled by this run.** It counted resident memory alone, on a laptop that was swapping: a fall can be pages put aside, and a
  slow leak would hide the same way. `day.py` counts swapped memory since; the hour has not been run again.
- Processor time and wake-ups go up and down with what the minute did. Minutes that ended with a window closed cost about 0.1 s and 530
  wake-ups, with all six apps frozen; minutes that ended with an app hidden about 1 s and 3,500, with that app not yet frozen.
- Beside the proof's figures: six real apps were 948 MB (PSS) there, here 815 MB at the sixth minute (before anything had been put aside, as
  far as can be told). The helper is far larger than the proof's 16 to 20 MB: about 108 MB of its own with six windows. Why is not examined.

**What only a real laptop can tell** (for the owner): the battery's drain with six apps in the background for two hours, against the same two
hours with none; whether a real desktop says that a window is hidden (sway 1.10 does not, so the run told the helper itself); and what waking
from sleep costs with the apps there.

## Android's files (M9.1, build 17174557)

| | MB |
|---|---|
| Both images as downloaded (`system` 827, `product` 244, packed) | 1,071 |
| Both images on disk, until unpacked | 1,489 |
| Unpacked tree, all of it (with 516 MB of module packages) | about 2,200 |
| The listed files, which is what stays (2,225 files; 2,232 and 1,205 MB before the virtual machines' images went) | 1,163 |

Of the first 1,205 MB: opened in the tests 920 (the web view and the fonts are most of it), module code no test opened 229, framework 29, settings and languages 12, libraries needed or loaded by name 12, the rest under 5.
Trimming does not shrink the download: Google gives out the two images whole.

## Fetching Android (M9.2)

One real `kite-droid setup --yes` from Google, in a container, on the laptop's connection:

| | |
|---|---|
| Downloaded | 1,071 MB |
| Time, from the command to "Android is ready" (download and unpacking) | 182 s |
| Most disk in use on the way | 2.92 GB |
| What stays | 1.17 GB |
| Room asked for before anything is fetched | 3.2 GB |

