# Decisions

**Decided** was settled by the owner. **Proposed** is what the plan assumes; the owner can change it, and the last column says
when it starts to be expensive to change.

| | Question | State | Choice and reason | Decide before |
|---|---|---|---|---|
| D0 | Goal | Decided | Android 17, a translator and never an emulator, as light as possible, several apps in windows, standalone on any Linux, KiteOS integration later | |
| D1 | Where Android's own files come from | **Decided 2027-01-01** | Google's own ready-made build, `aosp_cf_x86_64_only_phone`, number 17174557 (see below), for development and for users. **Each user's computer fetches it from Google itself**; no package of ours holds any of it. Nothing is compiled and nothing rented. The weak points are in the comparison below; building it ourselves stays the way back | |
| D2 | Licence | Proposed | MIT, like KiteOS. Apache-2.0 would match Android and adds a patent grant | first public push |
| D3 | Public or private repository | Decided 2026-12-30 | Public: `github.com/iwankurnia/kite-droid`. Nothing personal goes into it, pictures and logs included | |
| D4 | Who owns the window | **Decided by test (M2.1, 2026-12-31)** | The desktop side, with GTK 4, one process for all apps. From Python, GTK shows another process's graphics buffers 60 times a second at 1080p, none lost, for 4 to 7 % of one core on Wayland and X11 (MEASUREMENTS.md). A Wayland client inside the app would save a step, but hands the app the display socket and needs a second solution for X11 | M2.2 |
| D5 | Languages | Proposed | Java in the runtime, C for the two native parts, Python on the desktop side. Python parses what an untrusted app sends without memory faults, and the proof's helper needed 16 to 20 MB. M2.1: a bare Python window showing pictures has 51 to 75 MB of its own, most of it GTK's and the chip driver's. Look at it again if M8 shows it matters | M2.2 |
| D6 | Sandbox | Proposed | bubblewrap, a seccomp filter, `pasta` for the network, a systemd scope for limits where systemd exists | M3.2 |
| D7 | First computers | Proposed | x86-64 with FSGSBASE (Intel from 2012, AMD from Zen 1 at the latest), Mesa drivers, glibc 2.36 or later, kernel 5.9 or later. NVIDIA's own driver falls back to drawing on the processor at first. Tested on Debian 13, Ubuntu 24.04, current Fedora and Arch | M2 |
| D8 | Packages | Proposed | .deb and a plain archive first, then RPM and AUR. No Flatpak: our box cannot be started safely inside another one | M10 |
| D9 | Where permissions are stored | Proposed | Our own file per app under `$XDG_DATA_HOME/kite-droid`. On KiteOS the desktop's store, so Settings shows them | M6.1 |
| D10 | microG | Proposed | Optional, off at first, chosen per app. Never presented as Google's own services | M11 |
| D11 | ARM translator | Proposed | Teto (open source, based on Google's Berberis, Apache-2.0), a separate optional download | M12 |
| D12 | Certified device | Decided | Never imitated | |
| D13 | Lower memory | Decided | Planned as its own milestone (M8), measured before and after each step | |
| D14 | How light is light enough | **Proposed, needs the owner** | Six real apps in 600 MB together, 100 MB each (948 and 158 in the proof). M8.1 shows whether that is realistic | M8.2 |
| D15 | One shared parent process | Open | Saves memory, but all apps then share one memory layout, as on a phone. Decided on the figures of M8.3 | M8.4 |
| D16 | Which H.264, HEVC and AAC decoders may be shipped | **Proposed, needs the owner** | FFmpeg 7.1 (LGPL-2.1) and dav1d 1.5.0 (BSD-2) decode on the processor; VA-API on the chip. Whether shipping these decoders is acceptable, and which ones, is the owner's call before a release | M5.3 |

## D1: the ways to get Android, compared (30 December 2026)

| Way | Cost | For development | For a release |
|---|---|---|---|
| **Google's ready-made build** from its public build server | nothing | **Yes.** Android 17, clean, no closed parts, no TV edition. Three real apps ran on it | Not cleared: the server's page links only to Google's general terms, which forbid passing software on except where an open-source licence says otherwise. Old builds are also deleted |
| Build it on a rented machine | about 0.38 euro an hour for 16 processors and 64 GB; a full build should take 2 to 5 hours, our estimate | not needed | The way back: we know what is in it and may pass it on |
| Free GitHub machines | nothing | no | No: 16 GB of memory and 14 GB of disk, where Android asks for 64 and 400 |
| The owner's laptop | nothing | no | No: 8 GB of memory, 82 GB of free disk |
| **Each user's computer downloads Google's build** | nothing | - | **Chosen by the owner, 2027-01-01.** We pass nothing on. It breaks when Google deletes the build, so M9.3 prepares for that; the terms are between each user and Google, and do not clearly speak of daily use |
| The Android 17 image of Google's SDK (`system-images;android-37.2;default;x86_64`) | nothing | not tried | **To be tried in M9.1a**, the owner's word of 2027-01-01. Kept for years, with checksums. The SDK may not be passed on, but its open-source parts follow their own licences alone (SDK licence 3.4, 3.5); Tinydroid ships a cut-down Android 11 image on that reading |
| Google's system images for testing (GSI), on the developer site | nothing | not tried | No: the terms have to be accepted by each person and allow testing apps only, though open-source parts keep their own licences. Read on 2027-01-01 |
| The community build of the proof (WayDroid-ATV) | nothing | no longer needed | No: one person's build |

What was checked about Google's build: Android 17, API 37.2, security patch of December 2026. `art`, `frameworks/base`, `frameworks/native` and `bionic` have exactly the commits of the public tag
`android-17.0.0_r2`; the other projects were not compared. Its file list holds no Widevine, no Google apps and no ARM translator (it claims ARM64 support, but has nothing for it). It comes with
`manifest_17174557.xml` (every project's commit) and `sbom/sbom.spdx.json` (a list of its parts).

Prices are those of Hetzner's CCX43 on that day, without tax. Its 360 GB disk is below Google's 400: use a checkout without history, or add a volume.

## How to add one

Next number, one row. If it changes an earlier decision, keep the old row, mark it "Replaced by Dn" and say why.
