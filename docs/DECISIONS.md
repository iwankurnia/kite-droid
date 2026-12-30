# Decisions

**Decided** was settled by the owner. **Proposed** is what the plan assumes; the owner can change it, and the last column says
when it starts to be expensive to change.

| | Question | State | Choice and reason | Decide before |
|---|---|---|---|---|
| D0 | Goal | Decided | Android 17, a translator and never an emulator, as light as possible, several apps in windows, standalone on any Linux, KiteOS integration later | |
| D1 | Where Android's own files come from | **Proposed, needs the owner** | Develop with the community build used in the proof (WayDroid-ATV, 2026-10-17). Release only with files we build ourselves from Google's public source, tag `android-17.0.0_r2`. Google asks for 400 GB of free disk and 64 GB of memory for a full build, more than the owner's laptop has, so it needs a rented machine or another computer | M9 |
| D2 | Licence | Proposed | MIT, like KiteOS. Apache-2.0 would match Android and adds a patent grant | first public push |
| D3 | Public or private repository | Decided 2026-12-30 | Public: `github.com/iwankurnia/kite-droid`. Nothing personal goes into it, pictures and logs included | |
| D4 | Who owns the window | Proposed | The desktop side, with GTK 4, one process for all apps. A Wayland client inside the app would save a step, but hands the app the display socket and needs a second solution for X11 | M2.2 |
| D5 | Languages | Proposed | Java in the runtime, C for the two native parts, Python on the desktop side. Python parses what an untrusted app sends without memory faults, and the proof's helper needed 16 to 20 MB. Look at it again if M8 shows it matters | M2.2 |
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

## How to add one

Next number, one row. If it changes an earlier decision, keep the old row, mark it "Replaced by Dn" and say why.
