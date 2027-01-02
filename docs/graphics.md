# How Android draws with the desktop's graphics chip

Android's renderer and the app's own drawing call Android's `libEGL` and `libGLESv2`. Under those sits our driver, which
passes the calls to the desktop's Mesa over [the bridge](bridge.md). What is drawn lands in memory that another process can
show without copying it. Built in M2.4; the code is `runtime/native/`, and `graphics.h` names every part.

```
ViewRootImpl -> hwui -> Android's libEGL -> libGLES_kitedroid.so -> egl_driver.c -> bridge -> Mesa -> chip
                 |                                                      |
                 +-> Surface -> BufferQueue -> native_window.c <- buffers.c (GBM)
```

| File | Its job |
|---|---|
| `egl_entry.c` | the library Android's loader opens because of `ro.hardware.egl`; it only asks for functions |
| `egl_driver.c` | displays, contexts, surfaces, images, fences, and the few GL calls that must know about our surfaces |
| `egl_config.c` | the list of configurations Android may choose from |
| `buffers.c` | takes the place of the phone's buffer allocator: GBM buffers with a chip, sealed shared memory without |
| `native_window.c` | a real Android `Surface` whose finished pictures come to us |
| `layers.c` | `BLASTBufferQueue`'s native methods: every window of Android's draws into one of those |
| `window.c` | what `SurfaceControl` asks SurfaceFlinger for |

## Choices

- **Mesa has no window system here.** The display is Mesa's surfaceless one, and every surface Android sees is a framebuffer
  object of ours over a buffer. So `glBindFramebuffer(0)` binds that object, and asking what is bound answers 0. This is what
  T14 is about: Mesa loses drawing on a second pbuffer.
- **Upside down.** OpenGL's first row is the lowest, a picture's the uppermost. `GL_MESA_framebuffer_flip_y` turns it while
  drawing, at no cost.
- **The queue is Android's own** (`AImageReader`'s), not a home-made one: `lockCanvas`, cameras, video and an app's C code all
  expect a real one, and T18's fixed places come right by themselves. Three buffers: two may be with us, one is drawn into.
- **A picture is never dropped.** The queue of a reader throws the older one away when the reader is slow. A dequeue timeout,
  however long, makes the drawing side wait instead (T85).
- **A fence goes with each picture**, so nobody waits on the processor. Who shows it waits for the fence or gives it to the chip.
- **A picture inside a window is a layer** beside the window's own, in the same `present`, so the two never come apart and nothing is
  copied. Its buffer goes back when the desktop says `released`. Whoever draws waits one frame at most for room (T99).
- **`SurfaceControl` and its transactions do nothing.** The objects are real, because Android keeps and compares them; where a window
  lies is the window service's to say. The render thread is not told of either, or it would wait for SurfaceFlinger's word on
  when each picture was shown.
- **Without a chip** nothing of this runs: Android draws on the processor, into the same queues.

## What it does not do

- **OpenGL ES 1:** a very old app that uses it gets no context.
- **YUV buffers** are plain memory in NV12 (M6.2): the camera fills them and `ImageReader` reads them. The chip cannot draw from them.
- **Where Mesa is not the driver** (NVIDIA's own), nothing here was tried.
- The render thread's timer (T17) goes on until the desktop's frames reach it (M2.6). It runs only while something moves.
- Mesa keeps compiled shaders in `/data/mesa`, at most 64 MB. In a box this is `data/shaders` in the app's own folder, so they are there at its next start; under `kd run` it ends with the container.
