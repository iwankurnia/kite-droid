"""Copy, paste, drag and drop: our test app in its box, a made-up program of the desktop's, and a person at
both. All of it on the hidden desktop's clipboard.

The first part needs no Android: what the desktop's side decides by itself."""

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from desk import RENDER_NODE, Desk, in_container, wait_for
from gi.repository import Gdk, Gio, GLib
from person import Person
from test_app_window import HELLO, ROOT

sys.path.insert(0, str(ROOT / "host"))
from kitedroid import clipboard, drag
from kitedroid.door import opening
from kitedroid.messages import ClipRequest

CLIPS = ROOT / "build/tests/clips.apk"
APP = "org.kitedroid.clips"
PROGRAM = ROOT / "tests/desk/clip_program.py"
START = 40

# --- what the desktop's side decides ---


def main_loop_until(ready, seconds: float = 5) -> None:
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "it never ended"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)


class Source:
    """A clipboard of another program: {mime: bytes}, or None for one that never delivers."""

    def __init__(self, parts: dict):
        self.parts, self.asked = parts, []

    def get_formats(self):
        return Gdk.ContentFormats.new(list(self.parts))

    def read_async(self, mimes, priority, cancel, then):
        self.asked.append(mimes[0])
        if self.parts[mimes[0]] is not None:
            then(self, mimes[0])

    def read_finish(self, mime):
        return Gio.MemoryInputStream.new_from_data(self.parts[mime]), mime

    def get_content(self):
        return None


class Board(Source):
    def __init__(self, parts: dict):
        super().__init__(parts)
        self.content = None

    def set_content(self, content):
        self.content = content

    def get_content(self):
        return self.content


class Rig:
    """The desktop's side of one app's clipboard, with the focus and the clock in our hand."""

    def __init__(self, parts: dict):
        self.focus, self.now, self.answers = True, 100.0, []
        self.board = Board(parts)

        def run(job, done) -> bool:
            done(job())
            return True

        copies = opening.Copies(Path(tempfile.mkdtemp()))
        self.clipboard = clipboard.Clipboard(
            lambda: self.focus, run, None, copies, lambda: self.board, lambda: self.now
        )

    def ask(self, do: str, **more) -> dict:
        before = len(self.answers)
        self.clipboard.take(ClipRequest(1, do, **more), lambda answer, handle: self.answers.append(answer))
        main_loop_until(lambda: len(self.answers) > before)
        return self.answers[-1]

    def copy(self, words: dict) -> dict:
        handle = clipboard.words_file(words)
        return self.ask("clip-set", words=True, files=(handle,))


def test_an_app_in_the_background_reads_nothing():
    rig = Rig({"text/plain": b"a password"})
    rig.focus = False
    for do in ("clip-peek", "clip-get"):
        assert rig.ask(do) == {"id": 1, "ok": False, "why": "the app is not in front"}
    assert rig.board.asked == []
    rig.focus = True  # in front, the same questions are answered
    assert rig.ask("clip-peek")["mimes"] == ["text/plain"]
    assert rig.ask("clip-get")["ok"]
    assert rig.board.asked == ["text/plain"]


def test_putting_something_there_needs_the_keyboard_and_a_press():
    rig = Rig({})
    assert not rig.copy({"text": "x"})["ok"]  # no press yet
    rig.clipboard.pressed()
    rig.focus = False
    assert not rig.copy({"text": "x"})["ok"]
    rig.focus = True
    rig.now += clipboard.PRESS_SECONDS + 1
    assert not rig.copy({"text": "x"})["ok"]  # the press was long ago
    assert rig.board.content is None
    rig.clipboard.pressed()
    assert rig.copy({"text": "x"})["ok"]
    assert rig.board.content is not None


def test_an_app_cannot_begin_a_drag_by_itself():
    rig, begun = Rig({}), []
    held = [None]
    window = SimpleNamespace(
        held_down=lambda: held[0],
        window=SimpleNamespace(get_surface=lambda: begun.append(True)),
    )
    dragging = drag.Drag.__new__(drag.Drag)
    dragging.window, dragging.board, dragging.own = window, rig.clipboard, None

    def start() -> str:
        said = []
        file = clipboard.words_file({"text": "x"})
        request = ClipRequest(1, "drag-start", words=True, outside=True, files=(file,))
        dragging.start(request, said.append)
        main_loop_until(lambda: said)
        with pytest.raises(OSError, match="Bad file"):
            os.fstat(file)
        return said[0]

    nothing_held = "the person is not holding anything of the app's"
    assert start() == nothing_held
    held[0] = "a finger"
    assert start() == nothing_held  # no press was seen
    rig.clipboard.pressed()
    rig.focus = False
    assert start() == nothing_held
    assert not begun
    rig.focus = True
    start()
    assert begun  # as far as the window, which is made up here


def test_clearing_takes_only_what_the_app_put_there():
    rig = Rig({})
    rig.clipboard.pressed()
    assert rig.copy({"text": "mine"})["ok"]
    theirs = object()
    rig.board.content = theirs
    rig.ask("clip-clear")
    assert rig.board.content is theirs
    assert rig.copy({"text": "mine"})["ok"]
    rig.ask("clip-clear")
    assert rig.board.content is None


def test_a_clipboard_that_never_delivers_is_given_up(monkeypatch):
    monkeypatch.setattr(clipboard, "PATIENCE_SECONDS", 1)
    got = []
    source = Source({"text/plain": None})
    clipboard.Reading(source, ["text/plain"], got.append)
    main_loop_until(lambda: got)
    assert got == [{}] and source.asked == ["text/plain"]


def test_what_is_too_large_is_left_out(monkeypatch):
    got = []
    source = Source({"text/plain": b"x" * 100, "text/html": b"<b>y</b>"})
    monkeypatch.setattr(clipboard, "WORDS_AT_MOST", 100)
    clipboard.Reading(source, list(source.parts), got.append)
    main_loop_until(lambda: got)
    assert set(got[0]) == {"text", "html"}  # what fits is taken
    monkeypatch.setattr(clipboard, "WORDS_AT_MOST", 99)
    clipboard.Reading(source, list(source.parts), got.append)
    main_loop_until(lambda: len(got) > 1)
    assert set(got[1]) == {"html"}


def test_only_files_of_this_computer_are_taken_from_a_list():
    listed = "#x\r\nfile:///a/b%20c\r\nfile://elsewhere/d\r\nhttp://e/f\r\nfile:///g%00h\r\n"
    assert clipboard.uri_paths(listed) == ["/a/b c"]


def test_a_line_that_is_no_address_is_passed_over():
    assert clipboard.uri_paths("file://[\nfile:///a") == ["/a"]


def test_half_a_letter_from_the_app_does_not_break_the_clipboard():
    handle = clipboard.words_file({"text": "a\ud800b", "html": "\udfff"})
    words = clipboard.read_words(handle)
    os.close(handle)
    assert words == {"text": "a\ufffdb", "html": "\ufffd"}
    assert clipboard.offered(words, [], False)


def test_too_many_words_from_the_app_are_refused(monkeypatch):
    rig = Rig({})
    rig.clipboard.pressed()
    monkeypatch.setattr(clipboard, "WORDS_AT_MOST", 4)
    assert rig.copy({"text": "four"})["ok"]
    assert rig.copy({"text": "x" * 40}) == {"id": 1, "ok": False, "why": "too much text"}


def test_a_password_manager_s_mark_reaches_the_app():
    rig = Rig({"text/plain": b"p", clipboard.SECRET: b"secret"})
    assert rig.ask("clip-peek")["sensitive"]
    assert rig.ask("clip-get")["sensitive"]


def test_pasted_files_are_refused_like_opened_ones(tmp_path):
    """Only a copy that another app put there is taken without the look at where it lies."""
    rig = Rig({})
    asked = []

    class Files:
        def offer(self, path, write, ours):
            asked.append((path, write, ours))

    rig.clipboard.files = Files()
    copy = rig.clipboard.copies.folder / "1/a.txt"
    link = rig.clipboard.copies.folder / "way-out"
    rig.clipboard.copies.folder.mkdir(parents=True, exist_ok=True)
    link.symlink_to(tmp_path)
    listed = f"file://{tmp_path}/theirs\nfile://{copy}\nfile://{link}/theirs\n"
    rig.clipboard.give({"files": listed.encode()}, lambda words, files: None)
    assert [(write, ours) for _, write, ours in asked] == [(False, False), (False, True), (False, False)]


# --- with the app ---

with_android = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
        and CLIPS.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


class World:
    def __init__(self, desk: Desk):
        self.desk, self.you = desk, Person(desk)
        self.home = desk.folder / "home"
        self.home.mkdir(exist_ok=True)
        self.count = 0
        link = desk.folder / "clips.sock"
        helper = ["env", f"PYTHONPATH={ROOT / 'host'}", "python3", "-m", "kitedroid.daemon"]
        desk.start([*helper, "--app", str(link), "org.kitedroid.App", "Clips"], name="helper")
        wait_for(link.exists, "the helper's socket")
        given = [f"{name}={os.environ[name]}" for name in ("KD_PREPARED", "KD_NATIVE", "CLASSPATH")]
        start = ["python3", "tools/boxed.py", "--level", "I", "--package", str(CLIPS), "--link", str(link)]
        data = ["--data", str(desk.folder / "data"), APP, "org.kitedroid.Main", "--app", "@app"]
        desk.start(["env", *given, *start, *data], name="app", cwd=ROOT)
        self.seen = 0
        self.said("ready", START)

    # --- what the app says ---

    def lines(self) -> list[str]:
        found = [
            line.partition(" clips: ")[2] for line in self.desk.log("app").splitlines() if " clips: " in line
        ]
        return found[self.seen :]

    def said(self, text: str, timeout: float = 20) -> str:
        return wait_for(
            lambda: next((line for line in self.lines() if line.startswith(text)), None),
            f"the app to say '{text}'; it said {self.lines()[-20:]}",
        )

    def forget(self) -> None:
        """What was said until now is past."""
        self.seen += len(self.lines())

    def press(self, button: str) -> None:
        self.forget()
        self.you.press(button)

    # --- the desktop's program ---

    def program(self, *words: str) -> str:
        self.count += 1
        name = f"program{self.count}"
        self.desk.start(["python3", str(PROGRAM), *words], name=name)
        return name

    def printed(self, name: str) -> dict:
        def line():
            found = [one for one in self.desk.log(name).splitlines() if one.startswith("{")]
            return json.loads(found[-1]) if found else None

        return wait_for(line, f"{name} to say something; its log: {self.desk.log(name)[-500:]}")

    def close(self, title: str) -> None:
        # Nothing to close is no fault.
        if title in self.desk.run(["swaymsg", "-t", "get_tree"]).decode():
            self.desk.run(["swaymsg", f'[title="{title}"] kill'])
        self.you.wait_still()

    def offer(self, *words: str) -> None:
        self.close("made up offer")
        name = self.program("offer", *words)
        self.printed(name)
        self.you.press("SOURCE")
        wait_for(lambda: self.printed(name) == {"offered": words[0]}, "the program to put it there")

    def on_clipboard(self) -> dict:
        found = self.printed(self.program("take"))
        wait_for(
            lambda: "made up take" not in self.desk.run(["swaymsg", "-t", "get_tree"]).decode(),
            "the program to end",
        )
        return found


@pytest.fixture
def world():
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        try:
            yield World(desk)
        finally:
            for name in ("helper", "app"):
                print(f"== {name}", desk.log(name)[-40000:])


@with_android
def test_copy_and_paste_both_ways(world):
    # Out of the app: words, rich words, a picture, a file.
    world.press("Copy")
    world.said("copied")
    assert world.on_clipboard()["text/plain;charset=utf-8"] == "copied in the app"
    world.press("Rich")
    world.said("copied")
    found = world.on_clipboard()
    assert found["text/html"] == "<b>bold words</b>"
    assert found["text/plain;charset=utf-8"] == "bold words"
    world.press("Picture")
    world.said("copied")
    found = world.on_clipboard()
    assert found["image/png"] > 50 and found["text/uri-list"].startswith("file:")
    world.press("File")
    world.said("copied")
    assert world.on_clipboard()["files"] == ["notes of the app"]
    # A password is marked, so that histories leave it out.
    world.press("Secret")
    world.said("copied")
    assert "x-kde-passwordManagerHint" in world.on_clipboard()["mimes"]
    # The app's own clip comes back as it was, and it clears what it put there.
    world.press("Paste")
    world.said("clip of 1, secret")
    world.said("text hunter-two")
    world.press("Wipe")
    world.said("wiped")
    assert "text/plain;charset=utf-8" not in world.on_clipboard()["mimes"]

    # Into the app.
    world.offer("text")
    world.press("Paste")
    world.said("text from the desktop")
    world.press("Peek")
    assert world.said("peek") == "peek true text/plain"
    world.offer("html")
    world.press("Paste")
    world.said("html <i>rich words</i>")
    world.offer("png")
    world.press("Paste")
    world.said("file image/png")
    note = world.home / "from-the-desktop.txt"
    note.write_text("a file of the person's")
    world.offer("file", str(note))
    world.press("Paste")
    assert world.said("file ").endswith("a file of the person's")


@with_android
def test_an_app_without_the_keyboard_gets_and_puts_nothing(world):
    world.press("Later")
    # Another program comes to the front with a secret of its own before the app looks.
    world.offer("text")
    assert world.said("peek", 30) == "peek false"
    world.said("paste none")
    world.said("copied from the background")
    assert world.on_clipboard()["text/plain;charset=utf-8"] == "from the desktop"


@with_android
def test_an_app_is_told_that_links_and_shares_are_answered(world):
    world.press("Answers")
    for kind in ("web", "mail", "share"):
        world.said(f"{kind} true")
    world.said("market false")


# --- drag and drop ---


def carry(world: World, start: tuple[int, int], end: tuple[int, int]) -> None:
    """Holds until it is a long press, then drags there and lets go."""
    you = world.you
    you.wait_still()
    you._move(*start)
    you.desk.pointer.button(True)
    time.sleep(1.2)
    for step in range(1, 31):
        time.sleep(0.02)
        you._move(start[0] + (end[0] - start[0]) * step // 30, start[1] + (end[1] - start[1]) * step // 30)
    time.sleep(0.3)
    you.desk.pointer.button(False)


@with_android
def test_dragged_out_of_the_app_a_picture_reaches_a_program(world):
    name = world.program("drop")
    world.printed(name)
    world.you.wait_still()
    world.forget()
    carry(world, world.you.find_text("Carry"), world.you.find_text("TARGET"))
    world.said("drag Carry began true")
    found = wait_for(lambda: "files" in world.printed(name) and world.printed(name), "the drop")
    assert found["files"][0].startswith("\ufffdPNG")
    world.said("ended true")


@with_android
def test_a_drag_that_is_the_apps_own_stays_in_it(world):
    name = world.program("drop")
    world.printed(name)
    world.you.wait_still()
    world.forget()
    keep, zone = world.you.find_text("Keep"), world.you.find_text("Drop here")
    carry(world, keep, world.you.find_text("TARGET"))
    world.said("drag Keep began true")
    world.said("ended false")
    assert len(world.desk.log(name).splitlines()) == 1, "a program was given the app's own drag"
    world.forget()
    carry(world, keep, zone)
    world.said("dropped, local Keep")
    world.said("file image/png")
    world.said("ended true")


@with_android
def test_dragged_from_the_desktop_into_the_app(world):
    note = world.home / "dragged.txt"
    note.write_text("dragged by the person")
    world.offer("file", str(note))
    world.you.wait_still()
    zone = world.you.find_text("Drop here")
    world.forget()
    carry(world, world.you.find_text("SOURCE"), zone)
    world.said("started")
    assert world.said("file ").endswith("dragged by the person")
    world.said("ended true")
