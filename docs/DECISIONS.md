# Decisions

**Decided** was settled by the owner. **Proposed** is what the plan assumes; the owner can change it, and the last column says
when it starts to be expensive to change.

| | Question | State | Choice and reason | Decide before |
|---|---|---|---|---|
| D0 | Goal | Decided | Android 17, a translator and never an emulator, as light as possible, several apps in windows, standalone on any Linux, KiteOS integration later | |
| D1 | Where Android's own files come from | **Decided 2027-01-01** | Google's own ready-made build, `aosp_cf_x86_64_only_phone`, number 17174557 (see below), for development and for users. **Each user's computer fetches it from Google itself**; no package of ours holds any of it. Nothing is compiled and nothing rented. The weak points are in the comparison below; building it ourselves stays the way back | |
| D2 | Licence | **Decided 2027-01-02** | MIT, like KiteOS (`LICENSE`, in every package). Apache-2.0 would have matched Android and added a patent grant | first public push |
| D3 | Public or private repository | Decided 2026-12-30 | Public: `github.com/iwankurnia/kite-droid`. Nothing personal goes into it, pictures and logs included | |
| D4 | Who owns the window | **Decided by test (M2.1, 2026-12-31)** | The desktop side, with GTK 4, one process for all apps. From Python, GTK shows another process's graphics buffers 60 times a second at 1080p, none lost, for 4 to 7 % of one core on Wayland and X11 (MEASUREMENTS.md). A Wayland client inside the app would save a step, but hands the app the display socket and needs a second solution for X11 | M2.2 |
| D5 | Languages | Proposed | Java in the runtime, C for the two native parts, Python on the desktop side. Python parses what an untrusted app sends without memory faults, and the proof's helper needed 16 to 20 MB. M2.1: a bare Python window showing pictures has 51 to 75 MB of its own, most of it GTK's and the chip driver's. Look at it again if M8 shows it matters | M2.2 |
| D6 | Sandbox | Proposed | bubblewrap, a seccomp filter, `pasta` for the network, a systemd scope for limits where systemd exists | M3.2 |
| D7 | First computers | Proposed | x86-64 with FSGSBASE (Intel from 2012, AMD from Zen 1 at the latest), Mesa drivers, glibc 2.36 or later, kernel 5.9 or later. NVIDIA's own driver falls back to drawing on the processor at first. Tested on Debian 13, Ubuntu 24.04, current Fedora and Arch | M2 |
| D8 | Packages | Proposed | .deb and a plain archive first, then RPM and AUR. No Flatpak: our box cannot be started safely inside another one | M10 |
| D9 | Where permissions are stored | Proposed | Our own file per app under `$XDG_DATA_HOME/kite-droid`. On KiteOS the desktop's store, so Settings shows them | M6.1 |
| D10 | microG | Replaced by D17 | Optional, off at first, chosen per app. Never presented as Google's own services | M11 |
| D11 | ARM translator | Proposed | Teto (open source, based on Google's Berberis, Apache-2.0), a separate optional download | M12 |
| D12 | Certified device | Decided | Never imitated | |
| D13 | Lower memory | Decided | Planned as its own milestone (M8), measured before and after each step | |
| D14 | How light is light enough | **Proposed, needs the owner** | Six real apps in 600 MB together, 100 MB each (948 and 158 in the proof). M8.1 shows whether that is realistic | M8.2 |
| D15 | One shared parent process | Open | Saves memory, but all apps then share one memory layout, as on a phone. Decided on the figures of M8.3 | M8.4 |
| D16 | Which H.264, HEVC and AAC decoders may be shipped | **Decided 2027-01-02** | The H.264, HEVC and AAC decoders and encoders we have now are shipped, in FFmpeg 7.1 under LGPL-2.1 (dav1d 1.5.0, BSD-2, beside it), with FFmpeg's source beside every release. The patent question was put to the owner; `packaging/NOTICE` says that these formats are covered by patents in some countries | M5.3 |
| D17 | microG comes with kite-droid | **Decided 2027-01-02** (the owner, passed on by the starting session); replaces D10 | By default all of the stack microG publishes, ready after installing. It waits for M11.1's three conditions. Conditions [below](#d17-microg-comes-with-kite-droid) | M11.3 |

## D1: the ways to get Android, compared (30 December 2026)

| Way | Cost | For development | For a release |
|---|---|---|---|
| **Google's ready-made build** from its public build server | nothing | **Yes.** Android 17, clean, no closed parts, no TV edition. Three real apps ran on it | Not cleared: the server's page links only to Google's general terms, which forbid passing software on except where an open-source licence says otherwise. Old builds are also deleted |
| Build it on a rented machine | about 0.38 euro an hour for 16 processors and 64 GB; a full build should take 2 to 5 hours, our estimate | not needed | The way back: we know what is in it and may pass it on |
| Free GitHub machines | nothing | no | No: 16 GB of memory and 14 GB of disk, where Android asks for 64 and 400 |
| The owner's laptop | nothing | no | No: 8 GB of memory, 82 GB of free disk |
| **Each user's computer downloads Google's build** | nothing | - | **Chosen by the owner, 2027-01-01.** We pass nothing on. It breaks when Google deletes the build, so M9.3 prepares for that; the terms are between each user and Google, and do not clearly speak of daily use |
| The Android 17 image of Google's SDK (`system-images;android-37.2;default;x86_64`) | nothing | not tried | **Tried in M9.1a (2027-01-02): it works.** Not for our package; a possible second place to fetch from. See below |
| Google's system images for testing (GSI), on the developer site | nothing | not tried | No: the terms have to be accepted by each person and allow testing apps only, though open-source parts keep their own licences. Read on 2027-01-01 |
| The community build of the proof (WayDroid-ATV) | nothing | no longer needed | No: one person's build |

What was checked about Google's build: Android 17, API 37.2, security patch of December 2026. `art`, `frameworks/base`, `frameworks/native` and `bionic` have exactly the commits of the public tag
`android-17.0.0_r2`; the other projects were not compared. Its file list holds no Widevine, no Google apps and no ARM translator (it claims ARM64 support, but has nothing for it). It comes with
`manifest_17174557.xml` (every project's commit) and `sbom/sbom.spdx.json` (a list of its parts).

Prices are those of Hetzner's CCX43 on that day, without tax. Its 360 GB disk is below Google's 400: use a checkout without history, or add a volume.

## D1: the SDK image, tried (M9.1a, 2027-01-02)

`system-images;android-37.2;default;x86_64`, revision 8, 1,122,332,599 bytes, pinned as `android-dev.sdk-image` (never fetched unasked). The owner accepted the Android SDK licence for this test.

**It works.** Unpacked like the present build, our code builds against it, `ApiCheck` finds every reference and hidden handle inside it, and the test app runs in a window on the desktop
(`kd test app_window`: 12 passed, 2 known failures). Nothing of ours had to change, with or without `system_ext` in the tree. The full test run on it is still to come.

| | Build server (17174557) | SDK image (17096306) |
|---|---|---|
| Android | 17, API 37.2, `userdebug`, test keys | the same |
| Security patch | 2026-12-05 | 2026-11-05, a month older |
| Apps' processors | `x86_64`, `arm64-v8a` claimed | `x86_64` only |
| Java classes (109 jars) | | 106 the same; `framework`, `services` and the connectivity module differ by a few generated classes, as an older build would |
| Libraries, fonts, modules | | the same fonts and 38 modules; without the virtual machine module's libraries, three more media libraries, one of the emulator's |
| Web view | | **the same file**, byte for byte |
| Layout | two file system images in a zip | a disk image: partition table, Android's `super`, then `system`, `system_ext`, `product`, `vendor`; kernel and `vendor` for the emulator |
| Commits and parts list | `manifest.xml`, `sbom.spdx.json` | **neither**: which source it was built from cannot be told |
| How long it stays | old builds are deleted | Google keeps SDK packages for years |

Emulator-only parts are in `vendor` (not taken) and `system_ext` (emulator apps, launcher, settings, two scripts); the present tree has none of them and nothing of ours asks for them.
No Google apps, Widevine or ARM translator were found by file name.

### Licences, from the image's own notices

A reading, **not legal advice**. The notices (`etc/NOTICE.xml.gz` in each partition) name a licence text for each file; the texts were sorted by a script, not read one by one.

- **What we would keep** (`system`, its modules, the web view): mostly Apache-2.0, MIT, BSD, ISC, Unicode and OFL (fonts). The build server's build shows the same.
- **GPL or LGPL**, about 70 files (`e2fsprogs`, `iptables`, `iproute2`, `f2fs-tools`, some hyphenation tables and libraries): they may be passed on **only with their source**, and without a list of commits we
  cannot name the exact source. MPL: 5 files, the same condition for those files.
- **Not clearly open source:** `libdng_sdk.so` (Adobe's DNG SDK licence: free to distribute, but who sells a product with it must indemnify Adobe).
- **Not named by any notice:** the web view (`product/app/webview`, no entry and no licence file inside the package), 120 certificates in `etc/security/cacerts`, 33 Rust libraries (`*.dylib.so`), about
  30 other programs and settings files. The build server's build has the same gaps, but its parts list (`sbom.spdx.json`) may fill some: not checked.
- In `system_ext` and `product` apps (not kept), the notices include the Android SDK licence itself.

The SDK licence (`android-sdk-license`, dated 16 January 2019, in <https://dl.google.com/android/repository/sys-img/android/sys-img2-5.xml>):

> 3.4 "... Except to the extent required by applicable third party licenses, you may not copy (except for backup purposes), modify, adapt, redistribute, [...] any part of the SDK."
>
> 3.5 "Use, reproduction and distribution of components of the SDK licensed under an open source software license are governed solely by the terms of that open source software license and not the License Agreement."

Two more that matter to a person who fetches it: 3.1 licenses the SDK "solely to develop applications for compatible implementations of Android", and 3.2 forbids using it to develop for "non-compatible implementations
of Android". What is open source is free of both (3.5); what is not, or not clearly, is used daily outside what 3.1 allows. 1.1 counts the Android system files as part of the SDK.

### For and against

- **In our package:** for: no download, no dependence on Google. Against: the GPL sources cannot be named, the web view and other files have no notice, and 3.4 covers whatever is not clearly open source.
- **Fetched from the SDK by each computer:** for: a fixed address that stays, Google's own list of checksums, 0.2 GB less to fetch than about 1.35 GB. Against: each person accepts the SDK licence, whose 3.1 is
  narrower than the build server's page; older patches; no commit list; unpacking a disk image must be written.
- **Fetched from the build server** (present choice): newer, documented to the commit; will be deleted.

**All tests, 2027-01-02:** the whole `kd test` passes on the SDK image as on ours, but for one alarm that rang 1.1 s late instead of within 1 s while every part ran at once; alone it passes.

**Recommendation:** keep D1 as it is. Do not put the SDK image's files in our package. Keep the SDK image as the place to turn to when Google deletes the build (M9.3), asking each person to accept its licence.
The owner kept D1 on 2027-01-01, before this test; what it found gives no reason to change it.

## D17: microG comes with kite-droid

The owner's words, 2 January 2027: "by default make our kite-droid include all microg stack". What goes with it:

1. **The official release files, unmodified:** Services, the Companion, and the Services Framework proxy if the current release still needs it. Signature checked, version and SHA-256 in `platform/pins.toml`,
   fetched when a package is built, never in this repository.
2. **Licences first.** Each part is checked for being passed on and added to `packaging/NOTICE` and `tools/licences.py`. A part that may not be passed on is left out, and we say so.
3. **It costs nothing until needed.** It starts when an app asks for Google's services, ends by the rules of [life.md](life.md), and makes no connection to Google before. Measured: the same memory, wake-ups and traffic as
   without it while no such app runs.
4. **Google's signature is shown for microG's own pinned packages alone,** decided on the desktop's side by their signing key, never by what an app says. A test shows another app refused.
5. **Certification stays off and is never faked** (D12). No sign-in with Google in any test; signing in is the person's own choice, in microG's settings.
6. **The person can switch it off or remove it** (`kite-droid settings`). Apps then see a phone without Google's services.

## How to add one

Next number, one row. If it changes an earlier decision, keep the old row, mark it "Replaced by Dn" and say why.
