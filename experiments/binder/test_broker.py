"""The broker of M11.1, asked by apps that keep to no rule: they speak its language themselves, without
Android or our driver. Each protection is tried with it and, through KD_OPEN, without it."""

import contextlib
import os
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

import policy
import pytest

HERE = Path(__file__).resolve().parent
HEAD = struct.Struct("<IIIIQQIIiIII")
OBJECT = struct.Struct("<IIQQ")
NEW_THREAD, READY, CALL, ANSWER, LET_GO, DONE, WATCH, WORK, RESULT, FAILED, FORGOTTEN, DIED = range(1, 13)
DEAD, REFUSED = 1, 2
IDLE, LONG = 1, 2
ONE_WAY = 1
OFFER, FIND = 0x4B444F, 0x4B4446
OWN, HANDLE, DESCRIPTOR = 0x73622A85, 0x73682A85, 0x66642A85
OWNER, FRIEND, STRANGER = 10101, 10102, 10103


@pytest.fixture(scope="module")
def program():
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "broker"
        command = ["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined"]
        subprocess.run([*command, HERE / "broker.c", "-o", out], check=True)
        yield out


class Message:
    def __init__(self, packet: bytes, files: list[int]):
        (
            self.kind,
            self.flags,
            self.handle,
            self.code,
            self.object,
            self.cookie,
            _,
            self.uid,
            self.pid,
            self.serial,
            self.size,
            self.objects,
        ) = HEAD.unpack_from(packet)
        rest = packet[HEAD.size :]
        if self.flags & LONG and self.kind in (WORK, RESULT):
            rest = os.pread(files[0], 1 << 21, 0)
            os.close(files.pop(0))
        self.data, self.files = rest[: self.size], files

    def first_object(self, at: int = 0) -> tuple[int, int]:
        kind, _, value, _ = OBJECT.unpack_from(self.data, at)
        return kind, value


class Thread:
    def __init__(self, app: socket.socket):
        self.line, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        socket.send_fds(app, [HEAD.pack(NEW_THREAD, *[0] * 11)], [other.fileno()])
        other.close()
        self.line.settimeout(3)

    def say(
        self,
        kind,
        data=b"",
        places=(),
        files=(),
        *,
        flags=0,
        handle=0,
        code=0,
        object_=0,
        cookie=0,
        call_flags=0,
        claimed=0,
        serial=0,
        size=None,
        objects=None,
    ):
        size = len(data) if size is None else size
        objects = len(places) if objects is None else objects
        numbers = (flags, handle, code, object_, cookie, call_flags, claimed, 1, serial, size, objects)
        head = HEAD.pack(kind, *numbers)
        rest = data + bytes(-len(data) % 8) + struct.pack(f"<{len(places)}Q", *places)
        rest += bytes(4 * len(places))  # the serials
        socket.send_fds(self.line, [head + rest], list(files))

    def hear(self) -> Message:
        packet, files, _, _ = socket.recv_fds(self.line, 1 << 16, 40)
        if not packet:
            raise EOFError("the broker ended this thread")
        return Message(packet, files)

    def ask(self, *words, **more) -> Message:
        self.say(CALL, *words, **more)
        return self.hear()

    def offer(self, part: int, address: int) -> None:
        data = struct.pack("<I", part) + OBJECT.pack(OWN, 0, address, address) + struct.pack("<I", 12)
        assert self.ask(data, [4], code=OFFER).kind == RESULT

    def find(self, part: int) -> int:
        """The handle of a part, or 0."""
        found = self.ask(struct.pack("<I", part), code=FIND)
        return found.first_object()[1] if found.objects else 0


RULES = (f"{FRIEND}>{OWNER}:1",)


class World:
    """A broker with an owner, a friend that may ask for the owner's part 1, and a stranger."""

    def __init__(self, program: Path, left_out: str = "", rules: tuple[str, ...] = RULES):
        pairs = [socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET) for _ in range(3)]
        numbers = (OWNER, FRIEND, STRANGER)
        words = [f"{pair[1].fileno()}:{uid}:{uid}" for pair, uid in zip(pairs, numbers, strict=True)]
        self.broker = subprocess.Popen(
            [program, *words, "--", *rules],
            pass_fds=[pair[1].fileno() for pair in pairs],
            env={**os.environ, **({"KD_OPEN": left_out} if left_out else {})},
            stderr=subprocess.DEVNULL if left_out else None,
        )
        for pair in pairs:
            pair[1].close()
        self.breaks = False  # whether AddressSanitizer is to end it, as a protection is left out
        self.lines = [pair[0] for pair in pairs]
        self.owner, self.friend, self.stranger = (Thread(line) for line in self.lines)

    def end(self) -> None:
        for line in self.lines:
            line.close()
        try:
            # AddressSanitizer's word on everything that happened, leaks too.
            assert (self.broker.wait(5) != 0) is self.breaks
        finally:
            self.broker.kill()


@pytest.fixture
def world(program):
    made = []

    def make(left_out: str = "", rules: tuple[str, ...] = RULES) -> World:
        made.append(World(program, left_out, rules))
        return made[-1]

    yield make
    for one in made:
        one.end()


def shared(world: World) -> int:
    """The friend's handle of the owner's part 1, whose owner now waits for work."""
    world.owner.offer(1, 0x1000)
    handle = world.friend.find(1)
    assert handle
    world.owner.say(READY)
    return handle


def test_a_call_and_its_answer(world):
    here = world()
    handle = shared(here)
    here.friend.say(CALL, b"question", handle=handle, code=7)
    work = here.owner.hear()
    assert (work.kind, work.object, work.code, work.data, work.uid) == (WORK, 0x1000, 7, b"question", FRIEND)
    here.owner.say(ANSWER, b"answer")
    assert here.friend.hear().data == b"answer"


@pytest.mark.parametrize(("left_out", "seen"), [("", FRIEND), ("identity", 0)])
def test_what_a_caller_says_it_is(world, left_out, seen):
    here = world(left_out)
    here.friend.say(CALL, handle=shared(here), claimed=0)
    assert here.owner.hear().uid == seen
    here.owner.say(ANSWER)


@pytest.mark.parametrize(("left_out", "found"), [("", False), ("rules", True)])
def test_who_may_find_a_part(world, left_out, found):
    here = world(left_out)
    shared(here)
    assert bool(here.stranger.find(1)) is found


def test_a_hidden_part_looks_like_none(world):
    here = world()
    here.owner.offer(2, 0x2000)
    for part in (2, 99):
        answer = here.friend.ask(struct.pack("<I", part), code=FIND)
        assert (answer.kind, answer.code, answer.size, answer.objects) == (RESULT, 0, 0, 0)


@pytest.mark.parametrize(("left_out", "reached"), [("", False), ("handles", True)])
def test_a_guessed_handle(world, left_out, reached):
    here = world(left_out)
    handle = shared(here)
    here.stranger.say(CALL, handle=handle)
    if reached:
        assert here.owner.hear().uid == STRANGER
        here.owner.say(ANSWER)
    else:
        answer = here.stranger.hear()
        assert (answer.kind, answer.code) == (FAILED, REFUSED)


@pytest.mark.parametrize(("left_out", "passed"), [("", False), ("handles", True)])
def test_a_guessed_handle_inside_a_parcel(world, left_out, passed):
    """What an app was never given it cannot hand on either."""
    here = world(left_out)
    handle = shared(here)
    here.stranger.offer(5, 0x5000)
    here.friend.say(CALL, OBJECT.pack(HANDLE, 0, 2, 0), [0], handle=handle)
    if passed:
        assert here.owner.hear().objects == 1
        here.owner.say(ANSWER)
    else:
        assert here.friend.hear().kind == FAILED


def test_no_address_of_another_app_is_told(world):
    here = world()
    here.friend.say(CALL, OBJECT.pack(OWN, 0, 0xAAAA0000, 0xBBBB0000), [0], handle=shared(here))
    kind, _, value, cookie = OBJECT.unpack(here.owner.hear().data)
    assert (kind, value, cookie) == (HANDLE, 1, 0)
    here.owner.say(ANSWER)


def readable_only(folder: str) -> int:
    path = Path(folder) / "file"
    path.write_bytes(b"secret")
    return os.open(path, os.O_RDONLY)


def folder_of(folder: str) -> int:
    return os.open(folder, os.O_RDONLY | os.O_DIRECTORY)


def path_only(folder: str) -> int:
    return os.open(folder, os.O_PATH)


def line_of(_folder: str) -> int:
    one, other = socket.socketpair()
    other.close()
    return one.detach()


def device(_folder: str) -> int:
    return os.open("/dev/null", os.O_RDWR)


def too_large(folder: str) -> int:
    path = Path(folder) / "file"
    path.touch()
    os.truncate(path, (8 << 20) + 1)
    return os.open(path, os.O_RDONLY)


def write_only(folder: str) -> int:
    return os.open(Path(folder) / "file", os.O_WRONLY | os.O_CREAT)


def send_file(here: World, file: int) -> Message | None:
    """What the owner gets when the friend sends this; None: the friend was refused."""
    data = OBJECT.pack(DESCRIPTOR, 0, file, 1)
    here.friend.say(CALL, data, [0], [file], handle=shared(here))
    os.close(file)
    here.friend.line.settimeout(0.5)
    try:
        assert here.friend.hear().kind == FAILED
    except TimeoutError:
        work = here.owner.hear()
        here.owner.say(ANSWER)
        return work
    return None


@pytest.mark.parametrize("make", [folder_of, path_only, line_of, device, too_large, write_only])
@pytest.mark.parametrize("left_out", ["", "files"])
def test_what_leads_out_of_a_box_is_not_passed_on(world, tmp_path, make, left_out):
    work = send_file(world(left_out), make(str(tmp_path)))
    assert (work is not None) is bool(left_out)
    for file in work.files if work else ():
        os.close(file)


@pytest.mark.parametrize("left_out", ["", "files"])
def test_a_file_to_read_stays_one_to_read(world, tmp_path, left_out):
    (file,) = send_file(world(left_out), readable_only(str(tmp_path))).files
    assert os.pread(file, 100, 0) == b"secret"
    try:
        # T121: what was opened for reading is opened again for writing.
        again = os.open(f"/proc/self/fd/{file}", os.O_RDWR)
        os.pwrite(again, b"CHANGE", 0)
        os.close(again)
    except OSError:
        pass
    os.close(file)
    assert (tmp_path / "file").read_bytes() == (b"CHANGE" if left_out else b"secret")


def test_an_impostor_does_not_stand_in_for_a_part(world):
    """Another app offers the same number first; the rule names the owner."""
    for left_out, reached in (("", 0x1000), ("rules", 0x6000)):
        here = world(left_out)
        here.stranger.offer(1, 0x6000)
        here.owner.offer(1, 0x1000)
        handle = here.friend.find(1)
        for one in (here.owner, here.stranger):
            one.say(READY)
        here.friend.say(CALL, handle=handle)
        by = here.owner if reached == 0x1000 else here.stranger
        assert by.hear().object == reached
        by.say(ANSWER)


@pytest.mark.parametrize("left_out", ["", "offers"])
def test_an_app_offers_so_many_parts_and_no_more(world, left_out):
    here = world(left_out, (f"{FRIEND}>{OWNER}:1", f"{FRIEND}>{STRANGER}:17"))
    for part in range(1, 18):
        here.stranger.offer(part, 0x6000 + part * 16)
    assert bool(here.friend.find(17)) is bool(left_out)
    shared(here)  # and the others' offers have their own room


@pytest.mark.parametrize("left_out", ["", "threads"])
def test_an_app_has_so_many_threads_and_no_more(world, left_out):
    here = world(left_out)
    more = [Thread(here.lines[2]) for _ in range(64)]  # with the first, one too many
    with contextlib.suppress(EOFError, OSError):
        assert more[-1].find(1) == 0
        assert left_out
        return
    assert not left_out


@pytest.mark.parametrize("left_out", ["", "things", "table", "things,table"])
def test_objects_handed_over_have_an_end(world, left_out):
    """Two limits, the giver's and the taker's: each holds without the other."""
    here = world(left_out)
    handle = shared(here)
    here.owner.line.settimeout(0.5)
    taken = 0
    for turn in range(66):
        data = b"".join(OBJECT.pack(OWN, 0, 0x10000 + (turn * 256 + i) * 16, 0) for i in range(256))
        here.friend.say(CALL, data, range(0, 256 * 24, 24), handle=handle)
        with contextlib.suppress(TimeoutError):  # a refused call never comes to the owner
            here.owner.hear()
            here.owner.say(ANSWER)
            here.owner.say(READY)
        answer = here.friend.hear()
        if answer.kind == FAILED:
            break
        taken += 1
    assert taken == (66 if left_out == "things,table" else 64)


def test_the_rules_worked_out_from_manifests_are_the_ones_obeyed(world):
    part = policy.Part(1, "Service", exported=True, permissions=("USE",))
    owner = policy.App("owner", OWNER, frozenset({"aa"}), (part,), defines={"USE": "signature"})
    sees = frozenset({"owner"})
    friend = policy.App("friend", FRIEND, frozenset({"aa"}), asks=frozenset({"USE"}), sees_packages=sees)
    other = policy.App("other", STRANGER, frozenset({"bb"}), asks=frozenset({"USE"}), sees_packages=sees)
    here = world("", tuple(policy.rules([owner, friend, other])))
    here.owner.offer(1, 0x1000)
    assert here.friend.find(1)
    assert not here.stranger.find(1)


def test_a_pipe_passes(world):
    reading, writing = os.pipe()
    os.write(writing, b"through")
    (file,) = send_file(world(), reading).files
    assert os.read(file, 100) == b"through"
    os.close(file)
    os.close(writing)


@pytest.mark.parametrize("left_out", ["", "limits"])
def test_a_flood_of_files_hurts_nobody_else(world, left_out):
    """The owner calls the friend, which never listens, with as many files as it can. Whether the stranger can
    still hand on a file shows if the broker has any descriptor left for it."""
    here = world(left_out)
    handle = shared(here)
    here.friend.say(CALL, OBJECT.pack(OWN, 0, 0x3000, 0x3000), [0], handle=handle)
    work = here.owner.hear()
    victim = work.first_object()[1]
    here.owner.say(ANSWER)
    assert here.friend.hear().kind == RESULT
    null, writing = os.pipe()
    one = OBJECT.pack(DESCRIPTOR, 0, 0, 1)
    flooder = Thread(here.lines[0])
    for count in (*[32] * 31, *[1] * 40):
        try:
            flooder.say(
                CALL, one * count, range(0, count * 24, 24), [null] * count, handle=victim, call_flags=ONE_WAY
            )
        except OSError:
            break
    time.sleep(0.3)
    # Its call goes nowhere, but must be refused and not end its thread.
    here.stranger.line.settimeout(1)
    try:
        # Eight, for the flooder's own end gives one or two back.
        works = here.stranger.ask(one * 8, range(0, 192, 24), [null] * 8, handle=1).kind == FAILED
    except (OSError, EOFError):
        works = False
    os.close(null)
    os.close(writing)
    assert works is not bool(left_out)


@pytest.mark.parametrize("left_out", ["", "limits"])
def test_an_app_that_never_listens_is_bounded(world, left_out):
    here = world(left_out)
    handle = shared(here)
    data = bytes(8000)
    for _ in range(2000):
        here.friend.say(CALL, data, handle=handle, call_flags=ONE_WAY)
    assert here.friend.find(1) == handle  # it has dealt with all of them
    resident = int(Path(f"/proc/{here.broker.pid}/statm").read_text().split()[1]) * 4096
    print(f"broker after 16 MB of calls nobody takes: {resident >> 20} MB with AddressSanitizer")
    here.friend.say(CALL, data, handle=handle)
    if left_out:
        here.friend.line.settimeout(0.5)
        with pytest.raises(TimeoutError):  # taken, and kept for an app that will never fetch it
            here.friend.hear()
        return
    answer = here.friend.hear()
    assert (answer.kind, answer.code) == (FAILED, REFUSED)


@pytest.mark.parametrize(
    "wrong",
    [
        {"size": 1 << 30},
        {"objects": 1 << 20},
        {"size": 0xFFFFFFFF, "objects": 0xFFFFFFFF},
        {"size": 4, "data": b"12345678" * 3},
        {"flags": LONG, "size": 100},
    ],
)
def test_sizes_that_do_not_fit_end_that_thread_alone(world, wrong):
    here = world()
    handle = shared(here)
    more = Thread(here.lines[1])
    wrong = dict(wrong)
    more.say(CALL, wrong.pop("data", b"12345678"), handle=handle, **wrong)
    with pytest.raises((EOFError, ConnectionResetError)):
        more.hear()
    assert here.friend.find(1) == handle


@pytest.mark.parametrize("places", [[8], [1 << 40], [0xFFFFFFFFFFFFFFF0], [1], [0, 8], [24, 0]])
def test_objects_that_do_not_fit_are_refused(world, places):
    here = world()
    data = OBJECT.pack(OWN, 0, 0x7000, 0) * 2 if len(places) > 1 else OBJECT.pack(OWN, 0, 0x7000, 0)
    answer = here.friend.ask(data, places, handle=shared(here))
    assert (answer.kind, answer.code) == (FAILED, REFUSED)


def broken(here: World) -> bool:
    """Whether the broker itself went down, and every app's calls with it."""
    here.breaks = True
    with contextlib.suppress(subprocess.TimeoutExpired):
        return here.broker.wait(3) != 0
    return False


def test_without_the_check_of_sizes_one_message_ends_the_broker(world):
    here = world("sizes")
    here.friend.say(CALL, b"12345678", handle=shared(here), size=1 << 30)
    assert broken(here)


def test_without_the_check_of_places_one_message_ends_the_broker(world):
    here = world("places")
    here.friend.say(CALL, OBJECT.pack(OWN, 0, 0x7000, 0), [1 << 40], handle=shared(here))
    assert broken(here)


@pytest.mark.parametrize("left_out", ["", "once"])
def test_a_long_parcel_is_read_once(world, left_out):
    """Its bytes lie in a file that the sender can go on writing in."""
    here = world(left_out)
    handle = shared(here)
    file = os.memfd_create("parcel")
    os.write(file, b"A" * 20000)
    here.friend.say(CALL, flags=LONG, size=20000, files=[file], handle=handle)
    time.sleep(0.1)
    os.pwrite(file, b"B" * 20000, 0)
    work = here.owner.hear()
    assert work.data == (b"B" if left_out else b"A") * 20000
    here.owner.say(ANSWER)
    os.close(file)


@pytest.mark.parametrize(("left_out", "answer"), [("", b"true"), ("answers", b"forged")])
def test_an_answer_nobody_asked_for(world, left_out, answer):
    here = world(left_out)
    handle = shared(here)
    here.stranger.say(ANSWER, b"forged")
    here.friend.say(CALL, handle=handle)
    here.owner.hear()
    here.stranger.say(ANSWER, b"forged")
    time.sleep(0.1)
    here.owner.say(ANSWER, b"true")
    assert here.friend.hear().data == answer


def test_letting_go_of_what_others_hold(world):
    """DONE and LET_GO more often than due: the friend's handle stays good."""
    here = world()
    handle = shared(here)
    for _ in range(10):
        here.stranger.say(LET_GO, handle=handle, serial=1)
        here.stranger.say(DONE, object_=0x1000)
        here.owner.say(DONE, object_=0x1000)
        here.owner.say(DONE, object_=0x1000, code=1)
    here.owner.say(READY)
    time.sleep(0.1)
    here.friend.say(CALL, handle=handle)
    assert here.owner.hear().object == 0x1000
    here.owner.say(ANSWER)


def test_without_the_count_of_what_is_lent_letting_go_ends_the_broker(world):
    here = world("lent")
    handle = shared(here)
    for _ in range(10):
        here.owner.say(DONE, object_=0x1000)
    here.friend.say(CALL, handle=handle)
    assert broken(here)


def test_the_dead(world):
    here = world()
    handle = shared(here)
    here.friend.say(WATCH, handle=handle, cookie=77)
    here.friend.say(CALL, handle=handle)
    here.owner.hear()
    here.lines[0].close()
    here.owner.line.close()
    answer = here.friend.hear()
    assert (answer.kind, answer.code) == (FAILED, DEAD)
    here.friend.say(READY)
    news = here.friend.hear()
    assert (news.kind, news.cookie) == (DIED, 77)
    assert here.friend.ask(handle=handle).code == DEAD


def test_nothing_runs_while_nothing_calls(world):
    here = world()
    shared(here)
    stat = Path(f"/proc/{here.broker.pid}/status")

    def switches() -> int:
        return sum(int(line.split()[1]) for line in stat.read_text().splitlines() if "ctxt" in line)

    time.sleep(0.2)
    before = switches()
    time.sleep(2)
    assert switches() == before
