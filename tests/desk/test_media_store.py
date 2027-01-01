"""The person's pictures and songs in a real app: our test app in its box looks for them by MediaStore, by
path, by a link and by guessing, with the folders not shown and shown. What it found is in its log."""

import contextlib
import json
import os
import shutil
import struct
import time
import zlib
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, SCREEN, Desk, DeskError, in_container, wait_for
from person import Person
from test_app_window import HELLO, ROOT, known_apps, package_of

APP_FILE = ROOT / "build/tests/media.apk"
APP = "org.kitedroid.media"
# A whole Android app starts: so many times the wait for a desktop's program.
START_TRIES = 6

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
        and APP_FILE.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


def png(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    rows = (b"\0" + b"\x60" * width) * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def song(title: str, artist: str) -> bytes:
    """An MP3 with its tags and a few frames of silence."""

    def frame(name: bytes, text: str) -> bytes:
        body = b"\x03" + text.encode()
        return name + struct.pack(">I", len(body)) + b"\0\0" + body

    tags = frame(b"TIT2", title) + frame(b"TPE1", artist) + frame(b"TALB", "Made Up")
    size = bytes((len(tags) >> shift) & 0x7F for shift in (21, 14, 7, 0))
    return b"ID3\x03\0\0" + size + tags + (b"\xff\xfb\x90\x00" + bytes(413)) * 40


class World:
    def __init__(self, desk: Desk, shown: bool):
        self.desk = desk
        home = desk.folder / "home"
        for name in ("Pictures/.hidden", "Videos", "Music", "Documents"):
            (home / name).mkdir(parents=True)
        (home / "Pictures/holiday.png").write_bytes(png(40, 30))
        (home / "Pictures/.hidden/secret.txt").write_text("hidden")
        (home / "Music/one.mp3").write_bytes(song("First Song", "Nobody"))
        (home / "Documents/private.txt").write_text("not for the app")
        (home / "Pictures/way out").symlink_to(home / "Documents/private.txt")
        self.home = home
        # The switches, where the helper looks for them: beside the socket, in the app's folder.
        folder = desk.folder / "org.kitedroid.App"
        folder.mkdir(mode=0o700)
        if shown:
            (folder / "settings.json").write_text(json.dumps({"pictures": True, "music": True}))
        link = desk.folder / "run.sock"
        helper = ["env", f"PYTHONPATH={ROOT / 'host'}", "python3", "-m", "kitedroid.daemon"]
        desk.start([*helper, "--app", str(link), "org.kitedroid.App", "Media"], name="helper")
        wait_for(link.exists, "the helper's socket")
        given = [f"{name}={os.environ[name]}" for name in ("KD_PREPARED", "KD_NATIVE", "CLASSPATH")]
        start = ["python3", "tools/boxed.py", "--level", "I", "--package", str(APP_FILE), "--link", str(link)]
        if shown:
            for place, name in (("Pictures", "Pictures"), ("Music", "Music")):
                start += ["--shared", f"{place}={home / name}"]
        data = ["--data", str(desk.folder / "data"), APP, "org.kitedroid.Main", "--app", "@app"]
        desk.start(["env", *given, *start, *data], name="app", cwd=ROOT)

    def lines(self) -> list[str]:
        return [
            one.rpartition(" media: ")[2] for one in self.desk.log("app").splitlines() if " media: " in one
        ]

    def said(self, text: str, tries: int = 1) -> str:
        """The first line that begins with this, waited for, `tries` times as long as a desktop's program."""
        found = lambda: next((line for line in self.lines() if line.startswith(text)), None)
        for _ in range(tries - 1):
            with contextlib.suppress(DeskError):
                return wait_for(found, text)
        return wait_for(found, f"the app to say '{text}'\n{self.desk.log('app')[-3000:]}")


@pytest.fixture(params=[False, True], ids=["not allowed", "allowed"])
def world(request):
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        it = None
        try:
            it = World(desk, request.param)
            it.shown = request.param
            yield it
        finally:
            if it:
                print(
                    desk.log("helper")[-2000:],
                    "\n".join(
                        one
                        for one in desk.log("app").splitlines()
                        if " media" in one or "kite-droid" in one or "Exception" in one or "\tat " in one
                    ),
                )


def test_what_an_app_finds(world):
    world.said("done", START_TRIES)
    said = {line.split(" ")[0] + " " + line.split(" ")[1]: line for line in world.lines() if " " in line}
    if world.shown:
        assert world.said("holds IMAGES") == "holds IMAGES true"
        assert world.said("holds VIDEO") == "holds VIDEO false"
        assert world.said("start images") == "start images 1 [holiday.png|40|30]"
        assert world.said("start songs") == "start songs 1 [First Song|Nobody|Made Up]"
        assert world.said("path Pictures/holiday.png") == "path Pictures/holiday.png read 4"
        assert world.said("sdcard") == "sdcard read 4"
        assert world.said("lists") == "lists Pictures [.hidden, holiday.png, way out]"
    else:
        assert world.said("holds IMAGES") == "holds IMAGES false"
        assert world.said("start images") == "start images 0 []"
        assert world.said("start songs") == "start songs 0 []"
        assert "failed" in world.said("path Pictures/holiday.png")
        assert "failed" in world.said("sdcard")
    assert world.said("start videos") == "start videos 0 []"
    # Never, shown or not: what is not shown, what a link points to outside, a guess, and a write.
    for what in ("path Documents/private.txt", "path Pictures/way out", "guess media", "guess key"):
        assert "failed" in world.said(what), said
    assert "failed" in world.said("write into Pictures") or not world.shown
    assert not (world.home / "Pictures/planted").exists()

    # The app's own saves go into its folder, without a question, and it reads them back.
    assert world.said("save ") == "save reads [saved by the app]"
    assert world.said("descriptor names home") == "descriptor names home false"
    assert world.said("saved at") == "saved at /data/media/0/Pictures/Media/drawn.png"
    assert (world.home / "Pictures/Media/drawn.png").read_bytes() == b"saved by the app"
    assert world.said("download") == "download 8 [from a web]"
    assert (world.home / "Downloads/Media/fetched.txt").read_text() == "from a web"

    # A new file is told of without a restart, and only where the folder is shown.
    (world.home / "Pictures/later.png").write_bytes(png(8, 6))
    if world.shown:
        world.said("changed images 3")
    else:
        assert not any("later.png" in line for line in world.lines())


# --- the question, with a person at it ---


class Asker:
    """Media without any folder, and a person who touches it: it then asks for pictures and music."""

    def __init__(self, world: World):
        self.world, self.desk, self.you = world, world.desk, Person(world.desk)
        self.settings = self.desk.folder / "org.kitedroid.App/settings.json"
        world.said("done", START_TRIES)

    def nodes(self, title: str) -> list[dict]:
        tree = [json.loads(self.desk.run(["swaymsg", "-t", "get_tree"]))]
        found = []
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid") and title in (node.get("name") or ""):
                found.append(node)
        return found

    def touch(self) -> None:
        """A tap while the app is made anew for its window's size, just after its start, gets lost: then once
        more, as a person does."""
        before = self.touched()
        for _ in range(3):
            self.tap()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if self.touched() > before:
                    return
                time.sleep(0.02)
        raise AssertionError("the app got none of three taps")

    def touched(self) -> int:
        return self.world.lines().count("touched")

    def tap(self) -> None:
        place = wait_for(lambda: [one for one in self.nodes("Media") if one["name"] == "Media"], "the app")[0]
        rect = place["rect"]
        self.you.press(rect["x"] + rect["width"] // 2, rect["y"] + rect["height"] // 2, still=False)

    def question(self, folder: str) -> dict:
        title = f"Let Media see your {folder} folder?"
        node = wait_for(lambda: self.nodes(title), f"{title}\n{self.desk.log('helper')[-2000:]}")[0]
        # Its buttons cannot be pressed for the first second.
        time.sleep(1.5)
        self.you.wait_still()
        return node

    def answers(self) -> list[str]:
        return [one for one in self.world.lines() if one.startswith("asked ")]

    def answered(self, times: int) -> str:
        wait_for(lambda: len(self.answers()) >= times, f"answer {times}\n{self.desk.log('app')[-2000:]}")
        return self.answers()[times - 1]

    def kept(self) -> dict:
        return json.loads(self.settings.read_text()) if self.settings.exists() else {}


@pytest.fixture
def asker():
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        try:
            yield Asker(World(desk, False))
        finally:
            print(desk.log("helper")[-3000:], desk.log("app")[-3000:])


def test_no_is_kept_and_yes_is_told_to_the_app(asker):
    asker.touch()
    asker.question("Pictures")
    # One question at a time.
    assert not asker.nodes("see your Music")
    assert asker.answers() == [] and asker.kept() == {}
    asker.you.press(*asker.you.find_text("Don't allow"))
    asker.question("Music")
    asker.you.key("Tab")  # from "Don't allow", which has the focus, to "Allow"
    asker.you.key("Return")
    assert asker.answered(1) == "asked [-1, 0] holds false true"
    assert asker.kept() == {"pictures_refused": True, "music": True}
    notice = wait_for(lambda: asker.nodes("Media must start again"), "the word about starting again")[0]
    asker.desk.run(["swaymsg", f"[con_id={notice['id']}] kill"])
    wait_for(lambda: not asker.nodes("must start again"), "the notice to go")
    # The first no lets the app ask once more; the second is the last.
    asker.touch()
    asker.question("Pictures")
    asker.you.key("Return")
    assert asker.answered(2) == "asked [-1, 0] holds false true"
    asker.touch()
    assert asker.answered(3) == "asked [-1, 0] holds false true"
    assert not asker.nodes("Let Media")


def test_a_question_closed_unanswered_keeps_nothing_and_waits_for_the_next_start(asker):
    asker.touch()
    for folder in ("Pictures", "Music"):
        node = asker.question(folder)
        asker.desk.run(["swaymsg", f"[con_id={node['id']}] kill"])
    assert asker.answered(1) == "asked [-1, -1] holds false false"
    assert asker.kept() == {}
    asker.touch()
    assert asker.answered(2) == "asked [-1, -1] holds false false"
    assert not asker.nodes("Let Media")


def test_the_person_may_give_another_folder(asker):
    other = asker.world.home / "Documents/shots"
    other.mkdir()
    asker.touch()
    asker.question("Pictures")
    asker.you.press(*asker.you.find_text("Choose another folder"))
    window = wait_for(lambda: asker.nodes("Choose the folder to show as Pictures"), "the folder window")[0]
    asker.you.wait_still()
    asker.you.type(str(other))
    place = window["rect"]
    asker.you.press(place["x"] + place["width"] - 48, place["y"] + 23)
    wait_for(lambda: asker.kept().get("pictures") is True, "the folder to be kept")
    assert asker.kept()["pictures_folder"] == str(other)


BUTTONS = """
import sys
from gi.repository import GLib, Gtk
from kitedroid import life

Gtk.init()
notice = life.Notice("a", "b", "", [("Allow", lambda: None)], lambda: None, wait=int(sys.argv[1]))
button = notice.window.get_child().get_last_child().get_first_child()
loop = GLib.MainLoop()
print("at once", button.get_sensitive(), flush=True)
GLib.timeout_add(600, lambda: print("later", button.get_sensitive(), flush=True) or loop.quit())
loop.run()
"""


@pytest.mark.parametrize("wait, at_once", [(0, True), (300, False)])
def test_a_question_cannot_be_answered_by_a_press_meant_for_something_else(wait, at_once):
    with Desk() as desk:
        command = ["env", f"PYTHONPATH={ROOT / 'host'}", "python3", "-c"]
        gtk = "import gi; gi.require_version('Gtk', '4.0'); gi.require_version('GdkWayland', '4.0')\n"
        desk.start([*command, gtk + BUTTONS, str(wait)], name="buttons")
        wait_for(lambda: "later" in desk.log("buttons"), "the buttons")
        said = desk.log("buttons")
        assert f"at once {at_once}" in said and "later True" in said


# --- three real apps (tests/apps/fetch.py gets them), on a screen of a phone's size ---

ALLOWED = ("pictures", "videos", "music", "documents")


class Phone:
    """One of the real apps with the person's folders switched on, each made up here."""

    def __init__(self, desk: Desk, name: str):
        app = next(one for one in known_apps() if one["name"] == name)
        if not package_of(app).exists():
            pytest.skip("not fetched: tests/apps/fetch.py")
        desk.run(["swaymsg", "output", SCREEN, "scale", "2"])
        self.desk, self.you = desk, Person(desk)
        home = self.home = desk.folder / "home"
        for one in ("Pictures", "Videos", "Music", "Documents"):
            (home / one).mkdir(parents=True)
        picture = png(64, 48)
        for number in range(1000):
            (home / f"Pictures/p{number:04}.png").write_bytes(picture)
        for title in ("Alpha Song", "Beta Song"):
            (home / f"Music/{title}.mp3").write_bytes(song(title, "Nobody"))
        (home / "Documents/note.md").write_text("# Made up note\n")
        folder = desk.folder / "org.kitedroid.App"
        folder.mkdir(mode=0o700)
        # Notifications are refused already: Fossify Music would have the person asked.
        kept = dict.fromkeys(ALLOWED, True) | {"notifications": False}
        (folder / "settings.json").write_text(json.dumps(kept))
        link = desk.folder / "run.sock"
        helper = ["env", f"PYTHONPATH={ROOT / 'host'}", "python3", "-m", "kitedroid.daemon"]
        desk.start([*helper, "--app", str(link), "org.kitedroid.App", name], name="helper")
        wait_for(link.exists, "the helper's socket")
        given = [f"{one}={os.environ[one]}" for one in ("KD_PREPARED", "KD_NATIVE", "CLASSPATH")]
        start = ["python3", "tools/boxed.py", "--level", "W", "--package", str(package_of(app))]
        start += ["--link", str(link)]
        # Documents may be written, as for an app that has all files access.
        for place, one in (("Pictures", "Pictures"), ("Movies", "Videos"), ("Music", "Music")):
            start += ["--shared", f"{place}={home / one}"]
        start += ["--shared", f"Documents={home / 'Documents'}:w"]
        desk.start(
            ["env", *given, *start, app["id"], "org.kitedroid.Main", "--app", "@app"], name="app", cwd=ROOT
        )

    def reads(self, *words: str) -> None:
        def all_there() -> bool:
            seen = " / ".join(" ".join(word for word, _, _ in line) for line in self.you.read()).casefold()
            return all(word in seen for word in words)

        for _ in range(3):
            with contextlib.suppress(DeskError):
                wait_for(all_there, str(words))
                return
        wait_for(all_there, f"{words} on the screen\n{self.desk.log('app')[-3000:]}")

    def press(self, x: int, y: int) -> None:
        """At a place of the screen, which an app that animates never lets rest."""
        self.you.press(x, y, still=False)


@pytest.fixture
def phone(request):
    with Desk(gpu=RENDER_NODE.exists(), size=(720, 1280)) as desk:
        try:
            yield Phone(desk, request.param)
        finally:
            print(desk.log("helper")[-2000:], desk.log("app")[-3000:])


@pytest.mark.parametrize("phone", ["Fossify Gallery"], indirect=True)
def test_a_gallery_shows_a_thousand_pictures(phone):
    phone.reads("pictures", "1000")


@pytest.mark.parametrize("phone", ["Fossify Music"], indirect=True)
def test_a_music_player_lists_the_songs_by_their_titles(phone):
    phone.reads("tracks")
    phone.press(*phone.you.find_text("Tracks", 10))
    phone.reads("alpha song", "beta song", "nobody")


@pytest.mark.parametrize("phone", ["Markor"], indirect=True)
def test_a_text_editor_opens_a_folder_and_edits_a_file_in_it(phone):
    phone.reads("notebook")
    # Through its five pages of introduction: the arrow at the bottom right.
    for _ in range(6):
        phone.press(326, 602)
        time.sleep(0.8)
    # It opens in its own folder inside Documents; one level up is the person's.
    phone.reads("/data/media/0/documents")
    phone.press(25, 62)
    phone.reads("note.md")
    phone.press(*phone.you.find_text("note.md", 10))
    phone.reads("made up note")
    phone.press(60, 98)
    time.sleep(1)
    phone.you.type("edited in markor ")
    time.sleep(1)
    phone.press(218, 28)  # the disk: save
    note = phone.home / "Documents/note.md"
    wait_for(lambda: "edited in markor" in note.read_text(), "the note to be saved")
