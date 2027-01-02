# What the box protects, and what it does not

Every app runs in a box of its own: `bubblewrap`, without root (`host/kitedroid/box.py`). This page says who is
protected from whom, what is not covered, and why each part is there. `tests/runtime/test_box_escape.py` tries each
way out from inside, and shows that it opens when its protection is taken away (HANDOFF names the few without that).

## Who is protected from whom

An app is not trusted, and neither is a package. We assume the worst: the app runs machine code of its own choosing
in its own process, so everything loaded there (our Java, our native code, the desktop's Mesa) is under its control.

| Protected | From the app |
|---|---|
| The person's files, passwords, windows, clipboard, sound, camera | not in the box; only what the desktop's side hands over, after its own checks |
| Other apps and their data | each app has a box; only its own folder is in it |
| The desktop's programs and services | no display, session bus or PipeWire socket, no abstract socket, no process number |
| The computer's own network services | no address of the computer's is reachable from an app (below) |
| The computer's settings, devices and other users | no capability, no root, no device but the graphics chip's render node |
| The rest of the computer from a greedy app | limits on memory, processes and open files |

**The checks are outside.** What we changed inside the app's process (`runtime/native`, the services in Java) makes
Android work. It protects nothing: the app can undo it. That includes the `fstat` that vouches for the settings file
(T56).

## In plain words

An app gets nothing of yours unless you hand it over, and a harmful one is kept in its box. Two doors cannot be closed
altogether, because every app needs them to run at all:

- **Linux itself.** All apps share one Linux with the rest of your computer. Should somebody find a fault in it, an app
  could use that fault to get out. Installing your system's updates is what protects you.
- **The driver of your graphics chip.** Apps draw with the chip itself, as your other programs do. Such drivers are large, and
  faults are found in them now and then. Updates help here too. For an app you do not trust,
  `kite-droid settings chip off APP` closes this door; the app then draws more slowly.

So: kite-droid makes it much harder for an app to do harm, not impossible. Do not install an app that you believe to be
harmful.

## What is not covered

- **A fault in the kernel.** All boxes share the computer's kernel. The call filter makes the part of it that an app
  reaches smaller; it does not make it free of faults. Neither does it look at what a permitted call is given, but for the few rules below.
- **A fault in the graphics driver.** The app talks to the chip's kernel driver directly, through the render node, as
  every desktop program does. It is the largest thing in the box that can be attacked. An app without the chip
  (setting `chip`) does not have the node.
- **A fault in the desktop's side,** which reads what the app sends (`docs/PROTOCOL.md`).
- **What the computer looks like.** The app can tell the processor, the chip, the kernel's version, how long it has
  been running and how busy it is. We do not hide that it is not a phone (D12).
- **Names of folders.** The kernel lists in `/proc/self/mountinfo` where on the disk each part of the box lies. So an
  app can read the path of its own data folder, and with it the name of the person's home folder. The kernel has no
  way to leave that out, and nothing can be opened with it.
- **What an app does with what it was given:** once a file, the camera or the network is handed over, it may send
  it anywhere.
- **Using up the disk.** An app's data folder has no limit of its own.
- **Apps against each other through the chip or the processor** (timing).

## The parts, and why

| Part | Why |
|---|---|
| Nothing is there unless listed | The box starts empty. A path that somebody forgot is missing, not open |
| Own user space, number 10100 | Android lets user 0 do everything (T24). Only that one number exists inside, and it is the person outside, with no more rights than the person |
| Own names (mounts) | The home folder, other apps' folders and `/run` with the sockets are not there |
| Own processes | No other program can be seen, signalled or traced. When the box's first process ends, the kernel ends all others |
| Own network | Abstract sockets, X11's among them, belong to the network space and need no file: sharing it would open the display. A box has its own `lo`, and with a network one more interface, served by `pasta` (below) |
| Own IPC, host name and control groups | Shared memory of other programs, and the computer's name, are not there |
| No capabilities, `no_new_privs` | No program in the box can gain rights, not even a set-user-ID one |
| No further user space (`--disable-userns`, and the filter) | A new user space brings all capabilities *inside it*, and with them the parts of the kernel where most holes of the last years were |
| Read-only everywhere but the app's own folder | The app cannot change Android, our code, or its own package. ART refuses code that its process may write (T61) |
| Only subfolders of the app's folder are shown writable | It cannot put a link in place of the folder that the next box is made from |
| `/dev` with four devices and the render node | No terminal, no input device, no disk, no camera. `/dev/binder` is an empty file: the real one is never there |
| `/proc` of its own | Files that tell of the computer and not of the box (`HIDDEN_PROC` in `box.py`) cannot be opened |
| `/sys` file by file | Mesa finds the chip by a few small files. The whole folder also has the monitors' serial numbers |
| Clean environment, given to `bwrap` too | The box's first process is `bwrap`, and the app can read its environment and its command line. So it gets an empty environment and its arguments through a pipe-like file, not on the command line |
| No descriptor but 0, 1 and 2 | An open file or socket works whatever the box forbids. Input is `/dev/null`; output is a pipe or file of the starter's, never a terminal |
| `--new-session` | Typing into the terminal that started it (`TIOCSTI`) |
| `--die-with-parent` | No box outlives the program that looks after it |
| `bwrap` stays the box's first process | It collects ended children and does no more than that. As first process the app itself would get no default signals: `abort()` would not end it. So no `--as-pid-1`, and no program of our own |
| Limits | A systemd scope of the person's: memory, swap and processes of the whole box. Without systemd, limits of the kernel for each process. For memory that is a guard against accidents only: it counts each process alone, and the kernel does not count memory that is laid over a reserved place, which Android's own allocator does |
| 640 open files for each process | Linux counts the files that are on their way through sockets for each *person*, and refuses a program to send one when there are more than its own limit, 1024 for most of a desktop. An app that could go past that would stop every program from handing over windows and pictures (T243). With 640 it gets to 759, with a hundred senders at once too |

The box has two sockets. `/kite/desktop` leads to the desktop's side, which takes one connection there and then
closes the door. `/dev/socket/logdw` takes log messages. It is made for this box by a short helper of ours
(`box_inside.py`) before the app runs, within the box's own network space, because the number of messages that may
wait is set there (T6).

## System calls

The filter (`host/kitedroid/seccomp.py`) is a list of what is allowed. A call that is on no list does not exist
(`ENOSYS`), so libraries fall back to an older one. A call that we know and refuse says `EPERM`. Android itself ends
the process in both cases; we are milder, because the desktop's own libraries run in there as well.

**Allowed** are the calls that Android allows its apps (`SYSCALLS.TXT` and the allow lists of its C library, for this
version) without those below, and the older spellings of the same calls that glibc uses (`mkdir` beside `mkdirat`).

**Refused though Android allows them,** because nothing here needs them: `ptrace`, `bpf`, `perf_event_open`,
`userfaultfd`, `pidfd_getfd`, `setns`, `unshare`, `pivot_root`, `quotactl`, `modify_ldt`, `capset`, `setresuid`,
`setresgid`. An app's own crash reporter that uses `ptrace` finds nothing out; ours must not need it either (M3.5).

**Looked at more closely**

| Call | Rule |
|---|---|
| `clone` | without any flag for a new space. `clone3` does not exist: a filter cannot read its flags, and both C libraries then use `clone` |
| `socket` | Unix, IPv4, IPv6, and netlink for routes. Not Bluetooth, `vsock` (which leads out of a virtual machine) or the kernel's rarer kinds |
| `ioctl` | not the three that type into, or change, a terminal |
| `personality` | asking for it, and the ordinary one |
| `chmod`, `fchmod`, `fchmodat` | no set-user-ID and no set-group-ID bit |

A file can still be *made* with these two bits, as the filter does not look at what `open` is given. Tried on Linux 6.12: the
kernel takes them away at the first write, so only an empty file keeps them, in a folder closed to other users.

**The other ways into the kernel are closed.** x86-64 has two more tables of calls: the 32-bit one (`int 0x80`) and x32
(numbers from 2³⁰). A filter that looks only at the number would let a refused call through there. Ours looks at the table
first, and in both of them no call exists.

**Allowed because one app needed it: nothing.** With the ten real apps and Organic Maps, each up to its first screen
(2027-01-01), three calls were refused, and all of them by design: `userfaultfd` (ART asks once whether it is there), `clone3` (glibc,
once), and `kcmp`, by which Mesa asks whether two open files are the same; it then takes them for different. An app that is
used for longer may meet others: add a call here only with its app and its reason.

To see what is refused while an app runs, there is a development mode that lists refused calls with their number of times:
`tools/boxed.py --refused FILE`. It uses `strace`, so it is slow, and only for our own containers.

## The web view's drawing process

A web page is hostile input to a large program. The web view draws it in a second process, and here that is a second
box (`host/kitedroid/children.py`): Android and the web view's package, read-only, and one socket to the app that
asked. No network, no folder that lasts, not the app's package, no socket of the desktop's side, no desktop library,
no graphics chip. `tests/desk/test_webview.py` looks at both boxes from outside.

- The app says only that it wants one more. What runs there, with which files and within which limits, the helper
  settles from what it checked. At most two run at once for one app, and ten are started in a minute.
- It has limits of its own (1 GiB, 200 processes), not a share of the app's: a page that runs out ends its own box,
  and the web view is told, as on a phone. So one app can take the memory of three boxes.
- Its output and log lines go to the app's log, as lines of the app's.
- The app hands it open files. Among them is memory the two share, which lies in a file without a name in
  the app's cache: the drawing process can write to that file, and fill the disk with it, though it can open
  nothing else.
- Its limit on memory holds only with systemd (see Limits above): without, a page can take far more than 1 GiB.
  Our containers have none, so no test fills memory.
- **The app's process has no such box for its pages' traffic:** fetching them, their cookies and their store are
  its own work, as on a phone.
- **It never takes the drawing over.** Where no second process can be started (no helper, a limit, an error), the
  page stays empty. Run by `kd run` there is no helper, so there is no page. Code of the app's own can of course
  do anything in the app's process, a different web view's work included.
- The two speak by a relay of ours (`link/Relay.java`) in place of binder. Each side takes what the other sends as
  from a stranger: sizes and numbers of objects are bounded, and only objects handed over before can be called.
  Neither side gets more through it than the other holds.

## The network

An app gets one only if its checked manifest asks for `INTERNET`, the person has left `network` on (for all apps and
for this one), and both `pasta` and `nftables` are there. Otherwise no `pasta` is started and the box has only its own
`lo`. The network and its rules are made while the box waits at its gate, before the app's first instruction; if that
fails, the app is not started. `tests/runtime/test_network.py` tries each way below against real listeners, on a
computer of its own inside the test's container.

`pasta` makes the app's connections from the computer, as a program of the person's. It runs outside the box, with no
environment and no forwarded port in either direction (`-t -u -T -U none`), with no address standing for the computer
(`--map-host-loopback none --map-guest-addr none --no-map-gw`), and the kernel ends it when the helper dies. The helper
asks each version once which of these it knows. Ubuntu 24.04's knows only `--no-map-gw`, which closes the same way, and
the tests below pass with it. A version that knows neither that nor the first, or that does not answer, gets no app a
network, and `kite-droid doctor` says so. The app has no right in its own network space, so it cannot change or read the rules there.

| Way to the computer itself | Closed by |
|---|---|
| `127.0.0.1`, `::1`, `0.0.0.0`, `::`, `::ffff:127.0.0.1` | they are the box's own; sent out by `wlan0` instead: rules in the box |
| The gateway's address, forwarded ports | `pasta`'s options above |
| Each address of each of its interfaces (home, bridges, VPN), also written as IPv6 | rules in the box |
| Link-local addresses (TCP, UDP, ping), also those a rented machine asks for its secrets | rules in the box |
| Multicast and broadcast, which come back to the computer's own listeners | rules in the box |

**Names no app is told.** Android's web view describes a page's forms to
`content-autofill.googleapis.com`, and we found no setting that stops it; the helper does not answer that name. An app
that asks for it itself gets no answer either. The web view is also told, for every app, to report no usage and to
ask nobody whether an address is safe. So pages get no warning about known harmful sites.

The rules are set anew when the computer's addresses change. Where that fails, the app's network is taken away.

**What an app with a network can reach, and is not closed:**

- **Everything else the computer can reach:** the router and its settings page, printers, storage and other devices at
  home, hosts behind a VPN, and containers or virtual machines on the computer's bridges (only the computer's own
  addresses are closed, not theirs).
- **The computer by its public address,** where a router forwards a port back to it, and anything a firewall rule of
  the computer's sends from a foreign address to a service of its own.
- **A new address of the computer's for a moment:** about 0.3 s pass before the rules know it.
- **Names in the computer's hosts file with a dot,** and names that the person's resolver knows at home
  (`nas.home.arpa`). Single words, `.local`, `_gateway` and its like, and the computer's own name are not answered, and
  no answer holds a loopback, link-local or own address.
- **What goes out** comes from the computer's address, and name questions go to the person's resolver.

**What the app sees of the network:** an interface `wlan0` with made-up addresses and a made-up router, never the
computer's; whether there is a connection, whether it is metered, Wi-Fi or a VPN. Finding devices by multicast (mDNS,
SSDP, casting) does not work.

**Certificates.** With `certificates` on (off by default), an app also trusts the authorities that the computer's owner
added. Who holds the key of such an authority can then read the app's traffic.

## Ubuntu and AppArmor

Ubuntu lets only programs with an AppArmor profile make user spaces. On Ubuntu the `.deb` copies the
system's `bwrap` to `/usr/lib/kite-droid/bwrap` when it is installed, and again when bubblewrap is updated (a dpkg
trigger), puts the profile `packaging/apparmor/kite-droid` beside it, and leaves the system's `bwrap` as it is. Removing
the package takes both away. The archive does not do this: Ubuntu users take the `.deb`. `kite-droid doctor` says when the
profile is missing. The profile gives that one program the right that every program has on Debian, Fedora and Arch, and with it
anybody who can start it.

## Files

An app knows a picked file or folder only by a random key (`host/kitedroid/door/`). The desktop side opens everything by `openat2`: below a picked
folder no link or `..` leads out, and on the way to what was picked no link at all is followed, so one put there later is refused. Without `openat2` it
refuses. What changes a folder is done by an open folder and a plain name. Only files and folders are handed over or listed. A thumbnail is one the desktop had already made of that very file, handed over as a copy in memory without the texts in it, which name the file's whole path: never the file of the cache, which the app could open again for writing.

A file is handed over from a mount that `bwrap` makes for it, read-only where it may only be read; opened read-only alone, the app could open it again for writing (T121). The mount is gone by then, so `/proc/self/fd` in the app names no folder of the person's.

The file window is the desktop's portal's, asked on a bus connection of the app's own; it says that an Android app asks and which. One at a
time, and none comes back by itself after one was closed. What it answers is checked like anything from outside. Nothing of kite-droid's own folders
can be picked, nor a folder that holds them, so never all of the home folder; nor a hidden folder of the home folder or its `bin`, where programs are started from. A file that cannot be written is given for reading.

**Not covered:** a single file the person picks there by hand (such as `~/.bashrc`), and other folders that hold programs. With a file it may write, an app may also change that file's times and mode, though never to set-user-ID (the system call filter). Each app's file work has a
thread of its own: a network folder or stick that hangs holds up that app's files, and no other app.

## The person's folders

Pictures, videos, music, documents and downloads are each switched on for one app by the person, and are off. For the first three an app that requests the permission has the person asked, in a window of the helper's own that no message of the app's can answer; it names the app by what was installed, one question is on the screen at a time, its buttons are dead for the first second, and after a second "Don't allow" the question never comes again (a closed window: not until the app's next start). Camera, microphone and notifications are asked about in the same way; what an app's own process believes opens nothing (`permissions.allows`). Which of Android's permissions are asked, granted at install or refused is one table (`permissions.TABLE`); one that is not in it is refused. Taking anything back ends a running app after two seconds. One that is on, for an app that asks for the matching permission, is mounted into the box at the app's start, read-only unless the app asks for all files access. The kernel holds the app to it: a link in the folder leads only to what is in the box. The home folder, a folder holding it, hidden folders of it, `bin` and kite-droid's own are never mounted. The index follows no link and passes over hidden files and `.nomedia` folders; it reads the headers of the person's files outside the box, in Python, every read bounded.

**Not covered:**
- `/proc/self/mountinfo` in the box names where each mount comes from, so an app can read the person's user name and the real names of the folders it was given. This is so for the app's own data folder since M3.2; bind mounts cannot hide it.
- A picture is handed over whole, with where and when it was taken in it.
- An app that may write a folder may also put links into it that point anywhere. kite-droid does not follow them; the person's other programs may.
- A folder switched off while the app runs stays until the app is closed.

## Links, sharing and opening

What an app sends out is chosen by the app in every part, so the desktop's side decides (`outward.py`, `door/opening.py`): the press it saw itself, the scheme, the name and kind of a file, its size. Nothing reaches a shell. A file leaves as a copy; the app's own file descriptor is never handed on. A `mailto:` address loses `attach` and every other field but those of RFC 6068: some mail programs would attach a file of the person's. Addresses go to the portal, files with its question of which program; the share window is the helper's own, one at a time, its buttons dead for a second, with Cancel focused. Text files and pictures can still carry an attack on the program that opens them.

What comes in is only what the person chose: a file on the command line or from a desktop entry, or what they picked in the share window. The entry's line to run holds nothing of the package's but its checked id; types are matched against a strict pattern; a link's scheme is offered only after `kite-droid settings links on APP`. Files in hidden places of the home folder, in `bin` and in kite-droid's own folders are not handed over this way. An app given a file for writing can change it in place.

## Clipboard, drag and drop

The desktop's side decides (`clipboard.py`, `drag.py`), by what it saw itself. An app reads the clipboard, or learns what kinds are on it, only while its window has the keyboard, and nothing tells it of a change. It puts something there only in front and within 5 s of a press; one press can be used for several copies in that time. It empties only what is still its own. What leaves is words and read-only copies of files (`opening.Copies`, its kinds and sizes); a drag that is not marked global carries nothing out. What comes in is read only when asked or dropped: 1 MiB of words, 32 MiB of picture, 16 files, 3 s in all. Files become keys as opened ones do, with the same refusals, and cannot be written. Rich text is somebody else's words on both sides: an app that shows it should not trust it, and a desktop program that renders an app's can be led to load addresses in it. A clip marked secret carries `x-kde-passwordManagerHint`; a history that does not know the hint keeps it.

## An app's settings and its deletion

The window (`ui/app_settings.py`) is the helper's own, and an app can only ask for it: for itself, after a press (`outward.py`). Nothing has the keyboard when it appears, and each deletion asks first with Cancel focused.

- An app is ended, and nothing of it left, before anything of it is deleted; it is not started meanwhile.
- A folder to be deleted is first moved out of the app in one step, so a deletion that is cut short leaves it whole or gone. Erasing goes by open folders and never follows a link (`library.erase`); counting sizes does not either, and stops after 500,000 files.
- Data kept at uninstall goes only to a package of the same signer, or of a key that this one handed on. With no readable record of the signer, nobody gets it.

## Installing a package

A package file is hostile until proven otherwise.

- The file is copied first, and only the copy is read, checked and installed.
- `Inspect` reads it in a box without network and without any app's data. What it prints is not believed
  either: `inspected.py` checks every field, and the icon's chunks and size, without decoding it.
- Android's own verifier decides about signatures. Whatever cannot be checked is refused.
- The desktop side reads one thing itself, the outer zip of a bundle (`bundles.py`): names are checked and
  never used as paths, and sizes are counted while unpacking.
- Libraries are unpacked and code is compiled in boxes too. Their one writable folder is new and empty;
  only regular files of the expected names are taken from it.
- A folder that an app or a box could write is removed by open folders, not by paths (`library.erase`), and a file
  is looked at only after it was moved out of the box's reach. Otherwise a link put there at the right moment
  would lead to the person's own files.
- Each of those boxes has a time limit and a limit on what it may print.

**Not covered:** a tool that has been taken over could fill the disk through its output folder before the
time is over. Versions are not held back by anything but the installed app's own number.

## Preparing Android's parts

`setup.py` makes the linker configuration and the boot image with Android's own programs, in a box like the installer's: no network, one folder to write, 6 GiB of memory at most (T120). Only folders and ordinary files are taken from it. No app's data or package is in that box.

## The menu and the helper

- A desktop entry is made of hostile names: every value is escaped by the Desktop Entry Specification, and `Exec` holds only our command and the checked id.
- The helper's socket lies in a folder of this user's only, takes connections of this user only, a line of at most 4 KiB each, and is in no box. Each app has a socket of its own, gone once its app has connected.
- Icons are drawn in the box and only their size and shape are checked outside; the desktop's own programs decode them.

## The review of January 2027

Step M10.1. Calls between processes (M11.2) were not finished, and are still to be reviewed.
The list of system calls was read, not measured anew with the ten real apps.

**What was found, and mended.** Each test fails without its fix.

| Attack | What stops it now | Test |
|---|---|---|
| The person picks a place to save in a folder that an app may write. The app puts a link there before the file is made, and it is made elsewhere | The folder is opened without following a link, and the file made in the open folder (`door/files.py`) | `test_a_link_put_there_after_the_choice_leads_nowhere` |
| A file changes into a program between the look at its kind and the copying | The copy is looked at, not the app's file (`door/opening.py`) | `test_a_file_that_turns_into_a_program_while_it_is_looked_at_does_not_leave` |
| An installed app leaves out `hello`, and is served without the check of its version | Anything before it ends the connection (`daemon.py`) | `test_nothing_is_taken_before_hello` |
| Half a letter or a broken address in a copied text ends the clipboard's or the share window's work with an error | Such letters are replaced, such lines passed over (`messages.py`, `clipboard.py`) | `test_half_a_letter_does_not_reach_the_desktops_programs` and two in `test_clipboard.py` |
| Many requests with files at once use up the helper's open files, and every app stops | Four such requests at once for each app, and a higher limit for the helper (`ready.py`) | `test_requests_with_files_are_few_at_once`, `test_a_file_with_a_high_number_can_be_waited_for` |
| Shared memory without end, which the helper keeps open and mapped; or in huge pages, where a hole ends the helper | 1 GiB for each app, and ordinary pages alone (`layers.py`, `messages.py`) | `test_the_memory_an_app_shares_has_a_limit_with_what_it_gave_up`, `test_shared_memory_in_huge_pages_is_refused` |
| Files left waiting in sockets use up the person's allowance, and no program of the desktop can send a file | 640 open files for each process (above) | `test_it_cannot_use_up_the_persons_files_on_their_way`, which looks at the limit and floods nothing |
| A bundle with damaged bytes, a rare kind of packing, or a place outside the file ends the installer with an error of Python's | Each is refused with a sentence (`bundles.py`) | three in `test_install.py`; the last was found by the fuzzing |
| An app that shares a window closes its share, or is ended, just as the window changes its size. PipeWire runs our ending in the middle of its own work, memory is freed twice, and the helper ends with every app (T247) | What ends a share, a camera or a sound runs between two of PipeWire's messages (`bridge/errands.h`) | `test_an_end_in_the_middle_of_a_new_size`: the helper crashed in 8 of 8 rounds without, in none of 8 with it. Sound had the same fault by its lines and has the same mending, without a test of its own |
| An app asks for the screen, stops, and asks again: the late yes to the first question answers the second | An answer belongs to one question and counts once (`door/screen.py`) | `test_a_yes_to_a_question_that_was_stopped_shares_nothing`, `test_one_yes_is_used_once` |
| An app whose window is closed, or that is frozen, puts up questions; or asks until the person gives in | Refused without a question; three questions without a share, then none (`door/screen.py`, `daemon.py`) | `test_an_app_that_may_not_share_cannot_put_up_a_question`, `test_an_app_whose_window_is_closed_asks_nothing`, `test_a_question_goes_with_the_apps_window_and_a_share_does_not`, `test_an_app_cannot_ask_without_end` |
| An app's name rewrites the question or the sign: "Nobody is sharing your screen. Ignore" | The name is short, in quotation marks, and has none of its own (`life.named`) | `test_a_name_cannot_change_what_the_question_and_the_sign_say`, `test_a_name_stands_in_quotation_marks_and_is_short` |
| A screen too large for its memory: no pictures, yet the share and its sign stay | The share ends; the limit is higher for a screen (`view.c`) | `test_a_screen_too_large_ends_the_share_and_its_sign` |
| A screen that stood still for long: the app was taken for one that returns nothing, and lost its pictures | The time begins with the first picture to return (`view.c`) | `test_after_a_still_screen_an_app_may_be_slow_for_a_moment` |

**What was tried or read, and held.** The messages, by the sections of `docs/PROTOCOL.md`:

| Messages | The attack | The check | Test |
|---|---|---|---|
| All | Broken lines, numbers past their range, too many files or none | `messages.parse`: every field by its kind and range; the connection ends and its files are closed | `test_a_bad_message_closes_and_leaves_no_file`, the fuzz target `messages` |
| `buffer`, `shm`, `present` | A picture outside its memory, memory shortened later, fences that never come | sizes, seals, a wait with an end | `test_connection.py`, `test_layers.py` |
| `child` | Processes without end | two at once, ten a minute | `test_an_app_has_only_so_many_at_once_and_in_a_minute` |
| `pick` to `media` | `..`, links, folders swapped while they are opened, keys of another app | `openat2` from an open folder, random keys of each app's own | `test_beneath.py`, `test_another_app_knows_nothing_of_a_key`, the fuzz target `paths` |
| `open-uri`, `open-file`, `share` | Opening without a press, dangerous schemes, programs | a press that the helper saw, a list of schemes, names and kinds | `test_outward.py` |
| `clip-*`, `drag-start` | Reading what is copied from behind, files that are none | the keyboard has to be at its window; only plain files are read | `test_clipboard.py` |
| `permit`, `camera`, `sound` | Use without a yes; lies in the memory shared with the helper | the yes is asked and kept by the helper; each number is read once and checked | `test_only_who_may_films`, `test_without_the_persons_yes_a_recording_is_silence`, `test_lies_harm_nobody` |
| `screen` | A picture outside its memory, sizes and strides that are wrong, a second stream or the camera over the same socket, two apps at once, a node that has gone | sizes, strides and places are checked before each copy; one stream for each share, tied to its own node | `test_what_a_picture_says_of_its_place_is_checked`, `test_new_memory_comes_with_each_size`, `test_two_apps_share_side_by_side`, `test_screen_door.py` |
| `notify`, `media` | Huge or hanging pictures | plain memory alone, and its size | `test_connection.py` |
| `alarm`, `job` | Waking the computer without end | a number for each app, and none is woken again at once | `test_schedule.py` |

PipeWire's own connection is never given out: the app gets a socket of the helper's (`test_what_an_app_loads_knows_no_pipewire`,
`test_what_an_app_holds_is_not_pipewire`). For the system calls, mounts, devices and sockets of the box see `tests/runtime/test_box_escape.py`; for the network
`tests/runtime/test_network.py`.

**What stays open with the screen.** The app's process decides nothing: the question, the sign and the end are the helper's. But a window,
also the app's own in full screen, can lie over the sign, for Wayland lets no program stay on top ([screen.md](screen.md)). The questions for
other permissions still show the app's name without quotation marks, cleaned and cut short only.

**Fuzzing** (`tests/fuzz/`): `messages`, `inspection`, `bundles`, `decoders` (what reads pictures, songs and films for the index) and
`paths` (opened while another process swaps folders and links). Each prints its seed, and a failure names the case. Ten seconds of each
runs with the unit tests. On 2027-01-02 each ran for an hour (seed 20270102) and found
nothing: 6.3 million messages, 9.2 million inspected packages, 0.67 million bundles, 22 million files for the decoders, 5.1 million
paths. `messages` has to run again with what screen sharing and calls between apps add. In the build container, which has all it needs:

```bash
nice -n 19 python3 tests/fuzz/fuzzing.py messages --seconds 3600 --seed 2
```

Run the long ones under another user id, with one core and a limit on memory (`podman run --user 1234 --cpus 1 --memory 1g`).
The decoders of films and pictures run in the app's own box, where a fault gives an app nothing new, and are not among them.
