"""The box that an app runs in: `bubblewrap` with nothing in it but what is listed here.

docs/security.md says what each part is for. `arguments` turns a description into bubblewrap's words and
touches nothing; `start` runs it.
"""

import contextlib
import fcntl
import os
import platform
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import box_inside, certificates, freezer, network, seccomp
from .paths import Problem, check_app_id

# Android gives its first app this number, and number 0 may do everything (T24).
NUMBER = 10100
# Our own copy, which Ubuntu's AppArmor profile is for (packaging/apparmor/kite-droid).
OWN_BWRAP = Path("/usr/lib/kite-droid/bwrap")
INSIDE = Path(__file__).with_name("box_inside.py")

# Under /data: Android's linker refuses a library elsewhere (T57).
LIBRARIES = "/data/kitedroid"
JAR = "/kite/kite-droid.jar"
LINK = "/kite/desktop"
BOOT = "/data/boot"
# The web view's package, where Android's own list of providers would look for it.
WEB_VIEW = "/product/app/webview"
# Where Android's C library asks for names (names.py).
NAMES = "dnsproxyd"
# Loaded before Android's own; platform/start.sh says what each is for, and has the same list.
PRELOADED = (
    "crash",
    "binder",
    "memory",
    "window",
    "sensors",
    "bridge",
    "graphics",
    "audio",
    "aaudio",
    "opensl",
    "codec",
    "media_jni",
    "extractor",
    "ndk_media",
    "encode",
)
ENVIRONMENT = {
    "ANDROID_ROOT": "/system",
    "ANDROID_DATA": "/data",
    "ANDROID_ART_ROOT": "/apex/com.android.art",
    "ANDROID_I18N_ROOT": "/apex/com.android.i18n",
    "ANDROID_TZDATA_ROOT": "/apex/com.android.tzdata",
}
# As in platform/start.sh, which says why.
RUNTIME = (
    "/system/bin/app_process64",
    "-Xgc:CC",
    f"-Ximage:{BOOT}/boot.art",
    "-Xnorelocate",
    f"-Dkitedroid.boot.image={BOOT}/boot.art",
    "/system/bin",
)

# What Android calls shared storage, /sdcard to apps.
STORAGE = "/data/media/0"
# The app's own folder has these in it; the app sees them, and never the folder they lie in, so it cannot
# replace one by a link.
DATA = {
    "user": "/data/user/0",
    "user_de": "/data/user_de/0",
    # Its own part of what Android calls external storage: big downloads usually go there.
    "external": "/data/media/0/Android/data",
    "obb": "/data/media/0/Android/obb",
    "media": "/data/media/0/Android/media",
}
SHADERS = "shaders"
# The one folder outside its own that a box of ours may write, for installing (toolbox.py).
OUTPUT = "/data/out"

DEVICES = ("null", "zero", "random", "urandom")
# What is in the box's memory and not on a disk may take this much.
SCRATCH_BYTES = 64 * 1024 * 1024
# Bionic counts the processors here; without these files it says one.
PROCESSORS = ("online", "possible", "present")
# By these Mesa knows the chip. Not the folder: the monitors' serial numbers are in there too.
CHIP_FILES = ("vendor", "device", "subsystem_vendor", "subsystem_device", "revision", "class", "uevent")
# Files and folders of /proc that tell of the computer and not of the box. Android refuses most of them to
# apps too.
HIDDEN_PROC = (
    "cmdline", "config.gz", "consoles", "devices", "diskstats", "interrupts", "iomem", "ioports", "kallsyms",
    "kcore", "key-users", "keys", "kmsg", "locks", "modules", "mtrr", "partitions", "sched_debug", "slabinfo",
    "softirqs", "swaps", "sysrq-trigger", "timer_list", "vmallocinfo", "zoneinfo",
)  # fmt: skip
HIDDEN_PROC_FOLDERS = ("acpi", "asound", "bus", "driver", "dynamic_debug", "irq", "scsi", "sysvipc", "tty")

READY_SECONDS = 10


@dataclass(frozen=True)
class Limits:
    """For all of the box together with systemd, for each process without it."""

    memory: int = 2 * 1024**3
    # Threads count as processes.
    processes: int = 1000


@dataclass(frozen=True)
class Chip:
    """The graphics chip's render node, and what the kernel says of it."""

    node: Path
    number: str
    # The kind of its bus, and where the few files of CHIP_FILES lie.
    bus: str
    files: Mapping[str, Path]

    @classmethod
    def find(cls, node: Path) -> "Chip":
        about = os.stat(node)
        if not stat.S_ISCHR(about.st_mode):
            raise Problem(f"{node} is not a device. Look with `kite-droid doctor`.")
        number = f"{os.major(about.st_rdev)}:{os.minor(about.st_rdev)}"
        device = Path("/sys/dev/char", number, "device")
        files = {name: device / name for name in CHIP_FILES if (device / name).is_file()}
        return cls(node, number, os.path.basename(os.path.realpath(device / "subsystem")), files)


@dataclass(frozen=True)
class Box:
    app: str
    # Folders with Android's parts, and the one that platform/prepare.py made.
    system: Path
    apex: Path
    prepared: Path
    # Our classes and libraries for Android's side.
    jar: Path
    libraries: Path
    # The package: names under /data/app/<app>, and their files or folders.
    package: Mapping[str, Path]
    # The app's folder, with the subfolders of DATA; without it the box keeps nothing.
    data: Path | None
    # The desktop's libraries: names under /host, and their files (hostlibs.py).
    desktop: Mapping[str, Path] = field(default_factory=dict)
    # The app's own socket of the desktop's side.
    link: Path | None = None
    chip: Chip | None = None
    # Only for our own tools, never for an app: a folder that may be written, at OUTPUT.
    output: Path | None = None
    limits: Limits = Limits()
    # Whether the box gets a connection; without, it has only its own `lo`.
    network: bool = False
    # The folder with the web view's package; without it there are no web pages.
    web: Path | None = None
    # A folder of certificate authorities to be shown in place of Android's (certificates.py).
    certificates: Path | None = None
    settings: Mapping[str, str] = field(default_factory=dict)
    # The person's folders the app sees (door/media.py): where under Android's shared storage, to the folder
    # and whether it may be written. Nothing else of theirs is in the box.
    shared: Mapping[str, tuple[Path, bool]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        check_app_id(self.app)

    @property
    def package_folder(self) -> str:
        return f"/data/app/{self.app}"


def class_paths(prepared: Path) -> dict[str, str]:
    """BOOTCLASSPATH and DEX2OATBOOTCLASSPATH, as prepare.py wrote them."""
    lines = (prepared / "environment").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def environment(box: Box, paths: Mapping[str, str]) -> dict[str, str]:
    """All of it: nothing of the desktop's own environment goes in."""
    given = {**ENVIRONMENT, **paths, "CLASSPATH": JAR, "KD_NATIVE": LIBRARIES}
    given["LD_PRELOAD"] = ":".join(f"{LIBRARIES}/libkd_{name}.so" for name in PRELOADED)
    if box.link:
        given["KD_SOCKET"] = LINK
    return {**given, **box.settings}


def _sys(chip: Chip | None) -> list[str]:
    words = []
    for name in PROCESSORS:
        words += ["--ro-bind", f"/sys/devices/system/cpu/{name}", f"/sys/devices/system/cpu/{name}"]
    if chip:
        device = f"/sys/dev/char/{chip.number}/device"
        for name, file in chip.files.items():
            words += ["--ro-bind", str(file), f"{device}/{name}"]
        # Only the link's last word is read. The empty folder is how libdrm finds the node's name.
        words += ["--symlink", f"/sys/bus/{chip.bus}", f"{device}/subsystem"]
        words += ["--dir", f"{device}/drm/{chip.node.name}"]
    return words


def _dev(box: Box, sockets: Path) -> list[str]:
    words = ["--size", "65536", "--perms", "0755", "--tmpfs", "/dev"]
    for name in DEVICES:
        words += ["--dev-bind", f"/dev/{name}", f"/dev/{name}"]
    if box.chip:
        words += ["--dev-bind", str(box.chip.node), f"/dev/dri/{box.chip.node.name}"]
    words += ["--ro-bind", str(box.prepared / "properties"), "/dev/__properties__"]
    words += ["--ro-bind", str(sockets), "/dev/socket"]
    return words


def _data(box: Box) -> list[str]:
    words = ["--size", str(SCRATCH_BYTES), "--perms", "0755", "--tmpfs", "/data"]
    # Where the runtime keeps what it compiles; without it every start warns.
    words += ["--dir", "/data/dalvik-cache/x86_64"]
    words += ["--ro-bind", str(box.prepared / "boot"), BOOT]
    words += ["--ro-bind", str(box.libraries), LIBRARIES]
    for name, file in box.package.items():
        words += ["--ro-bind", str(file), f"{box.package_folder}/{name}"]
    for name, place in DATA.items() if box.data else ():
        words += ["--bind", str(box.data / name), f"{place}/{box.app}"]
    if box.data and box.chip:
        # Mesa's compiled shaders, kept for the app's next start.
        words += ["--bind", str(box.data / SHADERS), "/data/mesa"]
    # In this order a folder inside another lies over it.
    for place, (folder, write) in sorted(box.shared.items()):
        words += ["--bind-try" if write else "--ro-bind-try", str(folder), f"{STORAGE}/{place}"]
    if box.output:
        words += ["--bind", str(box.output), OUTPUT]
    return words


def arguments(
    box: Box,
    paths: Mapping[str, str],
    sockets: Path,
    gate: int,
    calls: int,
    hidden: Sequence[str] = (),
    hidden_folders: Sequence[str] = (),
) -> list[str]:
    """What bubblewrap is told. `sockets` is a folder made for this box, for the sockets that Android looks
    for in /dev/socket. `calls` is a descriptor with the filter for system calls.

    `gate` is one end of a pipe: bubblewrap copies what comes out of it, which is nothing, into /dev/binder,
    and so waits there until the pipe is closed. The sockets are made in the meantime, and the limits set."""
    words = ["--unshare-user", "--disable-userns", "--uid", str(NUMBER), "--gid", str(NUMBER)]
    words += ["--unshare-pid", "--unshare-ipc", "--unshare-net", "--unshare-cgroup-try"]
    words += ["--unshare-uts", "--hostname", "localhost"]
    words += ["--cap-drop", "ALL", "--new-session", "--die-with-parent"]
    words += ["--seccomp", str(calls)]
    for source, place in (
        (box.system, "/system"),
        (box.apex, "/apex"),
        *([(box.web, WEB_VIEW)] if box.web else []),
        (box.prepared / "linkerconfig", "/linkerconfig"),
        (box.jar, JAR),
    ):
        words += ["--ro-bind", str(source), place]
    if box.certificates:
        for part, place in certificates.PLACES.items():
            if (getattr(box, part) / place).is_dir():
                words += ["--ro-bind", str(box.certificates), f"/{part}/{place}"]
    if box.link:
        words += ["--ro-bind", str(box.link), LINK]
    for place, file in box.desktop.items():
        words += ["--ro-bind", str(file), f"/host/{place}"]
    words += _dev(box, sockets)
    words += _data(box)
    # The names by which apps know the shared storage.
    words += ["--symlink", STORAGE, "/sdcard", "--symlink", STORAGE, "/storage/emulated/0"]
    words += _sys(box.chip)
    words += ["--proc", "/proc"]
    for name in hidden:
        # A device where devices do not count: it is there, and does not open.
        words += ["--ro-bind", "/dev/null", f"/proc/{name}"]
    for name in hidden_folders:
        words += ["--tmpfs", f"/proc/{name}", "--remount-ro", f"/proc/{name}"]
    # Late, so that what has to be waited for is made while bubblewrap does the rest.
    words += ["--perms", "0444", "--file", str(gate), "/dev/binder"]
    words += ["--remount-ro", "/dev", "--remount-ro", "/"]
    words += ["--clearenv"]
    for name, value in environment(box, paths).items():
        words += ["--setenv", name, value]
    return [*words, "--chdir", "/"]


def bubblewrap() -> str:
    if OWN_BWRAP.is_file():
        return str(OWN_BWRAP)
    if found := shutil.which("bwrap"):
        return found
    raise Problem("bubblewrap is missing, and no app runs without its box. Install the package `bubblewrap`.")


def has_systemd(environment: Mapping[str, str] = os.environ) -> bool:
    """Is there a systemd of the person's that can make a scope?"""
    runtime = environment.get("XDG_RUNTIME_DIR", "")
    return bool(runtime and shutil.which("systemd-run") and Path(runtime, "systemd/private").is_socket())


def scope(app: str, limits: Limits, unit: str = "") -> list[str]:
    """The words before bubblewrap's that put it, and all it starts, under one limit. systemd-run becomes
    the program it starts, and `env -i` takes away what only systemd-run needed."""
    words = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--description=kite-droid: {app}"]
    words += [f"--property=MemoryMax={limits.memory}", f"--property=TasksMax={limits.processes}"]
    # Counted apart from memory: without it a greedy app fills the computer's swap instead.
    words += [f"--property=MemorySwapMax={limits.memory // 2}"]
    if unit:
        words += [f"--unit={unit}"]
    return [*words, "--", "env", "-i"]


def _kernel_limits(limits: Limits) -> list[str]:
    release = re.match(r"(\d+)\.(\d+)", platform.release())
    # Before 5.14 all of the person's processes were counted together, and the box could not start.
    counted = release and (int(release[1]), int(release[2])) >= (5, 14)
    return [str(limits.memory), str(limits.processes if counted else 0)]


def _in_memory(name: str, content: bytes) -> int:
    fd = os.memfd_create(name)
    os.write(fd, content)
    os.lseek(fd, 0, os.SEEK_SET)
    return fd


@dataclass
class Running:
    """A started box. `log` receives Android's log messages, one in each datagram. With a network, `names`
    takes the app's questions for names, `pasta` carries its connections
    and `first` is a process of the box."""

    process: subprocess.Popen
    log: socket.socket
    folder: tempfile.TemporaryDirectory
    first: int = 0
    names: socket.socket | None = None
    pasta: network.Pasta | None = None
    # The scope's name, "" without one, and the number of the box's process space.
    unit: str = ""
    space: int = 0
    held: freezer.Freezer | None = None

    def freeze(self) -> None:
        """Nothing in the box runs until `thaw`; `--die-with-parent` still ends it. Its network's carrier
        rests too: it wakes every second, and the app takes nothing anyway."""
        if self.process.poll() is not None:
            return
        self.held = self.held or freezer.Freezer(self.first, self.unit, self.space)
        self.held.freeze()
        if self.pasta:
            self.pasta.process.send_signal(signal.SIGSTOP)

    def thaw(self) -> None:
        """Safe to call at any time."""
        if self.held:
            self.held.thaw()
        if self.pasta:
            self.pasta.process.send_signal(signal.SIGCONT)

    def restrict(self, rules: str) -> None:
        """Sets the network's rules anew. Where that fails, the network goes: better none than an open one."""
        words = [sys.executable, "-I", "-S", str(INSIDE), "--rules", str(self.first)]
        try:
            subprocess.run(words, check=True, input=rules.encode(), capture_output=True, timeout=5, env={})
        except (OSError, subprocess.SubprocessError):
            self.cut()

    def cut(self) -> None:
        """Takes the network away; the app goes on without."""
        if self.pasta:
            self.pasta.close()

    def kill(self) -> None:
        """All of it at once. Safe to call when it has ended."""
        if self.process.poll() is None:
            # By itself the box would go only once `--die-with-parent` holds, which is late in its start.
            if self.first:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(self.first, signal.SIGKILL)
            _kill_group(self.process)

    def close(self) -> None:
        """Ends the box if it still runs. Safe to call twice."""
        self.kill()
        self.process.wait()
        if self.pasta:
            self.pasta.close()
        if self.names:
            self.names.close()
        self.log.close()
        self.folder.cleanup()


def make_data(folder: Path) -> None:
    # Closed to the computer's other users. The app can open the folders below to everybody and put a
    # set-user-ID program there, but not this one, which it never sees.
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    for name in (*DATA, SHADERS):
        Path(folder, name).mkdir(parents=True, exist_ok=True, mode=0o700)


def _kill_group(process: subprocess.Popen) -> None:
    """bubblewrap and the box it is still making, which leaves this group just before the app runs."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


def start(
    box: Box,
    command: Sequence[str],
    sockets: Path | None = None,
    prefix: Sequence[str] = (),
    change=lambda words: words,
    keep: Sequence[int] = (),
    **streams,
) -> Running:
    """Starts a command in the box, usually RUNTIME and a class with its arguments.

    Call it from a thread that lives as long as the box: `--die-with-parent` goes by the thread. `sockets` is
    the folder for the log's socket while the box runs. `prefix` goes before bubblewrap's own words. `change`
    is for the tests that take a protection away. The command gets the descriptors in `keep`, under the same
    numbers. `streams` are `stdout` and `stderr`: a pipe or a file, never a terminal."""
    if box.data:
        make_data(box.data)
    program = [*prefix, bubblewrap()]
    limits = ["0", "0"]
    outside: dict[str, str] = {}
    unit = ""
    if not has_systemd():
        limits = _kernel_limits(box.limits)
    else:
        unit = f"kite-droid-{secrets.token_hex(8)}"
        program = [*scope(box.app, box.limits, unit), *program]
        wanted = ("PATH", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
        outside = {name: os.environ[name] for name in wanted if name in os.environ}
    folder = tempfile.TemporaryDirectory(prefix="box-", dir=sockets)
    gate, gate_end = os.pipe()
    told, tell = os.pipe()
    ours, theirs = socket.socketpair()
    given = [gate, tell, _in_memory("calls", seccomp.compiled())]
    process = helper = names = pasta = None
    try:
        words = arguments(
            box,
            class_paths(box.prepared),
            Path(folder.name),
            gate,
            given[2],
            [name for name in HIDDEN_PROC if Path("/proc", name).is_file()],
            [name for name in HIDDEN_PROC_FOLDERS if Path("/proc", name).is_dir()],
        )
        given.append(_in_memory("arguments", b"".join(f"{word}\0".encode() for word in change(words))))
        # Not `-m`: this small program starts in half the time without the rest of ours.
        inside = [sys.executable, "-I", "-S", str(INSIDE), f"{folder.name}/logdw", str(theirs.fileno())]
        rules = [network.current_rules()] if box.network else []
        helper = subprocess.Popen([*inside, *limits, *rules], stdin=told, pass_fds=[theirs.fileno()], env={})
        if box.network:
            # Before the app is there to ask.
            names = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            names.bind(f"{folder.name}/{NAMES}")
            names.listen(16)
        theirs.close()
        process = subprocess.Popen(
            [*program, "--info-fd", str(tell), "--args", str(given[3]), "--", *command],
            stdin=subprocess.DEVNULL,
            env=outside,
            pass_fds=[*given, *keep],
            process_group=0,
            **streams,
        )
        while given:
            os.close(given.pop())
        listening, first = _receive(ours)
        helper.wait()
        if box.network:
            # The gate is still shut: the network is there before the app is, or the app is not.
            pasta = _connect(first, Path(folder.name), streams)
    except BaseException:
        # Before the gate opens, or the box would go on without its limits: it outlives bubblewrap's own
        # process, which alone is not enough to end.
        if process:
            _kill_group(process)
            process.wait()
        if helper:
            helper.kill()
            helper.wait()
        if pasta:
            pasta.close()
        if names:
            names.close()
        folder.cleanup()
        raise
    finally:
        for fd in (*given, told, gate_end):
            os.close(fd)
        ours.close()
        theirs.close()
    return Running(process, listening, folder, first, names, pasta, unit, freezer.process_space(first))


def _connect(first: int, folder: Path, streams: Mapping) -> network.Pasta:
    space = os.open(f"/proc/{first}/ns/net", os.O_RDONLY)
    try:
        owner = fcntl.ioctl(space, box_inside.OWNER_OF_SPACE)
        try:
            return network.start(
                first, owner, folder, stdout=subprocess.DEVNULL, stderr=streams.get("stderr")
            )
        finally:
            os.close(owner)
    finally:
        os.close(space)


def _receive(ours: socket.socket) -> tuple[socket.socket, int]:
    ours.settimeout(READY_SECONDS)
    try:
        said, fds, _, _ = socket.recv_fds(ours, 1000, 1)
    except TimeoutError:
        said, fds = b"it was not ready in time", []
    if not fds:
        why = said.decode(errors="replace") or "its helper ended"
        raise Problem(f"The app's box could not be made: {why}. `kite-droid doctor` looks for the reason.")
    return socket.socket(fileno=fds[0]), int(said.split()[1])
