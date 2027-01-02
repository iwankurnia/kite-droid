# How Android plays sound through the desktop's PipeWire

Android's `AudioTrack`, `SoundPool`, AAudio and OpenSL ES play through the desktop's PipeWire. Each stream is a PipeWire
playback stream named after the app, with the app's icon, so the desktop's volume control shows it. Built in M5.2; the code
is in `host/kitedroid/door/sound.py`, `bridge/sound.c`, `runtime/native/sound.c`, `aaudio.c`, `opensl.c`, and
`runtime/java/org/kitedroid/media/`.

```
in the app's box                                          | in the helper
app -> AudioTrack / SoundPool / AAudio / OpenSL ES        |
         |  Java (media/Track.java, Pool.java) or C       |
         v                                                |
   libkd_audio.so -> bridge -> libkd_sound.so  == shared memory ==  libkd_speaker.so -> PipeWire -> speaker
                                     \------ a socket: open, play, pause, close ------/
```

| File | Its job |
|---|---|
| `host/kitedroid/door/sound.py` | the door's `sound` request: gives one app its socket |
| `bridge/sound.c` | the app's side: writes into the shared memory. It does not know PipeWire |
| `bridge/speaker.c` | the desktop's side, in the helper: PipeWire streams that play from that memory |
| `bridge/sound_shared.h` | what the two say to each other |
| `runtime/native/sound.c` | the app's side: JNI for `Track`, and the C functions AAudio and OpenSL ES build on |
| `runtime/native/aaudio.c` | `libaaudio.so` for apps in C and C++: builders, streams, data callbacks |
| `runtime/native/opensl.c` | `libOpenSLES.so`: engine, output mix, audio player with a buffer queue |
| `runtime/java/org/kitedroid/media/Track.java` | `AudioTrack`'s native methods: both modes, all rates and formats |
| `runtime/java/org/kitedroid/media/Pool.java` | `SoundPool`: short sounds, WAV as it is and anything else through our decoders, a stream each |
| `runtime/java/org/kitedroid/media/Effects.java` | `AudioEffect`: accepted and remembered, they do nothing yet (T31) |
| `runtime/java/org/kitedroid/media/SystemAudio.java` | `AudioSystem`'s native methods: volume 10 of 15, 48 kHz stereo |
| `runtime/java/org/kitedroid/services/AudioHandler.java` | the audio service: focus granted, volume, ringer mode (T33) |

## Choices

- **An app has no connection to PipeWire.** The first build handed it one that was "allowed to play only". Attacked from the
  app's side (2027-01-02), that connection could record everything the computer played, as whoever may play to a speaker may
  also read its monitor; it told the person's user name and the computer's name; and it could give itself the right to see
  everything else, with that the microphone. PipeWire's permissions do not part these. So the helper plays, and the app only
  fills memory.
- **What the app writes is not trusted.** The memory is sealed, so it cannot be made smaller under the helper. Sizes, rates and
  the place in the ring are kept on the helper's side; what the app claims is taken once and checked. At most 64 streams and
  64 MB for an app, 50 new streams a second. `tests/desk/test_sound_door.py` is a hostile app.
- **The callback runs on PipeWire's real-time thread in the helper**: it only copies from the ring. The app's data callback
  (AAudio) or buffer queue (OpenSL ES) runs on a thread of the app's that fills the ring.
- **A stream with nothing to play for 3 s sleeps**, as of an app that was frozen; the next write wakes it.
- **The desktop moves the sound** to headphones that come later, as with any program of the person's.
- **One stream per track, closed when idle.** A track's stream is opened when it first plays and closed 3 s after it stops
  or pauses (`Track.IDLE_MS`), so the speaker can sleep.
- **Position and timestamps come from the stream.** `getPlaybackHeadPosition` and `getTimestamp` read how many frames the
  desktop has actually played (`kd_audio_heard`), not how many were written.
- **AAudio and OpenSL ES are ours by name.** `libkd_aaudio.so` and `libkd_opensl.so` carry the sonames `libaaudio.so` and
  `libOpenSLES.so` and are preloaded with the other `libkd_*` libraries, so an app's native code finds them before
  Android's own, which would look for a sound service that is not there.
- **Effects are accepted and remembered** (T31): refusing `DynamicsProcessing` makes VLC give up its whole sound output.
- **Focus is granted** (T33), and the greatest volume is 15, never 0.
- **The desktop's volume control shows the app's name and icon**: the stream's `application.name`, `media.name` and
  `node.description` are the app's label, and `application.icon-name` is `kite-droid-<app>` (the icon the desktop's menu
  uses).

## Recording (M6.3)

`AudioRecord`, AAudio input and `MediaRecorder`'s sound (camera films too) record through the same socket and the same kind of memory, turned round: the
helper writes the ring, the app reads it (`ASK_RECORD`; `media/Recording.java`, `Microphone.java`, `aaudio.c`, `bridge/speaker.c`).

- **The helper decides what is heard**, never the app: the microphone after the person's yes, else silence at the pace of sound. The app cannot tell.
- **Only the source the desktop has chosen**, named in full to PipeWire with fallback and moving switched off. Where the choice is a speaker or its
  monitor there is nothing to record from, and it is silence. A chosen source that is unplugged gives way to the one the desktop uses.
- **An app that is not seen hears nothing**, unless a foreground service of the microphone kind runs and the person lets it run in the background
  (a recorder, a call). A frozen or ended app never ([life.md](life.md)).
- A desktop's microphone sign shows the app's name while PipeWire records for it, and goes when the app stops or pauses.
- A call (`VOICE_COMMUNICATION`) is marked as one, so a desktop with echo cancelling can put it in the way. We choose no other source for it.
- A recording that reads late loses the newest sound, after half a second.

## What is not there yet

- OpenSL ES's recorder (`CreateAudioRecorder` answers "not supported"); nothing tested here has needed it.
- No decoders: apps hand us PCM; compressed formats wait for M5.3.
- Effects do nothing; volume is the desktop's own mixer, not Android's stream volumes.
