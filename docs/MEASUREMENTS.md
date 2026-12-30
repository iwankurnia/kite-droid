# Measurements from the proof

Taken on 30 December 2026 on one laptop: Intel Tiger Lake, 8 threads, 8 GB of memory, Debian 13. The proof ran in a rootless container.
**PSS** divides shared memory by its users. **Own** is private dirty memory: what nobody else can use.

Everything here was a first screen or a few presses, without an account. The camera, microphone, screens, files and speaker were made up.

## Memory

| What | PSS | Own |
|---|---|---|
| the runtime alone | 33 MB | |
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
| camera preview, 720p at 30 | about 50 % of one core; half of it is resizing on the processor |
| screen sharing | 43 to 46 % of one core, the same reason |

## Apps that opened with a correct first screen

Fossify Notes, Fossify Gallery, NewPipe, Mastodon, Markor, K-9 Mail, Organic Maps, Breezy Weather, F-Droid, Tasks, KeePassDX, Aegis, AntennaPod, VLC,
Shattered Pixel Dungeon, Telegram, WhatsApp. Later rounds added Fossify Music, Open Camera, Binary Eye and ScreenStream.

## Not measured

**Graphics buffers are missing from every memory figure above.** On a computer whose chip uses the main memory they are real memory: three pictures of 1920 × 1080 are 25 MB. M8.1 counts them.

A real speaker, microphone, camera or screen; anything after signing in; battery life; an AMD or NVIDIA chip; any other distribution; hours of use.
