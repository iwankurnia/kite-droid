# M12: ARM apps

Apps that contain ARM code only, through a translator: only the app's own native code is translated, never Android itself.

## M12.1 Building the translator ourselves
Status: open
Needs: M7.3
Model: Opus
Proof: scripts/fw.sh, over/public.libraries.txt, App.java (`LIBS`)

**Goal** Teto (Berberis, Apache-2.0) is built by us from pinned source, as a separate package.

**Read** DECISIONS D11; Android's native bridge interface (`art/libnativebridge/include/nativebridge/native_bridge.h`)

**Files** `platform/translator/`, `platform/pins.toml`, `docs/translator.md`

**Do**
1. Check again what the project's state and licence are. Berberis in AOSP itself translates RISC-V; Teto adds ARM64. If Teto has stopped, tell the owner before going on.
2. It needs ARM64 versions of Android's native libraries: build them in M9's build, or replace each by a wrapper that calls the x86-64 one. Which does the translator expect?
3. `-XX:NativeBridge=`, and the processor kind given to the runtime at start: the proof had to step in at one call, because Android's launcher normally passes it.

**Done when** a small ARM64 test app runs a sum, calls Java and is called back.

## M12.2 Using it
Status: open
Needs: M12.1
Model: Sonnet, then review
Proof: scripts/install2.sh

**Goal** Installing an ARM-only app offers the translator, and tells what it costs.

**Files** `host/kitedroid/install.py`, `host/kitedroid/box.py`, `tests/apps/known.toml`

**Do**
1. "This app is made for ARM processors. It will run slower and use more battery." Install the translator package with a yes.
2. Apps with x86-64 code never load it.
3. Graphics, sound and media calls from ARM code go to the same places as before (M2.7, M5.5); test each table of functions from ARM code.
4. 32-bit ARM apps are refused with a clear message.

**Done when** KOReader (ARM only) opens a book; ARM parts of Organic Maps draw its map; the figures (1.7 to 2.1 times slower in the proof) are measured again.

## M12.3 Self-made code and faults
Status: open
Needs: M12.2
Model: Opus
Proof: -

**Goal** Apps that make code while running, use signals, or run many threads work through the translator.

**Files** `tests/runtime/native/arm/`, `docs/translator.md`

**Do** Tests in ARM code for: code written and then run, signals, exceptions, thread-local data, atomic operations under load, large thread counts. Report faults to the project with small examples; carry a patch only when the fix is waiting there.

**Done when** the tests pass, or each failure is in `docs/translator.md` with the kind of app it breaks.
