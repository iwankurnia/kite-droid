# How Android decodes films and sound

`MediaCodec` decodes H.264, HEVC, VP8, VP9 and AV1, and MP3, AAC, FLAC, Vorbis and Opus. Video goes to the graphics
chip where it can decode it (VA-API), on the processor otherwise; sound always on the processor. Built in M5.3; the
code is in `bridge/media/`, `tools/container/build-media.sh`, `tools/container/media.Dockerfile` and
`runtime/java/org/kitedroid/media/`.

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

## Measured

1080p60 H.264, 60 frames of 1920x1080, in the build container with the render node passed in:

| | wall | CPU of one core | frames on the chip |
|---|---|---|---|
| processor | 0.073 s | 0.199 s | 0 |
| chip | 0.071 s | 0.014 s | 60 |

## Open question for the owner

Which H.264, HEVC and AAC decoders may be shipped is a question for the owner before a release: see D16 in
[DECISIONS.md](DECISIONS.md).
