# M5: Sound and video

What the proof did, rebuilt cleanly: PipeWire for sound, the chip for video, FFmpeg's decoders for the rest.

## M5.1 Redirecting native calls
Status: done
Needs: M2.2
Model: Opus
Proof: route.h, ndk.h, Ndk.java, Gl.java (`quiet`, `sound`, `route`)

**Goal** One careful mechanism for replacing Java's native methods and exported library functions.

**Read** T20

**Files** `runtime/native/redirect.c`, `redirect.h`, `runtime/java/org/kitedroid/nativecalls/Replace.java`, `tests/runtime/native/redirect_test.c`, `docs/redirect.md`

**Do**
1. Java natives: `RegisterNatives` on Android's class with functions that call a Java class of ours of the same shape. A table generated at build time from the real classes (M0.4), not signatures built at run time.
2. Library functions: a 5-byte jump to a table near by. Check first that the function is long enough and that nothing else starts inside those 5 bytes (symbol table); refuse otherwise.
3. Do it once, before the app's own code runs, while there is one thread. Code pages are never writable and runnable at the same time.
4. Prefer hooking by symbol order (a library of ours loaded earlier) where the caller goes through the linker; use the jump only for calls that do not.

**Done when** the test replaces two functions 8 bytes apart and calls both and their neighbours; a too short function is refused with its name.

## M5.2 Sound out
Status: done
Needs: M5.1, M3.5
Model: Sonnet, then review
Proof: kite_sound.c, sound.h, Gl.java (`sounds`), Effects.java

**Goal** `AudioTrack`, `SoundPool`, AAudio and OpenSL ES play through PipeWire, one stream each, named after the app.

**Read** T7, T31, T33

**Files** `host/kitedroid/door/sound.py`, `bridge/sound.c`, `runtime/java/org/kitedroid/media/Track.java`, `Pool.java`, `Effects.java`, `services/AudioHandler.java`, `runtime/native/aaudio.c`, `runtime/native/opensl.c`, `tests/desk/test_sound.py`

**Do**
1. The app writes into memory it shares with the helper, which plays it. (At first it got a PipeWire connection of its own, which could not be made safe: T190.)
2. `AudioTrack` in both modes, all its rates and formats, position and time stamps right to 1 ms, pause, flush, stop, volume.
3. Sound focus between apps (M7 adds the helper's part): granted now.
4. AAudio with callbacks; OpenSL ES's player with a buffer queue. OpenSL ES was not in the proof: many older games need it.
5. An idle track closes its stream after 3 seconds, so the speaker can sleep.
6. The desktop's volume control shows the app's name and icon.

**Watch out** The callback runs on PipeWire's real-time thread: no Java there, no lock, no memory allocation. Move data through a ring buffer.

**Done when** 10 s of a 440 Hz tone recorded from the silent speaker has no gap and the right pitch at 8, 44.1, 48 and 96 kHz; Pixel Dungeon's music is heard; CPU while silent is 0 %.

## M5.3 Decoders
Status: done
Needs: M5.1, M2.7
Model: Opus
Proof: kite_media.c, Codec.java, Codecs.java, Facts.java

**Goal** `MediaCodec` decodes H.264, HEVC, VP8, VP9 and AV1 on the chip where it can, on the processor otherwise, and MP3, AAC, FLAC, Vorbis and Opus.

**Read** Android's `MediaCodec` state picture and its asynchronous mode; T21

**Files** `bridge/media/` (`decode.c`, `chip.c`, `frames.c`), `tools/container/media.Dockerfile`, `runtime/java/org/kitedroid/media/Codec.java`, `CodecList.java`, `CodecFacts.java`, `tests/runtime/test_codecs.py`

**Do**
1. Build a slim FFmpeg from a **pinned** source with only these decoders, LGPL options, no network, no encoders; plus dav1d. Keep the build script and licences beside the result.
2. States, buffers, format changes, flush, end of stream and `releaseOutputBuffer` at a given time, in both modes; `BufferInfo` exact.
3. From the chip to the app's surface without a copy (VA-API surface → buffer → layer). AV1 on the chip as well (the proof used the processor only).
4. The capability list says what this chip really does (`vaQueryConfigProfiles`), and sizes and rates it can keep up with.
5. To byte buffers when the app asks for them: NV12 as `YUV_420_888`.

**Watch out** Broken streams are normal: every input is fuzzed for a while (`tests/fuzz/`), and a decoder fault must not end more than the app. Which H.264, HEVC and AAC decoders may be shipped is a question for the owner before a release: note it in DECISIONS.

**Done when** made-up films in each format: right pictures (checked by number codes in the film), right count, seeking lands on the right one; 1080p60 H.264 on the chip with none late and under 20 % of one core.

## M5.4 Reading files and playing them
Status: open (all built; VLC plays the flash film with no sound, docs/media.md "Known faults")
Needs: M5.2, M5.3
Model: Sonnet, then review
Proof: Reader.java, Player.java, Media.java

**Goal** `MediaExtractor`, `MediaPlayer`, `MediaMetadataRetriever` and thumbnails.

**Read** T32, T36

**Files** `runtime/java/org/kitedroid/media/Extractor.java`, `Player.java`, `Metadata.java`, `services/MediaMetricsHandler.java`, `tests/desk/test_player.py`

**Do**
1. Reading from an open file, an offset in a file, and a `MediaDataSource`. Tracks, formats with codec data, sample times, seeking modes.
2. `MediaPlayer` with every state and callback, seeking, looping, speed, internet addresses (http and HLS), and playlists of several sound tracks and subtitles (text formats).
3. Sync follows the sound's clock.
4. Titles, artist, cover, length and rotation.

**Watch out** The proof did not play internet addresses. Reading happens in the app's process: use Android's own HTTP client there, not FFmpeg's.

**Done when** flash and beep films: picture and sound under 20 ms apart in `MediaPlayer`, VLC and Fossify Gallery; Fossify Music plays with title and cover; a local HLS stream plays.

## M5.5 The native media interfaces
Status: open (all built; which decoder VLC gets, chip or processor, is not seen in its log)
Needs: M5.3
Model: Sonnet, then review
Proof: Ndk.java, ndk.h

**Goal** `AMediaCodec`, `AMediaExtractor`, `AMediaFormat`, `AImageReader` and `AHardwareBuffer` for apps in C and C++.

**Files** `runtime/native/ndk_media.c`, `ndk_image.c`, `tests/runtime/native/ndk_media_test.c`

**Do** Generate the thin parts from a table (name, Java method, parameters). Keep handles in a checked table, so that a wrong or freed one gives an error instead of a crash. Asynchronous callbacks come on a thread of ours.

**Done when** the native test decodes a film to a surface and to memory; VLC uses the chip (its log says which decoder).

## M5.6 Encoders and recording
Status: done
Needs: M5.3
Model: Opus
Proof: - (not done in the proof)

**Goal** Voice messages and videos can be recorded: AAC and Opus sound, H.264 video on the chip.

**Read** Android's `MediaRecorder`, `MediaMuxer` and `MediaCodec.createInputSurface`

**Files** `bridge/media/encode.c`, `runtime/java/org/kitedroid/media/Encoder.java`, `Muxer.java`, `Recorder.java`, `tests/runtime/test_encode.py`

**Do**
1. Sound first: Opus (libopus) and AAC (FFmpeg's own), then `MediaMuxer` for MP4, WebM and OGG, then `MediaRecorder` for sound.
2. Video with VA-API; input from a surface without a copy. Without a chip that encodes: say there is no encoder. No GPL encoder (x264).

**Done when** a recorded made-up tone and film play correctly in `ffprobe` and in VLC; a 10 s 720p recording drops no picture.
