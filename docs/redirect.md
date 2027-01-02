# Redirecting native calls (M5.1)

Android's media code calls native functions that have nothing to call here (no codec service, no audio HAL). We answer them ourselves. There are two kinds of call, and each has its own way.

## Library functions: `kd_redirect_library` (`runtime/native/redirect.c`)

A 5-byte relative `jmp` (`e9 rel32`) at the function's first byte, to a 16-byte slot (`jmp *0(%rip)`, then the address) in a small table mapped within 2 GB of the library. T20: a 12-byte jump over a function 8 bytes long destroys its neighbour.

Everything is checked before the first byte is written, so a refusal changes nothing:

| Refused | Why |
|---|---|
| library not loaded | found by file name in `dl_iterate_phdr` |
| name not exported, or not a function | looked up in the dynamic symbol table |
| shorter than 5 bytes | `st_size` of the symbol |
| another symbol starts inside the first 5 bytes | every defined symbol is compared |
| the same function twice in one request | two entries, one jump |
| no room for the table within 2 GB | the kernel places a hint; the distance is checked |

The reason names the function: `kd_short: it is only 3 bytes long, the jump needs 5`.

In use: `Replace.cameraService` silences the look for a phone maker's camera settings in `libcamera_client.so` (T202).

Code pages are never writable and runnable together: the table is mapped read-write, filled, then made read-execute; a function's page is made read-write for the 5 bytes and at once read-execute again. **The caller guarantees there is one thread**: nothing here locks. Call it before the app's own code runs.

Facts found while writing it:
- Bionic's linker leaves `d_ptr` of `DT_SYMTAB`, `DT_STRTAB` and the hash tables as the file has them. The load bias is added by us.
- The symbol count is not stored. `DT_HASH` has it; with only `DT_GNU_HASH` the last chain is walked to its end (bit 0 set).
- Only symbols that are exported can be found. A hidden function has to be reached another way: **prefer hooking by symbol order** (a library of ours loaded first) where the caller goes through the linker; the jump is for calls that do not.

## Java natives: `kd_redirect_natives` and `Replace`

`RegisterNatives` on Android's class, from a table of `{name, signature, function}`. The table is made at build time by `tools/native_calls.py` from the real Android classes (the jar javac compiles against) and our compiled classes. `runtime/java/nativecalls/targets.txt` pairs an Android class with our Java class; for every native method of the Android class the generator writes a C function of the same JNI shape that calls the static method of the same name and shape in our class (the Android object or class first), or answers 0/nothing where our class has no such method. No signatures are built at run time.

`runtime/java/build.py` runs the generator beside the Java classes, into `$(BUILD)/native_calls.c`, and `runtime/native/Makefile` compiles it into `libkd_redirect.so`. `Replace.install(SomeAndroidClass.class)` (`runtime/java/org/kitedroid/nativecalls/Replace.java`) hands the class to the generated `Java_org_kitedroid_nativecalls_Replace_replace`, which finds the table by class, looks up our methods once, and calls `kd_redirect_natives`. Call it before the app's own code runs, while there is one thread.

`@CriticalNative` methods are called with the raw C ABI (no `JNIEnv`, no receiver), so the generator refuses a class that has one (e.g. `android.os.SystemClock`) with its name instead of crashing at run time. `@FastNative` methods keep the JNI ABI and are fine. `runtime/native/include/jni.h` declares the few JNI types and function-table places our native code uses, by hand, so Android's `jni.h` never reaches this side.

## Test

`tests/runtime/native/redirect_test.c` with `redirect_fixture.c`: two functions 8 bytes apart are replaced, called, and their neighbours called too; a 3-byte function, one with a symbol 2 bytes in, a name twice, a missing name and an unloaded library are refused by name, and a refused request leaves the valid entries unchanged. Making the jump 12 bytes long makes the test crash.

`tests/runtime/test_native_calls.py` runs inside Android: it compiles a small answers class, generates a table for `android.media.PublicFormatUtils` from the real class, builds a test `libkd_redirect.so`, calls `Replace.install`, and calls the Android class's own native methods through reflection: the answered ones return our values, an unanswered one returns 0.
