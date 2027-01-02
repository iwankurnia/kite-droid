"""The file requests, asked by a made-up app over a socket as a box's app asks them."""

import array
import errno
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="no PyGObject here: tools/kd test")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))
from gi.repository import GLib
from kitedroid.backends import generic
from kitedroid.connection import CARRIED_AT_MOST, Connection, Descriptor
from kitedroid.door import readonly
from kitedroid.door.files import OWN, Files, Pick
from kitedroid.door.store import KEPT_AT_MOST, Entry, Store
from kitedroid.door.trash import Wastebasket
from kitedroid.door.worker import WAITING_AT_MOST, Worker


class Chooser:
    """The file window of a made-up person."""

    def __init__(self):
        self.paths: list[tuple[str, bool]] = []
        self.waits = False
        self.asked = []
        self.answer = None
        self.withdrawn = 0

    def __call__(self, question, done):
        self.asked.append(question)
        self.answer = done
        if not self.waits:
            done(self.paths)
        return self.withdraw

    def withdraw(self):
        self.withdrawn += 1


class App:
    """The app's end of the socket, and the desktop's end as daemon.py joins it to the door."""

    def __init__(self, folder: Path, label: str = "Made up", chooser=None):
        self.home = folder / "home"
        for kind in OWN:
            (self.home / kind).mkdir(parents=True, exist_ok=True)
        (folder / "state").mkdir(exist_ok=True)
        self.state = folder / "state/kept.json"
        self.chooser = chooser or Chooser()
        basket = Wastebasket(self.home / ".local/share", [str(self.home)])
        self.cache = self.home / ".cache/thumbnails"
        self.files = Files(
            Store(self.state),
            label,
            lambda kind: str(self.home / kind),
            basket,
            self.chooser,
            cache=str(self.cache),
        )
        self.link, ours = socket.socketpair()
        self.link.setblocking(False)
        self.closed: list[str] = []
        self.connection = Connection(
            ours, lambda message: self.files.handle(message, self.reply), self.closed.append
        )
        self.heard = bytearray()
        self.handles: list[int] = []
        self.number = 0

    def reply(self, answer, handle):
        self.connection.send(answer, None if handle is None else Descriptor(handle))

    def send(self, do: str, **fields) -> int:
        self.number += 1
        self.link.sendall(json.dumps({"id": self.number, "do": do, **fields}).encode() + b"\n")
        return self.number

    def hear(self) -> dict:
        context = GLib.MainContext.default()
        while b"\n" not in self.heard:
            while context.iteration(False):
                pass
            try:
                data, ancillary, _, _ = self.link.recvmsg(65536, socket.CMSG_SPACE(64 * 4))
            except BlockingIOError:
                assert not self.closed, self.closed
                continue
            assert data, self.closed
            self.heard += data
            for _, _, content in ancillary:
                handles = array.array("i")
                handles.frombytes(content)
                self.handles += handles
        line, _, rest = bytes(self.heard).partition(b"\n")
        self.heard = bytearray(rest)
        assert len(line) <= 65536
        return json.loads(line)

    def ask(self, do: str, **fields) -> dict:
        number = self.send(do, **fields)
        answer = self.hear()
        assert answer["id"] == number
        return answer

    def pick(self, path: Path, kind: str = "folder", write: bool = True) -> str:
        self.chooser.paths = [(str(path), write)]
        return self.ask("pick", kind=kind)["files"][0]["key"]

    def opened(self, key: str, rel: str = "", mode: str = "r") -> int:
        answer = self.ask("open", key=key, rel=rel, mode=mode)
        assert answer["ok"], answer
        assert answer["file"]
        return self.handles.pop(0)

    def end(self):
        self.files.close()
        self.connection.close("the test ends")
        self.link.close()
        for handle in self.handles:
            os.close(handle)


@pytest.fixture
def app(tmp_path):
    it = App(tmp_path)
    yield it
    it.end()


@pytest.fixture
def folder(app):
    """A picked folder with one file and one folder, and its key."""
    top = app.home / "Documents"
    (top / "sub").mkdir(parents=True)
    (top / "a.txt").write_text("old text")
    return top, app.pick(top)


def part(kind: bytes, data: bytes) -> bytes:
    """One part of a PNG; nothing here looks at its check sum."""
    return len(data).to_bytes(4, "big") + kind + data + bytes(4)


PICTURE = b"\x89PNG\r\n\x1a\n" + part(b"IHDR", bytes(13)) + part(b"IDAT", b"a picture") + part(b"IEND", b"")


def picture_of(app, path: Path, content: bytes = PICTURE) -> Path:
    """What a file manager leaves in the desktop's cache for this file."""
    address = GLib.filename_to_uri(str(path), None).encode()
    picture = app.cache / "normal" / f"{hashlib.md5(address, usedforsecurity=False).hexdigest()}.png"
    picture.parent.mkdir(parents=True, exist_ok=True)
    picture.write_bytes(content)
    return picture


def text(handle: int) -> str:
    with os.fdopen(handle, "r") as file:
        return file.read()


# Each request that names a key: what it says besides the key.
REQUESTS = {
    "open": {"rel": "a.txt"},
    "about": {"rel": "a.txt"},
    "list": {},
    "make": {"name": "new.txt"},
    "rename": {"rel": "a.txt", "name": "b.txt"},
    "delete": {"rel": "a.txt"},
    "keep": {},
    "thumbnail": {"rel": "a.txt"},
}


@pytest.mark.parametrize("do", REQUESTS)
def test_a_request_with_the_right_key(app, folder, do):
    picture_of(app, folder[0] / "a.txt")
    answer = app.ask(do, key=folder[1], **REQUESTS[do])
    assert answer["ok"], answer


@pytest.mark.parametrize("key", ["", "0" * 32, "own.Documents", "own.", "/etc"])
@pytest.mark.parametrize("do", REQUESTS)
def test_a_request_with_a_wrong_key(app, folder, do, key):
    answer = app.ask(do, key=key, **REQUESTS[do])
    assert (answer["ok"], answer["errno"]) == (False, errno.EACCES)
    assert (folder[0] / "a.txt").read_text() == "old text" and not app.handles


# What each must refuse although the key is right.
REFUSED = {
    "open": ({"rel": "gone"}, errno.ENOENT),
    "about": ({"rel": "../.."}, errno.EXDEV),
    "list": ({"rel": "a.txt"}, errno.ENOTDIR),
    "make": ({"name": "../x"}, errno.EINVAL),
    "rename": ({"rel": "a.txt", "name": "sub"}, errno.EEXIST),
    "delete": ({"rel": ""}, errno.EINVAL),
    "thumbnail": ({"rel": "sub"}, errno.ENOENT),
}


@pytest.mark.parametrize("do", REFUSED)
def test_a_request_that_is_refused(app, folder, do):
    fields, number = REFUSED[do]
    answer = app.ask(do, key=folder[1], **fields)
    assert (answer["ok"], answer["errno"]) == (False, number), answer
    assert str(app.home) not in answer["why"]


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "nul\0", "\ud800", "x" * 300])
def test_a_name_that_is_none(app, folder, name):
    top, key = folder
    before = sorted(top.rglob("*"))
    for do, fields in (("make", {}), ("make", {"dir": True}), ("rename", {"rel": "a.txt"})):
        assert not app.ask(do, key=key, name=name, **fields)["ok"]
    assert sorted(top.rglob("*")) == before


@pytest.mark.parametrize("rel", ["a.txt/..", "sub/.", "sub/", "..", "/etc/passwd", "sub/../.."])
def test_what_was_picked_itself_and_what_is_outside_stays(app, folder, rel):
    top, key = folder
    assert not app.ask("delete", key=key, rel=rel)["ok"]
    assert not app.ask("rename", key=key, rel=rel, name="z")["ok"]
    assert (top / "a.txt").exists() and (top / "sub").is_dir() and top.is_dir()


def test_open_in_every_mode(app, folder):
    top, key = folder
    assert text(app.opened(key, "a.txt")) == "old text"
    for mode, left in (("wa", "old text+"), ("rw", "+ld text+"), ("w", "+"), ("wt", "+"), ("rwt", "+")):
        handle = app.opened(key, "a.txt", mode)
        os.write(handle, b"+")
        os.close(handle)
        assert (top / "a.txt").read_text() == left, mode
    assert app.ask("open", key=key, rel="sub")["errno"] == errno.EISDIR


def test_what_is_no_file_is_not_opened_and_holds_nobody_up(app, folder):
    top, key = folder
    os.mkfifo(top / "pipe")
    for mode in ("r", "w"):
        assert not app.ask("open", key=key, rel="pipe", mode=mode)["ok"]
    assert "pipe" not in [one["name"] for one in app.ask("list", key=key)["files"]]


def test_about_and_list(app, folder):
    top, key = folder
    about = app.ask("about", key=key, rel="a.txt")["file"]
    assert about == {
        "key": key,
        "rel": "a.txt",
        "name": "a.txt",
        "size": 8,
        "time": (top / "a.txt").stat().st_mtime_ns // 1_000_000,
        "dir": False,
        "mime": "text/plain",
        "write": True,
    }
    outside = app.home / "private"
    outside.write_text("no")
    (top / "way-out").symlink_to(outside)
    (top / "up").symlink_to("..")
    (top / "near").symlink_to("a.txt")
    (top / os.fsdecode(b"not-utf8-\xff")).touch()
    files = app.ask("list", key=key)["files"]
    assert [one["name"] for one in files] == ["a.txt", "near", "sub"]
    for rel in ("way-out", "up/private"):
        assert app.ask("open", key=key, rel=rel)["errno"] == errno.EXDEV


def test_a_long_list_comes_in_parts(app, folder):
    top, key = folder
    names = [f"{number:04}-{'n' * 200}" for number in range(700)]
    for name in names:
        (top / "sub" / name).touch()
    seen, start, parts = [], 0, 0
    while start is not None:
        answer = app.ask("list", key=key, rel="sub", **{"from": start})
        seen += [one["name"] for one in answer["files"]]
        start, parts = answer.get("next"), parts + 1
    assert seen == names and parts > 1


def test_make_gives_a_free_name(app, folder):
    top, key = folder
    assert app.ask("make", key=key, name="a.txt")["file"]["rel"] == "a (2).txt"
    assert app.ask("make", key=key, name="a.txt")["file"]["name"] == "a (3).txt"
    assert app.ask("make", key=key, name="sub", dir=True)["file"]["name"] == "sub (2)"
    inner = app.ask("make", key=key, rel="sub", name="deep", dir=True)["file"]
    assert inner["rel"] == "sub/deep" and inner["dir"] and (top / "sub/deep").is_dir()
    (top / "way-out").symlink_to(app.home / "made-through-a-link")
    assert app.ask("make", key=key, name="way-out")["file"]["name"] == "way-out (2)"
    assert not (app.home / "made-through-a-link").exists()


def test_rename(app, folder):
    top, key = folder
    assert app.ask("rename", key=key, rel="a.txt", name="b.txt")["file"]["rel"] == "b.txt"
    (top / "sub/c").touch()
    assert app.ask("rename", key=key, rel="sub/c", name="d")["file"]["rel"] == "sub/d"
    assert (top / "b.txt").exists() and (top / "sub/d").exists()


def test_delete_goes_to_the_wastebasket(app, folder):
    top, key = folder
    (top / "sub/inside").write_text("kept")
    basket = app.home / ".local/share/Trash"
    for rel in ("a.txt", "sub"):
        assert app.ask("delete", key=key, rel=rel)["ok"]
    (top / "a.txt").write_text("second")
    assert app.ask("delete", key=key, rel="a.txt")["ok"]
    assert sorted(os.listdir(basket / "files")) == ["a.txt", "a.txt.2", "sub"]
    assert (basket / "files/sub/inside").read_text() == "kept"
    assert f"Path={top}/a.txt\n" in (basket / "info/a.txt.trashinfo").read_text()


def test_delete_outside_the_persons_folders_is_for_good(app, tmp_path):
    stick = tmp_path / "stick"
    (stick / "folder/inner").mkdir(parents=True)
    (stick / "folder/way-out").symlink_to(app.home)
    key = app.pick(stick)
    assert app.ask("delete", key=key, rel="folder")["ok"]
    assert not (stick / "folder").exists() and app.home.is_dir() and os.listdir(app.home)
    assert not (app.home / ".local/share/Trash").exists()


def test_on_another_disk_it_goes_to_the_wastebasket_there(tmp_path):
    """/dev/shm is a disk of its own, in every container too."""
    basket = Path(f"/dev/shm/.Trash-{os.getuid()}")
    if basket.exists():
        pytest.skip("something is in the wastebasket of /dev/shm")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as stick:
        folder = Path(stick, "sub")
        (folder / "old").mkdir(parents=True)
        (folder / "old/a b").write_text("x")
        held = os.open(folder, os.O_RDONLY)
        try:
            Wastebasket(tmp_path, [stick]).delete(held, "old")
            assert (basket / "files/old/a b").read_text() == "x" and not (folder / "old").exists()
            said = (basket / "info/old.trashinfo").read_text()
            assert f"Path={folder.relative_to('/dev/shm')}/old\n" in said
        finally:
            os.close(held)
            shutil.rmtree(basket, ignore_errors=True)


def test_a_single_picked_file(app):
    file = app.home / "one.txt"
    file.write_text("one")
    key = app.pick(file, "open")
    assert text(app.opened(key)) == "one"
    assert app.ask("about", key=key)["file"]["name"] == "one.txt"
    for do, fields in (
        ("open", {"rel": "x"}),
        ("list", {}),
        ("delete", {"rel": ""}),
        ("make", {"name": "x"}),
    ):
        assert not app.ask(do, key=key, **fields)["ok"]
    assert app.pick(file, "open") == key, "the same file, the same key"
    # Put in its place after the pick: a link elsewhere is not followed.
    (app.home / "private").write_text("no")
    file.unlink()
    file.symlink_to("private")
    assert app.ask("open", key=key)["errno"] == errno.ELOOP


def test_pick(app):
    file = app.home / "one.txt"
    file.touch()
    assert app.ask("pick", kind="open")["why"] == "cancelled"
    app.files.touched()
    app.chooser.paths = [(str(file), False), (str(app.home), True), (str(app.home / "gone"), True)]
    answer = app.ask("pick", kind="open", many=True, mimes=["text/*", "*/*", "nonsense"], name="../a")
    assert [(one["name"], one["write"], one["dir"]) for one in answer["files"]] == [("one.txt", False, False)]
    asked = app.chooser.asked[-1]
    assert (asked.many, asked.mimes, asked.name) == (True, ("text/*",), "a")
    app.files.chooser = None
    assert app.ask("pick", kind="open")["errno"] == errno.ENOSYS


def test_more_picked_than_a_line_holds(app):
    paths = []
    for number in range(400):
        paths.append(app.home / f"{number:03}-{'n' * 200}")
        paths[-1].touch()
    app.chooser.paths = [(str(path), False) for path in paths]
    answer = app.ask("pick", kind="open", many=True)
    assert answer["left"] > 0 and len(answer["files"]) + answer["left"] == 400


def test_the_app_goes_while_it_is_asked(app):
    app.chooser.waits = True
    app.send("pick", kind="open")
    context = GLib.MainContext.default()
    while not app.chooser.asked:
        context.iteration(True)
    app.files.close()
    assert app.chooser.withdrawn == 1
    app.chooser.answer([(str(app.home), True)])
    assert not app.files.picked


# --- who may put a window on the screen, and what it may give ---


def test_a_window_the_person_closed_does_not_come_back(app):
    for _ in range(5):
        assert app.ask("pick", kind="open")["why"] == "cancelled"
    assert len(app.chooser.asked) == 1
    app.files.touched()
    app.ask("pick", kind="open")
    assert len(app.chooser.asked) == 2


def test_one_window_at_a_time(app):
    app.chooser.waits = True
    app.send("pick", kind="open")
    for _ in range(3):
        assert app.ask("pick", kind="open")["errno"] == errno.EBUSY
    assert len(app.chooser.asked) == 1


def test_the_window_is_taken_away(app):
    app.chooser.waits = True
    number = app.send("pick", kind="open")
    assert not app.ask("kept")["keys"]
    app.files.withdraw()
    assert app.chooser.withdrawn == 1
    assert app.hear() == {"id": number, "ok": False, "why": "cancelled", "errno": errno.ECANCELED}
    app.chooser.answer([(str(app.home), True)])
    assert not app.files.picked
    # Not closed by the person, so the next one may come.
    app.send("pick", kind="open")
    app.ask("kept")
    assert len(app.chooser.asked) == 2


def test_a_window_that_cannot_be_shown(app):
    app.chooser.waits = True
    number = app.send("pick", kind="open")
    app.ask("kept")
    app.chooser.answer(None, "no window")
    assert app.hear() == {"id": number, "ok": False, "why": "no window", "errno": errno.ENOSYS}
    assert app.ask("pick", kind="open")["why"] == "cancelled" and len(app.chooser.asked) == 1


def test_where_the_window_opens(app):
    (app.home / "Documents").mkdir()
    file = app.home / "Downloads/got.txt"
    file.touch()
    app.ask("pick", kind="open")
    assert app.chooser.asked[-1].start == str(app.home / "Documents")
    app.files.touched()
    app.pick(file, "open")
    app.ask("pick", kind="open")
    assert app.chooser.asked[-1].start == str(app.home / "Downloads")
    assert Store(app.state).last == str(app.home / "Downloads")


def test_a_place_to_save_that_cannot_be_written_is_asked_for_again(app):
    nowhere = app.home / "gone/x.txt"
    app.chooser.paths = [(str(nowhere), True)]
    assert app.ask("pick", kind="save", name="x.txt")["why"] == "cancelled"
    reasons = [one.why for one in app.chooser.asked]
    # Not for ever, whatever answers.
    assert len(reasons) == 6 and not reasons[0] and "x.txt" in reasons[1]
    assert str(app.home) not in reasons[1]


def test_saving_makes_the_file_and_leaves_what_is_there(app):
    new, old = app.home / "new.txt", app.home / "old.txt"
    old.write_text("old")
    for file in (new, old):
        app.chooser.paths = [(str(file), True)]
        assert app.ask("pick", kind="save")["files"][0]["write"]
    assert new.read_bytes() == b"" and old.read_text() == "old"


def test_what_cannot_be_written_is_picked_for_reading(app):
    file = app.home / "read.txt"
    file.touch()
    file.chmod(0o444)
    assert os.access(file, os.W_OK) is False, "this test wants an ordinary user"
    app.chooser.paths = [(str(file), True)]
    assert app.ask("pick", kind="open")["files"][0]["write"] is False


@pytest.mark.parametrize("what", ["the folder itself", "a folder above", "a folder inside", "a file inside"])
def test_kite_droids_own_folders_are_never_given(tmp_path, what):
    app = App(tmp_path)
    own = app.home / ".local/share/kite-droid"
    (own / "apps").mkdir(parents=True)
    (own / "apps/kept.json").write_text("{}")
    path, kind = {
        "the folder itself": (own, "folder"),
        "a folder above": (app.home, "folder"),
        "a folder inside": (own / "apps", "folder"),
        "a file inside": (own / "apps/kept.json", "open"),
    }[what]
    app.chooser.paths = [(str(path), True)]
    assert app.ask("pick", kind=kind)["ok"], "without the protection it is given"
    app.files.picked.clear()
    app.files.reserved = (str(own),)
    assert app.ask("pick", kind=kind)["why"] == "cancelled"
    assert not app.files.picked and "settings or programs" in app.chooser.asked[-1].why
    app.end()


# --- a file for reading only ---

HOSTILE = """
import os, sys
acts = {
    "write": lambda h: os.open(f"/proc/self/fd/{h}", os.O_WRONLY),
    "mode": lambda h: os.fchmod(h, 0o666),
}
for what, act in acts.items():
    try:
        act(int(sys.argv[1]))
        print(what, "done")
    except OSError as error:
        print(what, error.errno)
"""


def hostile(handle: int) -> list[str]:
    """What an app's process can do with this descriptor, in a space of its own without the person's files."""
    if subprocess.run(["bwrap", "--unshare-user", "--ro-bind", "/", "/", "true"], check=False).returncode:
        pytest.skip("bubblewrap cannot run here")
    words = ["bwrap", "--unshare-user", "--ro-bind", "/usr", "/usr", "--ro-bind", "/proc", "/proc"]
    for name in ("/bin", "/lib", "/lib64"):
        words += ["--symlink", os.readlink(name), name]
    words += ["python3", "-c", HOSTILE, str(handle)]
    done = subprocess.run(words, pass_fds=(handle,), capture_output=True, text=True, check=True)
    return done.stdout.split()


def test_a_file_for_reading_only_cannot_be_turned_round(app):
    file = app.home / "read.txt"
    file.write_text("as it was")
    # Open in the usual way, an app can do both: this is what the door must not hand out.
    plain = os.open(file, os.O_RDONLY)
    assert hostile(plain) == ["write", "done", "mode", "done"]
    os.close(plain)
    file.chmod(0o644)
    key = app.pick(file, "open", write=False)
    handle = app.opened(key)
    app.handles.append(handle)
    assert hostile(handle) == ["write", str(errno.EROFS), "mode", str(errno.EROFS)]
    assert os.read(handle, 100) == b"as it was"
    for mode in ("w", "wt", "wa", "rw", "rwt"):
        assert app.ask("open", key=key, mode=mode)["errno"] == errno.EROFS
    assert file.read_text() == "as it was" and file.stat().st_mode & 0o777 == 0o644


def test_a_folder_for_reading_only(app):
    (app.home / "shelf").mkdir()
    (app.home / "shelf/a").write_text("a")
    # A chooser may give a folder without the right to write (M4.4).
    app.files.picked["k"] = Entry(str(app.home / "shelf"), False, True)
    handle = app.opened("k", "a")
    assert os.fstatvfs(handle).f_flag & os.ST_RDONLY
    assert text(handle) == "a"
    for do, fields in (
        ("make", {"name": "b"}),
        ("delete", {"rel": "a"}),
        ("rename", {"rel": "a", "name": "b"}),
    ):
        assert app.ask(do, key="k", **fields)["errno"] == errno.EROFS


def test_without_a_read_only_view_nothing_is_handed_out(app, monkeypatch):
    file = app.home / "read.txt"
    file.touch()
    key = app.pick(file, "open", write=False)
    monkeypatch.setattr(readonly.box, "bubblewrap", lambda: "false")
    assert not app.ask("open", key=key)["ok"] and not app.handles


# --- what is remembered ---


def test_keep_lasts_over_a_restart(tmp_path):
    first = App(tmp_path)
    (first.home / "Documents").mkdir()
    (first.home / "one").touch()
    kept = first.pick(first.home / "Documents")
    forgotten = first.pick(first.home / "one", "open")
    assert first.ask("keep", key=kept)["ok"]
    assert first.ask("kept")["keys"] == [kept]
    first.end()
    again = App(tmp_path)
    assert again.ask("about", key=kept)["ok"]
    assert again.ask("about", key=forgotten)["errno"] == errno.EACCES
    assert again.ask("keep", key=kept, off=True)["ok"] and again.ask("kept")["keys"] == []
    again.end()
    assert Store(again.state).kept == {}
    assert again.state.stat().st_mode & 0o777 == 0o600


def test_another_app_knows_nothing_of_a_key(tmp_path):
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    one, two = App(tmp_path / "one"), App(tmp_path / "two")
    key = one.pick(one.home)
    one.ask("keep", key=key)
    assert two.ask("about", key=key)["errno"] == errno.EACCES
    assert two.ask("kept")["keys"] == []
    one.end()
    two.end()


def test_the_oldest_kept_go_first(tmp_path):
    store = Store(tmp_path / "kept.json")
    for number in range(KEPT_AT_MOST + 3):
        store.keep(str(number), Entry(f"/{number}", False, False))
    kept = list(Store(store.file).kept)
    assert len(kept) == KEPT_AT_MOST and kept[0] == "3"


@pytest.mark.parametrize("content", ["", "[]", "{", '{"kept":{"k":{"path":1}},"made":{}}', '{"kept":1}'])
def test_a_store_that_is_broken_gives_nothing(tmp_path, content):
    (tmp_path / "kept.json").write_text(content)
    assert Store(tmp_path / "kept.json").kept == {}


# --- the app's own folders ---


def test_own_folders(app):
    assert app.ask("about", key="own.Pictures")["file"]["name"] == "Made up"
    made = app.ask("make", key="own.Pictures", name="p.png")["file"]
    os.close(app.opened("own.Pictures", made["rel"], "w"))
    assert (app.home / "Pictures/Made up/p.png").exists()
    assert app.ask("keep", key="own.Pictures")["ok"] and app.ask("kept")["keys"] == []


@pytest.mark.parametrize("label", ["Camera", "../..", "..", "", "a/b"])
def test_own_folder_is_never_one_that_was_there(tmp_path, label):
    persons = tmp_path / "home/Pictures"
    for name in ("Camera", "Android app", "ab"):
        (persons / name).mkdir(parents=True)
        (persons / name / "mine").touch()
    app = App(tmp_path, label)
    assert app.ask("list", key="own.Pictures")["files"] == []
    name = app.ask("about", key="own.Pictures")["file"]["name"]
    assert name.endswith("(2)") and (persons / name).is_dir()
    app.end()
    # The same one the next time.
    again = App(tmp_path, label)
    assert again.ask("about", key="own.Pictures")["file"]["name"] == name
    again.end()


@pytest.mark.parametrize("name", [".config", ".config/autostart", ".local/bin", ".ssh", "bin"])
def test_a_folder_that_decides_what_runs_is_not_given(app, monkeypatch, name):
    monkeypatch.setenv("HOME", str(app.home))
    (app.home / name).mkdir(parents=True)
    app.chooser.paths = [(str(app.home / name), True)]
    assert app.ask("pick", kind="folder")["errno"] == errno.ECANCELED
    assert "settings or programs" in app.chooser.asked[1].why and not app.files.picked


def test_a_name_that_is_no_text_still_gets_its_window():
    for bad in ("\ud800", "a\nb", "photo\u202egpj.exe"):
        question = Pick("save", False, (), bad, why=f"“{bad}” cannot be saved there")
        name = generic.options(question)["current_name"].unpack()
        assert name.isprintable() and name and generic.title(bad, question).isprintable()
        GLib.Variant("s", generic.title(bad, question))


# --- a disk that hangs ---


def until(holds) -> None:
    for _ in range(1000):
        if holds():
            return
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)
    raise AssertionError("it did not come")


def test_a_folder_that_hangs_holds_up_its_app_only(app, folder, tmp_path, monkeypatch):
    here = threading.current_thread()
    hung, go_on, real = threading.Event(), threading.Event(), os.listdir

    def listdir(where):
        if threading.current_thread() is not here:
            hung.set()
            go_on.wait(20)
        return real(where)

    monkeypatch.setattr(os, "listdir", listdir)
    app.files.run = Worker()
    app.send("list", key=folder[1])
    app.send("about", key=folder[1])
    until(hung.is_set)
    other = App(tmp_path / "other")
    other.files.run = Worker()
    assert other.ask("make", key="own.Music", name="a")["ok"]
    go_on.set()
    # In the order they were asked for.
    assert "files" in app.hear() and "file" in app.hear()
    other.end()


def test_a_worker_takes_so_many_and_none_after_its_end():
    worker, go_on, done = Worker(), threading.Event(), []
    begun = threading.Event()
    assert worker(lambda: (begun.set(), go_on.wait(20)), done.append)
    begun.wait(20)
    assert all(worker(lambda: 1, done.append) for _ in range(WAITING_AT_MOST))
    assert not worker(lambda: 1, done.append)
    worker.end()
    go_on.set()
    worker.thread.join(timeout=20)
    assert not worker.thread.is_alive() and not worker(lambda: 1, done.append)
    until(lambda: done)
    assert len(done) == 1


def test_a_job_that_breaks_does_not_end_the_worker(capsys):
    worker, done = Worker(), []
    worker(lambda: 1 / 0, done.append)
    worker(lambda: 2, done.append)
    until(lambda: done)
    worker.end()
    assert done == [2] and "ZeroDivisionError" in capsys.readouterr().err


# --- a bad app ---


def test_an_app_that_takes_no_files_is_given_up(app, folder):
    app.connection.link.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1)
    for _ in range(CARRIED_AT_MOST * 4):
        if app.closed:
            break
        app.send("open", key=folder[1], rel="a.txt")
        GLib.MainContext.default().iteration(True)
    assert app.closed == ["the app does not take its files"]


@pytest.mark.parametrize(
    "fields",
    [
        {"do": "open", "key": 5},
        {"do": "open", "key": "k", "mode": "x"},
        {"do": "about", "key": "k", "rel": "r" * 5000},
        {"do": "list", "key": "k", "from": -1},
        {"do": "make", "key": "k"},
        {"do": "keep", "key": "k", "off": 1},
        {"do": "pick", "kind": "all"},
        {"do": "pick", "kind": "open", "mimes": [1]},
    ],
)
def test_a_request_of_the_wrong_shape_closes(app, fields):
    app.send(**fields)
    context = GLib.MainContext.default()
    while not app.closed:
        context.iteration(True)


def test_a_thumbnail_is_a_copy_the_app_cannot_write_back(app, folder):
    top, key = folder
    picture = picture_of(app, top / "a.txt")
    assert app.ask("about", key=key, rel="a.txt")["file"]["thumb"]
    assert "thumb" not in app.ask("about", key=key, rel="sub")["file"]
    assert app.ask("thumbnail", key=key, rel="a.txt")["file"] is True
    handle = app.handles.pop()
    assert os.read(handle, 1000) == PICTURE
    # Whatever the app does with what it was handed, the desktop's picture stays.
    with open(f"/proc/self/fd/{handle}", "r+b") as again:
        again.write(b"changed!!")
    os.close(handle)
    assert picture.read_bytes() == PICTURE
    # Without the copy it would not: the picture itself, opened for reading, opens again for writing (T121).
    held = os.open(picture, os.O_RDONLY)
    with open(f"/proc/self/fd/{held}", "r+b") as again:
        again.write(b"changed!!")
    os.close(held)
    assert picture.read_bytes() == b"changed!!" + PICTURE[9:]


def test_a_thumbnail_does_not_tell_where_the_file_lies(app, folder):
    top, key = folder
    told = b"Thumb::URI\0" + (top / "a.txt").as_uri().encode()
    words = part(b"tEXt", told) + part(b"iTXt", told) + part(b"zTXt", told) + part(b"eXIf", told)
    picture = picture_of(app, top / "a.txt", PICTURE[:33] + words + PICTURE[33:] + told)
    assert picture.read_bytes().count(b"file://") == 5
    assert app.ask("thumbnail", key=key, rel="a.txt")["ok"]
    handle = app.handles.pop()
    assert os.read(handle, 10_000) == PICTURE
    os.close(handle)


@pytest.mark.parametrize("content", [b"", b"no picture", PICTURE[:-3], PICTURE[:40], PICTURE[:33]])
def test_a_thumbnail_that_is_no_whole_picture_is_not_given(app, folder, content):
    picture_of(app, folder[0] / "a.txt", content)
    assert app.ask("thumbnail", key=folder[1], rel="a.txt")["errno"] == errno.ENOENT and not app.handles


def test_a_picture_older_than_the_file_is_not_shown(app, folder):
    top, key = folder
    picture = picture_of(app, top / "a.txt")
    os.utime(picture, (0, 0))
    assert "thumb" not in app.ask("about", key=key, rel="a.txt")["file"]
    assert app.ask("thumbnail", key=key, rel="a.txt")["errno"] == errno.ENOENT
    assert not app.handles


def test_a_link_in_the_thumbnail_cache_is_not_followed(app, folder, tmp_path):
    top, key = folder
    secret = tmp_path / "secret"
    secret.write_bytes(b"not for the app")
    picture = picture_of(app, top / "a.txt")
    picture.unlink()
    picture.symlink_to(secret)
    assert app.ask("thumbnail", key=key, rel="a.txt")["errno"] == errno.ENOENT
    assert not app.handles
    # Followed, it would hand that out.
    assert picture.read_bytes() == b"not for the app"


def test_a_thumbnail_of_a_name_with_signs_in_it(app, folder):
    top, key = folder
    odd = top / "a b#c?d%e\u00e9;(1).txt"
    odd.write_text("x")
    # The name GNOME's thumbnailer would give it, written out: GLib's own escaping, which leaves no ";".
    address = f"file://{top}/a%20b%23c%3Fd%25e%C3%A9%3B(1).txt"
    name = hashlib.md5(address.encode(), usedforsecurity=False).hexdigest()
    (app.cache / "normal").mkdir(parents=True)
    (app.cache / "normal" / f"{name}.png").write_bytes(b"odd")
    assert app.ask("about", key=key, rel=odd.name)["file"]["thumb"]


@pytest.mark.parametrize("keys", ["that one", "all"])
def test_a_file_that_the_person_takes_back_is_refused_at_once(app, folder, keys):
    key = folder[1]
    assert app.ask("about", key=key, rel="a.txt")["ok"]
    app.files.forget([key] if keys == "that one" else None)
    assert not app.ask("about", key=key, rel="a.txt")["ok"]


@pytest.mark.parametrize("kind", ["save", "open"])
def test_a_link_put_there_after_the_choice_leads_nowhere(app, tmp_path, monkeypatch, kind):
    """The app may write in a folder that it was given, so it can swap a folder in it for a link while the
    person's choice is being looked at."""
    inner, elsewhere = app.home / "given", tmp_path / "elsewhere"
    inner.mkdir()
    elsewhere.mkdir()
    (elsewhere / "secret.txt").write_text("not the app's")
    allowed = app.files.off_limits

    def swapped(path, folder):
        inner.rmdir()
        inner.symlink_to(elsewhere)
        # The person picks once.
        app.chooser.paths = []
        monkeypatch.setattr(app.files, "off_limits", allowed)
        return allowed(path, folder)

    monkeypatch.setattr(app.files, "off_limits", swapped)
    name = {"save": "new.txt", "open": "secret.txt"}[kind]
    app.chooser.paths = [(str(inner / name), True)]
    assert app.ask("pick", kind=kind, name=name)["why"] == "cancelled"
    assert [one.name for one in elsewhere.iterdir()] == ["secret.txt"]
