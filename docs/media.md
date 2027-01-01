# How Android decodes films and sound

`MediaCodec` decodes H.264, HEVC, VP8, VP9 and AV1, and MP3, AAC, FLAC, Vorbis and Opus. Video goes to the graphics
chip where it can decode it (VA-API), on the processor otherwise; sound always on the processor. `MediaExtractor`
reads films and songs, `MediaPlayer` plays them, `MediaMetadataRetriever` gives titles, covers and pictures. Apps
written in C and C++ get the same decoders and reader through `AMediaCodec`, `AMediaExtractor` and
`AMediaFormat`. Built in M5.3 to M5.5; the code is in `bridge/media/`, `tools/container/build-media.sh`,
`tools/container/media.Dockerfile`, `runtime/java/org/kitedroid/media/` and `runtime/native/ndk_*.c`.

```
app -> MediaCodec (Java) -> libkd_media.so (bridge/media) -> FFmpeg + dav1d on the processor
                                                          -> VA-API on the chip -> the app's surface
```

| File | Its job |
|---|---|
| `bridge/media/decode.c` | opening a decoder, sending data, getting frames, sound out, the list of codecs |
| `bridge/media/chip.c` | the chip's decoder and copier: what it can decode, its profiles and limits, a decoded surface into a window's buffer |
| `bridge/media/frames.c` | a frame into the app's bytes (NV12, I420, RGBA) and into a window's buffer |
| `runtime/native/codec.c` | Android's side: the native methods of `Codec.java` over the bridge, and a picture into an app's Surface |
| `runtime/native/media_jni.c` | `libmedia_jni.so`, a stand-in for Android's own: `MediaCodec`'s static initializer loads it, and it registers nothing over ours |
| `runtime/java/org/kitedroid/media/Codec.java` | `MediaCodec`'s native methods: states, buffers, format changes, flush, end of stream, timing |
| `runtime/java/org/kitedroid/media/CodecList.java` | `MediaCodecList`'s native methods: the codecs, the chip's first |
| `runtime/java/org/kitedroid/media/CodecFacts.java` | what each codec can do, as `MediaCodecInfo` tells it |
| `tools/container/build-media.sh` | builds the slim FFmpeg and dav1d from the pinned tarballs into `build/media` |
| `tools/container/media.Dockerfile` | the image that builds them and makes the test films (it has ffmpeg for that only) |
| `tests/runtime/make_films.py` | makes the made-up films: every picture carries its number as eight bars, the sound is a 440 Hz tone |
| `tests/runtime/test_codecs.py` | the decoder tests: right pictures, right count, flush, sound, the chip, damaged data |
| `tests/runtime/java/CodecTest.java` | the same path inside Android, as an app calls it: the list, a film to memory, a sound film, flush, end of stream |
| `tests/apps/codec/` | a test app that calls `MediaCodec` and `MediaCodecList` in a window; `tests/desk/test_codecs.py` checks what it logged |
| `bridge/media/demux.c` | the reader: a file or a range of it, or a `MediaDataSource`'s bytes, through FFmpeg's demuxers; tracks, formats with codec data, sample times, seeking, tags, cover |
| `runtime/native/extractor.c` | Android's side of `Extractor.java` over the bridge |
| `runtime/java/org/kitedroid/media/Extractor.java` | `MediaExtractor`'s native methods: sources (path, file with offset and length, `MediaDataSource`, internet address), tracks, formats, samples, seeking, tags, cover, file format |
| `runtime/java/org/kitedroid/media/Player.java` | `MediaPlayer`'s native methods: states and callbacks, prepare, start, pause, stop, seek, looping, speed, next player, volume; the playing loop: extractor, decoders, `AudioTrack`, picture following the sound's clock |
| `runtime/java/org/kitedroid/media/Metadata.java` | `MediaMetadataRetriever`'s native methods: tags, length, size, rotation, cover, a picture at a time or index, scaled, thumbnails |
| `tests/runtime/test_demux.py` | the reader's tests: films in mp4, mkv, ts and webm, songs in mp3, flac, m4a, vorbis and opus, tags, cover, a file inside a file, junk |
| `tests/runtime/java/ExtractorTest.java` | the same inside Android, as an app calls it: tracks and samples, seeking, a file with an offset, a `MediaDataSource`, an internet address and a playlist, junk |
| `tests/runtime/java/PlayerTest.java` | `MediaPlayer` inside Android: prepare, length and size, a file with an offset, a `MediaDataSource`, prepareAsync, a film with no sound to its end, volume, looping, reset, junk |
| `tests/runtime/java/MetadataTest.java` | `MediaMetadataRetriever` inside Android: title, artist, album, length and cover of songs, a film's size and length, pictures at a time and index, scaled, thumbnail, junk |
| `tests/apps/player/` | a test app that plays `flash.mp4` in a `SurfaceView`; `tests/desk/test_player.py` checks the flash and the beep are under 20 ms apart |
| `runtime/native/ndk_media.c` | the NDK's `AMediaFormat`, `AMediaExtractor` and `AMediaCodec` over the bridge: a checked table of handles, a pump and a thread for asynchronous callbacks, pictures into a window |
| `runtime/native/ndk_image.c` | loads Android's own `libmediandk.so` by path and fills the jumpers for everything we do not answer (`AImageReader`, `AImage`, `ACodec`, ...) |
| `runtime/native/ndk_calls.txt` | the table of NDK names and our functions; `tools/ndk_calls.py` makes the exported C functions and the assembly jumpers from it |
| `tests/runtime/native/ndk_media_test.c` | the native test: a film to memory and to an `AImageReader` window, asynchronous callbacks, sound, formats, bad handles |
| `tests/runtime/test_ndk_media.py` | the same inside Android, and the chip's decoder name on the chip |

## Choices

- **FFmpeg 7.1 and dav1d 1.5.0, pinned, LGPL only.** `platform/pins.toml` holds the versions and checksums;
  `tools/kd fetch` downloads them into `cache/downloads`, and `build-media.sh` unpacks and builds them with
  `--disable-everything`: decoders only, no encoders, no network, no programs, no GPL, no nonfree. dav1d (BSD-2) decodes
  AV1 on the processor; FFmpeg's own AV1 decoder is not built. The licences are copied beside the result
  (`build/bridge/licenses/`) with the build script that made it.
- **The chip is asked, not assumed.** `kd_media_chip()` asks VA-API for the profile's entry points
  (`vaQueryConfigEntrypoints`), `kd_media_profiles()` lists the profiles it really decodes, and `kd_media_limits()`
  reads the largest picture it takes. The decoder is opened with VA-API only when the chip says yes; otherwise the
  processor's decoder is used, and the app is told which by the frame's `on_chip` flag.
- **A picture on the chip stays on the chip.** A decoded VA-API surface goes to the window's buffer through VA-API's
  video processor (`kd_chip_show`), which also changes the size and the colours; the processor never reads the
  picture. Only when the app asks for bytes (`getBuffer`, `getImage`) is the surface brought down to memory.
- **One decoder per stream, one frame at a time.** `kd_media_send` takes one packet, `kd_media_get` returns one frame
  and says whether there is more (`EAGAIN`) or the stream has ended (`EOF`). `kd_media_flush` drops what is held and
  waits for the next keyframe. The Java side (`MediaCodec`) owns the states, the buffer pools and the timing.
- **The buffers are the codec's own.** Android's `MediaCodec` frees the `MemoryRef` behind a direct buffer it hands
  out when the codec takes it back (`queueInputBuffer`, `reset`, `stop`, `release`), so `codec.c` keeps the memory
  and gives Android a fresh view of it (`NewDirectByteBuffer`) for each buffer; `Codec.java` copies in and out.
  `MediaCodec`'s static initializer loads `libmedia_jni.so`, so `libkd_media_jni.so` (soname `libmedia_jni.so`) is
  preloaded with the other `libkd_*` libraries.
- **Damaged data is normal.** A decoder error is reported to the app (`-5` from `kd_media_send`, or a frame the
  decoder refuses); it never ends the process. `tests/runtime/test_codecs.py` feeds corrupted and random data to every
  decoder and then decodes a clean film to show the process still works. Fuzzing for an hour per target is M10.

## Reading and playing

- **Reading happens in the app's process.** `demux.c` opens FFmpeg's demuxer over a file descriptor (or a range of
  it), or over the bytes the app's `MediaDataSource` gives, and hands out tracks, formats with codec data, sample
  times and packets. An internet address (`http://`, `https://`) or a playlist (`.m3u8`, `.m3u`) is fetched first by
  the app's own `HttpURLConnection` into a temporary file in `/data` (the Android linker refuses `/tmp`, T57): an
  HLS playlist's segments are fetched one by one and joined into one `.ts` file, which the demuxer then reads.
  Subtitles (timed text) and playlists of several sound tracks are not implemented: the extractor and the player
  take the first audio and the first video track.
- **The player follows the sound's clock.** Audio is decoded and written to an `AudioTrack`; the track's heard
  position (`getPlaybackHeadPosition`, from the bridge's `kd_sound_heard`, which counts the pipe's delay) is the
  media clock, and a video frame is handed to the screen at its presentation time against that clock. Without
  sound the clock is the wall clock from when playing started. Measured on `flash.mp4` in the desktop container:
  the beep is heard 5.2 ms before the flash is shown, both times (the test's limit is 20 ms).
- **Android's own Java keeps the states.** `Player.java` answers the native methods and runs the playing loop on a
  thread of its own; the callbacks go through Android's `postEventFromNative`, which wants the player's
  `WeakReference` and a non-zero `mNativeContext` (otherwise its `EventHandler` drops every event).
- **A file descriptor is kept, not borrowed.** Android's `MediaPlayer.setDataSource(path)` opens a stream, passes
  its descriptor to `_setDataSource` and closes it at once, so the player duplicates the descriptor
  (`ParcelFileDescriptor.dup`) and closes its copy when the source changes or the player is released.
- **The retriever decodes one frame at a time.** A picture at a time seeks the video track, decodes forward to the
  frame wanted (the nearest key picture, or the nearest frame before the time for `OPTION_CLOSEST`), copies it out
  as RGBA and turns and scales it as asked; a song has no picture. Tags come from the container's metadata, the
  cover from its attached picture.
- **The show log is the app's to ask for.** `Player.java` logs each shown frame's presentation time and the time
  it was handed to the screen when the app sets the system property `kd.player.tell`; the test app does, and
  `tests/desk/test_player.py` compares those times with the recorded silent speaker.

## For apps in C and C++

- **Our library takes Android's name.** `libkd_ndk_media.so` has the soname `libmediandk.so` and is preloaded with
  the other `libkd_*` libraries, so an app's link to `libmediandk` finds ours first. `AMediaFormat`,
  `AMediaExtractor` and `AMediaCodec` are ours, over the same bridge as `Codec.java` and `Extractor.java`. Every
  other function of Android's `libmediandk.so` (`AImageReader`, `AImage`, `ACodec`, `AMediaMuxer`, `AMediaDrm`,
  ...) is handed on to Android's own library, loaded by its path in `ndk_image.c`; the jumpers are made by
  `tools/ndk_calls.py` from `runtime/native/ndk_calls.txt`. `AHardwareBuffer` is Android's own, from
  `libnativewindow.so`.
- **Handles are checked.** A format, extractor or codec is a small number (a slot and a generation) looked up in a
  table; a wrong or freed one gives `AMEDIA_ERROR_INVALID_OBJECT` (`-10004`), not a crash.
- **Callbacks come on our thread.** `AMediaCodec_setAsyncNotifyCallback` starts a thread of ours that pumps the
  decoder and calls the app's input, output, format and error callbacks without holding the codec's lock.
- **A window is connected before it is shown in.** Android's codec connects a surface as a media producer; ours
  does the same in `configure` and `setOutputSurface` (a window an app's EGL already connected answers an error
  and stays connected). A window from `AImageReader` has no producer connected until then.
- **What is not there yet:** encoders, `MediaMuxer`, `MediaDrm`, `MediaDataSource`, crypto and input surfaces
  answer `AMEDIA_ERROR_UNSUPPORTED` (M5.6 adds encoders and the muxer). Forwarding `AMediaMuxer` to Android's own
  would not understand our `AMediaFormat` handles, so an app mixing them would fail.

## Measured

1080p60 H.264, 60 frames of 1920x1080, in the build container with the render node passed in:

| | wall | CPU of one core | frames on the chip |
|---|---|---|---|
| processor | 0.073 s | 0.199 s | 0 |
| chip | 0.071 s | 0.014 s | 60 |

## Open question for the owner

Which H.264, HEVC and AAC decoders may be shipped is a question for the owner before a release: see D16 in
[DECISIONS.md](DECISIONS.md).
