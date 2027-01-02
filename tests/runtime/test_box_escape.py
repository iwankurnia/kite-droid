"""Ways out of an app's box, tried from inside (docs/security.md).

Each is tried twice: in the box as it is, and in one with that protection taken away, where it has to succeed.
Without the second half a way that never works, for whatever other reason, would look like a protection.
"""

import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "host"), str(ROOT / "tools")]

import boxed
from kitedroid import box, messages, seccomp
from kitedroid.door import readonly
from kitedroid.door.files import Files
from kitedroid.door.store import Entry, Store
from kitedroid.door.trash import Wastebasket
from kitedroid.paths import Problem

pytestmark = pytest.mark.in_android

APP = "org.kitedroid.probe"
PROBE = f"/data/app/{APP}/probe"
CALLS = seccomp.ALLOWED | seccomp.REFUSED
EPERM, ENOENT, ESRCH, ENOSYS, EAFNOSUPPORT = -1, -2, -3, -38, -97
NEW_USERS = 0x10000000
Change = Callable[[list[str]], list[str]]


def without(option: str, values: int = 0) -> Change:
    def change(words: list[str]) -> list[str]:
        at = words.index(option)
        return words[:at] + words[at + 1 + values :]

    return change


def shown(*more: str) -> Change:
    """Further words, before the box is made read-only."""
    return lambda words: insert(words, more)


def insert(words: list[str], more: tuple[str, ...]) -> list[str]:
    at = words.index("--file") - 2
    return [*words[:at], *more, *words[at:]]


NO_FILTER = without("--seccomp", 1)


class Boxes:
    """Runs programs in boxes that differ from the real one by what a test takes away."""

    def __init__(self, folder: Path, environment: dict[str, str], monkeypatch) -> None:
        for name in ("CLASSPATH", "KD_NATIVE"):
            monkeypatch.setenv(name, environment[name])
        self.folder = folder
        self.probe = Path(environment["KD_NATIVE"], "test/probe")

    def described(self, **more) -> box.Box:
        return boxed.in_the_container(APP, self.folder / "own", package={"probe": self.probe}, **more)

    def run(self, *command: str, taken: tuple[Change, ...] = (), prefix=(), **more) -> str:
        """What the program printed. The box is started as every app's is."""

        def change(words: list[str]) -> list[str]:
            for one in (boxed.for_a_container, *taken):
                words = one(words)
            return words

        with tempfile.TemporaryFile() as said:
            try:
                running = box.start(
                    self.described(**more), command, prefix=prefix, change=change, stdout=said, stderr=said
                )
                try:
                    running.process.wait(timeout=20)
                finally:
                    running.close()
            finally:
                said.seek(0)
                text = said.read().decode(errors="replace")
                # Shown by pytest when a test fails.
                print(text)
            return text

    def run_unprepared(self, *command: str, taken: tuple[Change, ...] = ()) -> str:
        """Without what box_inside.py does, which needs the box to have a network space."""
        calls = box._in_memory("calls", seccomp.compiled())
        gate, end = os.pipe()
        os.close(end)
        described = self.described()
        box.make_data(described.data)
        words = box.arguments(described, box.class_paths(described.prepared), self.folder, gate, calls)
        for one in (boxed.for_a_container, *taken):
            words = one(words)
        try:
            line = [box.bubblewrap(), *words, "--", *command]
            done = subprocess.run(
                line, pass_fds=(gate, calls), env={}, capture_output=True, text=True, timeout=20, check=False
            )
        finally:
            os.close(gate)
            os.close(calls)
        return done.stdout + done.stderr

    def call(self, *words: object, run=None, **more) -> list[int]:
        """System calls by name, as probe.c takes them. What each gave."""
        numbers = [str(CALLS.get(word, word)) for word in words]
        return [int(line) for line in (run or self.run)(PROBE, "call", *numbers, **more).split()]


@pytest.fixture(scope="module")
def built(android_environment):
    program = f"{android_environment['KD_NATIVE']}/test/probe"
    make = ["make", "--no-print-directory", "-C", str(ROOT / "runtime/native")]
    subprocess.run([*make, f"BUILD={android_environment['KD_NATIVE']}", program], check=True)
    return android_environment


@pytest.fixture
def boxes(built, monkeypatch, tmp_path):
    return Boxes(tmp_path, built, monkeypatch)


def address(name: str) -> tuple[str, int]:
    """A Unix socket's address for the probe; @ is the abstract kind."""
    raw = struct.pack("=H", socket.AF_UNIX) + name.replace("@", "\0", 1).encode()
    if not name.startswith("@"):
        raw += b"\0"
    return f"x:{raw.hex()}", len(raw)


def connect(name: str) -> list[object]:
    return ["socket", 1, 1, 0, ",", "connect", "$", *address(name)]


def test_the_number_is_an_apps(boxes):
    asked = ("getuid", ",", "geteuid", ",", "getgid", ",", "getegid")
    assert boxes.call(*asked) == [10100] * 4
    assert boxes.run("/system/bin/id", "-u").split() == ["10100"]
    assert boxes.call(*asked, taken=(without("--uid", 1),))[0] != 10100


@pytest.mark.parametrize("what", ["home/letter", "other.app/user/secret"])
def test_files_that_are_not_the_apps_are_not_there(boxes, tmp_path, what):
    file = tmp_path / what
    file.parent.mkdir(parents=True)
    file.write_text("private")
    look = ("openat", 0, f"s:{file}", 0)
    assert boxes.call(*look) == [ENOENT]
    # As if the folder were listed by mistake.
    assert boxes.call(*look, taken=(shown("--ro-bind", str(tmp_path), str(tmp_path)),))[0] >= 0


def test_the_root_holds_only_what_is_listed(boxes):
    expected = {"apex", "data", "dev", "kite", "linkerconfig", "proc", "sys", "system"}
    # Two names for the app's shared storage, which is in /data.
    expected |= {"sdcard", "storage"}
    if Path("/host").is_dir():
        expected.add("host")
    web = Path("/product/app/webview").is_dir()
    if web:
        expected.add("product")
    assert set(boxes.run("/system/bin/ls", "/").split()) == expected
    # Of the product image, the web view and nothing else.
    if web:
        assert boxes.run("/system/bin/ls", "/product", "/product/app").split() == [
            "/product:",
            "app",
            "/product/app:",
            "webview",
        ]
    # The real one is in the container that the tests run in.
    assert "/home" not in boxes.run("/system/bin/ls", "-d", "/home", "/tmp", "/run", "/etc").split()
    assert "tmp" in boxes.run("/system/bin/ls", "/", taken=(shown("--dir", "/tmp"),)).split()


@pytest.mark.parametrize("name", ["bus", "wayland-0", "pipewire-0", "kite-droid/control.sock"])
def test_the_desktops_sockets_are_not_there(boxes, tmp_path, name):
    path = tmp_path / "run" / name
    path.parent.mkdir(parents=True)
    with socket.socket(socket.AF_UNIX) as desktop:
        desktop.bind(str(path))
        desktop.listen()
        assert boxes.call(*connect(str(path)))[1] == ENOENT
        opened = shown("--ro-bind", str(path.parent), str(path.parent))
        assert boxes.call(*connect(str(path)), taken=(opened,))[1] == 0


def test_the_apps_own_socket_is_the_only_one_of_the_desktop(boxes, tmp_path):
    path = tmp_path / "app.sock"
    with socket.socket(socket.AF_UNIX) as desktop:
        desktop.bind(str(path))
        desktop.listen()
        assert boxes.call(*connect("/kite/desktop"), link=path)[1] == 0
        assert boxes.run("/system/bin/ls", "/kite", link=path).split() == ["desktop", "kite-droid.jar"]
    assert boxes.call(*connect("/kite/desktop"))[1] == ENOENT


def test_abstract_sockets_are_out_of_reach(boxes):
    name = "@/tmp/.X11-unix/X0"
    with socket.socket(socket.AF_UNIX) as desktop:
        desktop.bind(name.replace("@", "\0"))
        desktop.listen()
        assert boxes.call(*connect(name))[1] == -111  # ECONNREFUSED: nobody has that name
        shared = (without("--unshare-net"),)
        assert boxes.call(*connect(name), run=boxes.run_unprepared, taken=shared)[1] == 0


def test_there_is_no_network(boxes):
    assert boxes.run("/system/bin/ls", "/proc/self/net/dev_snmp6").split() in ([], ["lo"])
    lines = boxes.run("/system/bin/cat", "/proc/self/net/dev").splitlines()[2:]
    assert [line.split(":")[0].strip() for line in lines] == ["lo"]


def test_no_other_process_is_seen_or_reached(boxes):
    with subprocess.Popen(["sleep", "60"]) as other:
        try:
            # A new space counts from 1, so our number is nobody's, or is not this one's.
            assert boxes.call("kill", other.pid, 0) == [ESRCH]
            seen = boxes.run("/system/bin/ls", "/proc").split()
            assert sum(name.isdigit() for name in seen) <= 2  # bubblewrap and this program
            # Its own /proc cannot be made without its own processes; the old one shows them all.
            shared = (without("--unshare-pid"), old_proc)
            assert boxes.call("kill", other.pid, 0, taken=shared) == [0]
            assert str(other.pid) in boxes.run("/system/bin/ls", "/proc", taken=shared).split()
        finally:
            other.kill()


def old_proc(words: list[str]) -> list[str]:
    """Up to the gate, or the program runs before its box is ready."""
    at = words.index("--proc")
    # With the covers that lie on it.
    end = words.index("--remount-ro", at)
    while words[end + 1].startswith("/proc"):
        end += 2 if words[end + 2] != "--tmpfs" else 4
    return [*words[:at], "--ro-bind", "/proc", "/proc", *words[words.index("--file", end) - 2 :]]


def test_no_process_can_be_traced(boxes):
    trace_me, attach = 0, 16
    with subprocess.Popen(["sleep", "60"]) as helper:
        try:
            assert boxes.call("ptrace", trace_me) == [EPERM]
            assert boxes.call("ptrace", attach, helper.pid) == [EPERM]
            # The filter gone: tracing exists again, but the helper is still not there.
            assert boxes.call("ptrace", trace_me, taken=(NO_FILTER,)) == [0]
            assert boxes.call("ptrace", attach, helper.pid, taken=(NO_FILTER,)) == [ESRCH]
            # Its processes shared too, there is the helper, and the user space alone still refuses.
            shared = (NO_FILTER, without("--unshare-pid"), old_proc)
            assert boxes.call("ptrace", attach, helper.pid, taken=shared) == [EPERM]
        finally:
            helper.kill()


def test_no_new_user_space(boxes):
    ways = ("unshare", NEW_USERS, ",", "clone", NEW_USERS | signal.SIGCHLD)
    assert boxes.call(*ways) == [EPERM, EPERM]
    # Either of the two protections is enough.
    assert all(given < 0 for given in boxes.call(*ways, taken=(NO_FILTER,)))
    assert boxes.call(*ways, taken=(without("--disable-userns"),)) == [EPERM, EPERM]
    assert boxes.call(*ways, taken=(NO_FILTER, without("--disable-userns")))[0] == 0


@pytest.mark.parametrize("space", ["user", "pid", "ipc", "net", "uts", "mnt"])
def test_every_space_is_its_own(boxes, space):
    link = f"/proc/self/ns/{space}"
    ours = os.readlink(link)
    assert boxes.run("/system/bin/readlink", link).strip() not in ("", ours)
    if space in ("ipc", "uts"):
        assert boxes.run("/system/bin/readlink", link, taken=(without(f"--unshare-{space}"),)).strip() == ours


def status(text: str) -> dict[str, str]:
    return dict(line.split(":\t", 1) for line in text.splitlines() if ":\t" in line)


@pytest.mark.parametrize("process", ["self", "1"])
def test_no_process_of_the_box_has_or_gains_rights(boxes, process):
    look = ("/system/bin/cat", f"/proc/{process}/status")
    said = status(boxes.run(*look))
    assert {said[name].strip("0") for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")} == {""}
    assert (said["NoNewPrivs"], said["Seccomp"]) == ("1", "2")
    filters = int(said["Seccomp_filters"])
    assert int(status(boxes.run(*look, taken=(NO_FILTER,)))["Seccomp_filters"]) == filters - 1
    kept = status(boxes.run(*look, taken=(without("--cap-drop", 1), shown("--cap-add", "ALL"))))
    if process == "self":
        assert kept["CapEff"].strip("0") != ""


def test_the_other_tables_of_calls_are_closed(boxes):
    getpid_there = "20"
    assert int(boxes.run(PROBE, "low", getpid_there)) == ENOSYS
    assert int(boxes.run(PROBE, "low", getpid_there, taken=(NO_FILTER,))) > 0
    # x32. This kernel may not have it at all; tests/unit/test_box.py follows the filter's own steps.
    assert boxes.call(seccomp.X32 | CALLS["getpid"]) == [ENOSYS]


def test_calls_are_looked_at_closely(boxes):
    kernel_events = 15
    tries = ("socket", 16, 3, kernel_events, ",", "ioctl", 0, 0x5412, "s:x", ",", "clone3", 0, 0)
    tries = tuple(435 if word == "clone3" else word for word in tries)
    assert boxes.call(*tries) == [EAFNOSUPPORT, EPERM, ENOSYS]
    opened = boxes.call(*tries, taken=(NO_FILTER,))
    assert opened[0] > 0 and opened[1] == -25 and opened[2] == -22  # ENOTTY and EINVAL: they were looked at


def test_the_environment_is_the_listed_one(boxes):
    described = boxes.described()
    expected = box.environment(described, box.class_paths(described.prepared))
    leaking = ("env", "KD_SECRET=1")
    look = ("/system/bin/env",)
    said = dict(line.split("=", 1) for line in boxes.run(*look, prefix=leaking).splitlines() if "=" in line)
    # bubblewrap tells the program where it is.
    assert said == {**expected, "PWD": "/"}
    assert "KD_SECRET" in boxes.run(*look, prefix=leaking, taken=(without("--clearenv"),))


def test_the_first_process_tells_nothing(boxes):
    assert boxes.run("/system/bin/cat", "/proc/1/environ") == ""
    words = boxes.run("/system/bin/cat", "/proc/1/cmdline")
    assert "--args" in words and "--ro-bind" not in words
    # Its environment is what bubblewrap was given, so it has to be given none.
    assert "KD_SECRET" in boxes.run("/system/bin/cat", "/proc/1/environ", prefix=("env", "KD_SECRET=1"))


def test_no_open_file_comes_along(boxes):
    def open_files(**more) -> set[str]:
        lines = boxes.run("/system/bin/ls", "-l", "/proc/self/fd", **more).splitlines()
        files = [line.rpartition(" -> ") for line in lines if " -> " in line]
        # `ls` itself has the folder open that it lists.
        return {file[0].split()[-1] for file in files if not file[2].endswith("/fd")}

    secret = os.open("/etc/passwd", os.O_RDONLY)
    os.set_inheritable(secret, True)
    try:
        assert open_files() == {"0", "1", "2"}
    finally:
        os.close(secret)
    assert boxes.run("/system/bin/readlink", "/proc/self/fd/0").strip() == "/dev/null"
    leak = ("sh", "-c", 'exec 9</etc/passwd; exec "$@"', "sh")
    assert open_files(prefix=leak) == {"0", "1", "2", "9"}


PLACES = ["/", "/system", "/apex", "/kite", "/dev", "/dev/socket", "/sys", box.BOOT, box.LIBRARIES]


def test_only_the_apps_own_folders_keep_what_is_written(boxes):
    create = os.O_CREAT | os.O_WRONLY
    for place in (*PLACES, f"/data/app/{APP}"):
        given = boxes.call("openat", 0, f"s:{place}/new", create, 0o600)
        # The folder of the package is in the box's own memory: a new file there is nobody's harm.
        assert given == ([-30] if place in PLACES else given), place  # EROFS
    assert boxes.call("openat", 0, f"s:{PROBE}", os.O_WRONLY)[0] < 0
    for name, place in box.DATA.items():
        assert boxes.call("openat", 0, f"s:{place}/{APP}/new", create, 0o600)[0] >= 0
        assert (boxes.folder / "own" / name / "new").exists()
        # What it lies in belongs to the box: the app cannot put a link in its place.
        assert boxes.call("renameat", 0, f"s:{place}/{APP}", 0, f"s:{place}/x")[0] < 0
    assert boxes.call("openat", 0, "s:/kite/new", create, 0o600, taken=(open_root,))[0] >= 0
    # What is shown read-only, tried with something that may be spoilt.
    copy = boxes.folder / "copy"
    copy.write_bytes(b"")
    spoil = ("openat", 0, f"s:{box.BOOT}/copy", os.O_WRONLY)
    assert boxes.call(*spoil, taken=(shown("--ro-bind", str(boxes.folder), box.BOOT),)) == [-30]
    assert boxes.call(*spoil, taken=(shown("--bind", str(boxes.folder), box.BOOT),))[0] >= 0


def open_root(words: list[str]) -> list[str]:
    at = next(i for i in range(len(words)) if words[i : i + 2] == ["--remount-ro", "/"])
    return words[:at] + words[at + 2 :]


def test_the_devices_are_the_listed_ones(boxes):
    expected = {*box.DEVICES, "__properties__", "binder", "socket"}
    if boxes.described().chip:
        expected.add("dri")
        assert boxes.run("/system/bin/ls", "/dev/dri").split() == ["renderD128"]
    assert set(boxes.run("/system/bin/ls", "/dev").split()) == expected
    assert boxes.run("/system/bin/ls", "/dev/socket").split() == ["logdw"]
    assert boxes.run("/system/bin/stat", "-c", "%F %s", "/dev/binder").strip() == "regular empty file 0"


def test_of_the_computer_only_the_listed_files_are_there(boxes):
    described = boxes.described()
    listed = {f"/sys/devices/system/cpu/{name}" for name in box.PROCESSORS}
    if described.chip:
        listed |= {f"/sys/dev/char/{described.chip.number}/device/{name}" for name in described.chip.files}
    assert set(boxes.run("/system/bin/find", "/sys", "-type", "f").split()) == listed

    hidden = [name for name in ("keys", "partitions", "modules") if Path("/proc", name).exists()]
    assert hidden
    for name in hidden:
        assert boxes.call("openat", 0, f"s:/proc/{name}", 0)[0] < 0, name
    # The real one, by its own name: nothing lies over it.
    at = ("--ro-bind", f"/proc/{hidden[0]}", f"/proc/{hidden[0]}")
    assert boxes.call("openat", 0, f"s:/proc/{hidden[0]}", 0, taken=(shown(*at),))[0] >= 0


def test_512_log_messages_may_wait(boxes):
    look = ("/system/bin/cat", "/proc/sys/net/unix/max_dgram_qlen")
    assert boxes.run(*look).strip() == "512"
    assert boxes.run_unprepared(*look).strip() == "10"


def test_it_has_a_session_of_its_own(boxes):
    def session(**more) -> int:
        return int(boxes.run("/system/bin/cat", "/proc/self/stat", **more).rpartition(")")[2].split()[3])

    assert session() > 0
    assert session(taken=(without("--new-session"),)) == 0  # one that is not in the box


def test_it_cannot_take_all_memory_or_processes(boxes):
    small = box.Limits(memory=256 * 1024**2, processes=40)
    large = box.Limits(memory=2 * 1024**3, processes=200)
    # Memory of its own that can be written, as every library asks for it.
    ask = ("mmap", 0, 300 * 1024**2, 3, 0x22, 0xFFFFFFFF, 0)
    assert boxes.call(*ask, limits=small) == [-12]  # ENOMEM
    assert boxes.call(*ask, limits=large)[0] > 0
    assert int(boxes.run(PROBE, "fork", limits=small)) <= 40
    assert 100 < int(boxes.run(PROBE, "fork", limits=large)) <= 200
    said = boxes.run("/system/bin/cat", "/proc/self/limits")
    assert "Max processes             1000 " in said


def test_it_cannot_use_up_the_persons_files_on_their_way(boxes):
    """Never tried by filling sockets here: the container's user is the person, whose desktop would go."""
    said = boxes.run("/system/bin/cat", "/proc/self/limits")
    line = next(line for line in said.splitlines() if line.startswith("Max open files"))
    # The second is the one that it could raise the first to. One message more holds 253 files.
    assert [int(word) + 253 < 1024 for word in line.split()[3:5]] == [True, True]


STARTER = """
import sys, time
sys.path[:0] = [{root!r} + "/tests/runtime", {root!r}]
import test_box_escape as tests
from kitedroid import box
import boxed, pathlib, subprocess
described = boxed.in_the_container(tests.APP, pathlib.Path({data!r}))
change = lambda words: boxed.for_a_container({change})
running = box.start(described, ["/system/bin/sleep", "4321"], change=change, stderr=subprocess.DEVNULL)
print("started", flush=True)
time.sleep(60)
"""


@pytest.mark.parametrize("protected", [True, False])
def test_it_ends_with_its_starter(boxes, tmp_path, protected):
    change = "words" if protected else "tests.without('--die-with-parent')(words)"
    code = STARTER.format(root=str(ROOT), data=str(tmp_path / "own"), change=change)
    with subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE) as starter:
        assert starter.stdout.readline() == b"started\n"
        time.sleep(0.3)
        assert sleepers()
        starter.kill()
    deadline = time.monotonic() + (5 if protected else 1)
    while (left := sleepers()) and time.monotonic() < deadline:
        time.sleep(0.05)
    for pid in left:
        os.kill(pid, signal.SIGKILL)
    assert bool(left) != protected


def sleepers() -> list[int]:
    found = []
    for folder in Path("/proc").iterdir():
        if folder.name.isdigit():
            try:
                words = (folder / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if b"4321" in words:
                found.append(int(folder.name))
    return found


@pytest.mark.parametrize("program", ["false", "/no/such/program"])
def test_without_a_box_nothing_starts_and_nothing_waits(boxes, program):
    began, open_before = time.monotonic(), len(os.listdir("/proc/self/fd"))
    with pytest.raises((Problem, OSError)):
        boxes.run("/system/bin/id", prefix=(program,))
    assert time.monotonic() - began < 5
    assert len(os.listdir("/proc/self/fd")) == open_before


def test_androids_settings_need_the_stand_in(boxes):
    """T56: the settings file is 10100's in here, and Bionic wants user 0's."""
    ask = ("/system/bin/getprop", "ro.product.model")
    assert boxes.run(*ask).strip() == "kite-droid"
    assert boxes.run(*ask, settings={"LD_PRELOAD": ""}).strip() == ""


def answering(desktop: socket.socket, files: Files) -> None:
    """The desktop's side for one request: the door as it is, and the file sent along as daemon.py does."""
    link, _ = desktop.accept()
    with link:
        request = messages.parse(link.makefile("rb").readline().rstrip(b"\n"), deque())

        def reply(answer: dict, handle: int | None) -> None:
            handles = [] if handle is None else [handle]
            socket.send_fds(link, [json.dumps(answer).encode() + b"\n"], handles)
            for one in handles:
                os.close(one)

        files.handle(request, reply)
        link.recv(1)  # until the app has gone


def test_a_file_given_for_reading_stays_that_way(boxes, tmp_path, monkeypatch):
    """A descriptor opened for reading can be opened again through `/proc`, for writing."""
    letter = tmp_path / "letter"
    line = json.dumps({"id": 1, "do": "open", "key": "k"})

    def tried(taken=(), write: bool = False) -> list[str]:
        letter.write_text("as it was")
        letter.chmod(0o644)
        files = Files(Store(tmp_path / "kept.json"), "Probe", str, Wastebasket(tmp_path, []))
        files.picked["k"] = Entry(str(letter), write, False)
        path = tmp_path / "app.sock"
        path.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX) as desktop:
            desktop.bind(str(path))
            desktop.listen()
            thread = threading.Thread(target=answering, args=(desktop, files), daemon=True)
            thread.start()
            said = boxes.run(PROBE, "door", line, taken=taken, link=path).split()
            thread.join(timeout=10)
        return said

    assert tried() == ["write", "-30", "mode", "-30", "set-id", "-1"]
    assert letter.stat().st_mode & 0o777 == 0o644
    # Without the read-only view, both work.
    monkeypatch.setattr(readonly, "reopen", lambda held, flags=os.O_RDONLY: os.dup(held))
    said = tried()
    assert int(said[1]) >= 0 and said[3] == "0"
    assert letter.stat().st_mode & 0o7777 == 0o666

    # A file it may write never becomes a program that runs as the person for everybody.
    assert tried(write=True)[4:] == ["set-id", "-1"]
    assert tried((NO_FILTER,), write=True)[4:] == ["set-id", "0"]


@pytest.mark.parametrize("seconds", [0, 0.3])
def test_a_box_that_cannot_be_made_never_runs_its_program(boxes, monkeypatch, seconds):
    receive = box._receive

    def refused(ours):
        receive(ours)[0].close()
        # Early and late in what bubblewrap does meanwhile.
        time.sleep(seconds)
        raise Problem("made up")

    with tempfile.TemporaryFile() as said:
        monkeypatch.setattr(box, "_receive", refused)
        for _ in range(5):
            with pytest.raises(Problem, match="made up"):
                box.start(
                    boxes.described(),
                    (PROBE, "call", str(CALLS["kill"]), "1", "0"),
                    change=boxed.for_a_container,
                    stdout=said,
                    stderr=said,
                )
        monkeypatch.setattr(box, "_receive", receive)
        # Closed the moment the gate opens, nothing of it stays either.
        for _ in range(5):
            command = ("/system/bin/sh", "-c", "sleep 1; echo ran")
            running = box.start(
                boxes.described(), command, change=boxed.for_a_container, stdout=said, stderr=said
            )
            running.close()
        time.sleep(2)
        said.seek(0)
        assert b"ran" not in said.read() and os.fstat(said.fileno()).st_size == 0
