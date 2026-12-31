# The bridge between the two C libraries

Android's libraries use Bionic; the desktop's Mesa, libva and PipeWire use glibc. The bridge lets a thread of the app call the
desktop's libraries inside the app's own process. Code: `runtime/native/bridge*` (Android's side), `bridge/host.c` (the desktop's).

## Why a plain call does not work

On x86-64 the processor's `FS` register points at the running thread's private data, and each C library lays that data out in its
own way: `errno`, the stack guard, locks, the lists of `malloc`, and every `__thread` variable. A glibc function that runs with
Bionic's `FS` reads and writes the wrong things, mostly without crashing at once. So `FS` has to change for the length of a call.
Processors with `FSGSBASE` do that in user mode in a few cycles; the kernel says so in bit 1 of `AT_HWCAP2` (Linux 5.9 or later,
Intel since 2012, AMD since 2015). Without it the bridge refuses to start and says why.

## Start

The bridge starts at the first `kd_bridge_find`, so when an app first draws or plays, never with the process.

1. Bionic's `sigaction` is redirected and the handlers that are already there are wrapped (see *Signals*).
2. The desktop's `ld.so`, shown at `/host/lib`, is mapped as the kernel would map it, and a stack is laid out as the kernel would.
3. A bare thread (`clone`, not `pthread_create`) starts in it, with all signals blocked. Bionic does not know this thread, so nothing
   that Bionic does "on all threads" waits for it.
4. `ld.so` loads `/host/kd_host` with the desktop's libc. Registration for restartable sequences is off
   (`glibc.pthread.rseq=0`), because the kernel allows one per thread and an Android thread has Bionic's (T23).
5. `kd_host` writes its functions into a structure both sides share, and then sleeps until a partner is asked for.

`hostlibs.py` finds the files for `/host` on the computer. The app sees those files and nothing else of the desktop.

`kd run` does not start any of this yet: the graphics driver (M2.4) is the first to ask for it.

## Partners

Every Android thread that makes a call gets a **partner**: a glibc thread that sleeps for ever and only lends its `FS` value, and with
it a complete set of glibc's private data. One Android thread keeps the same partner for its life, so a graphics context that is
current for the partner is current for that thread.

When the Android thread ends, `eglReleaseThread` is called through the bridge if EGL is loaded, and the partner goes back into a pool.
Partners never end; there are as many as there were calling threads at one time.

## One call

`kd_bridge_find` returns the address of a *stub*, 16 bytes that put the glibc function's address in `r10` and jump to
`kd_bridge_call` (`bridge_call.S`). Android calls the stub like any C function.

1. Take this thread's partner from `fs:0x18`, the slot that Bionic keeps for a graphics driver. Empty: get a partner first, with all
   argument registers kept.
2. Move the return address from the stack to the partner. The stack is now as the glibc function expects it, arguments
   on it included.
3. Keep the control words of the floating-point units (`MXCSR` and the x87 one) in the partner.
4. Set `FS` to the partner's value. Call the function, on the Android thread's own stack.
5. Find the partner through glibc's `FS`, put the control words and the return address back, set `FS` to the Android thread's. Results
   in `rax`, `rdx`, `xmm0`, `xmm1` and `st0` stay as they are.

| | in the partner | in Bionic's slot |
|---|---|---|
| before the first call | (no partner) | 0 |
| between calls | both `FS` values, return address 0 | the partner |
| during a call | both `FS` values, the return address, control words | the partner |
| after the thread's end | glibc's `FS` value; Android's is 0 | (gone) |

## Signals

A signal can arrive during a call. Android's handler then runs with glibc's `FS`, and the first thing it does with its thread's data
goes wrong. This is no rare case: a plain app (Fossify Notes) has ART's and Bionic's handlers for 13 signals, a crash inside the driver is one of them, and
apps bring crash reporters and profilers of their own.

Blocking signals for each call would take two system calls, more than the whole call may cost, and could not hold back a crash. So the
register is put right where the handler starts:

- Every handler is started by ours. It looks at `FS`: if it belongs to a partner that is lent, it sets the Android thread's value,
  calls the real handler, and puts the partner's value back. Any other value is left alone. What counts is the register itself, so
  this is right at each single instruction of a call.
- To get there, `sigaction` in Bionic itself is redirected. A preloaded function is not enough: ART's `libsigchain` looks Bionic's
  function up and installs its own handler with it. Whoever asks for the present handler gets the real one, not ours.
- glibc threads (partners, `kd_host`, the driver's workers) have all signals blocked, so the kernel gives none of Android's to them.
  `kd_host` puts its own `pthread_create` before glibc's to make sure of it.

## What was measured

A call that does next to nothing takes 11 ns. 64 threads made 20 million calls each with 100 signals a second, and a million each with
as many signals as the kernel took, without a wrong result. The numbers are in [MEASUREMENTS.md](MEASUREMENTS.md); `kd test bridge` repeats them.
`kd test distros` starts Mesa from Debian 13, Ubuntu 24.04, Fedora 43 and Arch inside Android.

## What must not happen

- **A call from a signal handler, or back into a call.** A partner holds one call. A second one stops the process at `ud2`, on purpose.
- **Handing one of Android's functions to a glibc library** as a callback: it would run with glibc's `FS`. Callbacks need a way back that
  does not exist yet; a driver extension that wants one must not be offered.
- **Leaving a call by `longjmp`** or by ending the thread inside it. The return never comes and the partner is lost.
- **Using the bridge after `fork`** in the child. The partners and `kd_host` are not there, and a lock of glibc's may be held for ever. `exec`
  is fine. A process that others are copied from must not have started the bridge.
- **Calling a glibc function directly**, or a Bionic one from `bridge/`. `errno` does not cross either: ask for it by a call.
- **`pthread_cancel` and `setuid` in glibc**: they send signals 32 and 33, which Bionic uses for other things.
- **Locks with priority inheritance**: the kernel compares the lock's owner with the real thread, and glibc writes the partner's number.
- **Installing a handler by a raw system call.** Our redirection does not see it. Go's runtime does this; no app was tried that has it.
