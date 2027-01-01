"""Android's "open", "save as", "choose folder" and pickers in a real app: our test app in its box, the
desktop's own file window, and a person at it. What the app then does with what it was given is in its log."""

import hashlib
import json
import os
import shutil
import struct
import time
import zlib
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container, wait_for
from person import Person
from test_app_window import HELLO, ROOT, family

DOCS = ROOT / "build/tests/docs.apk"
APP = "org.kitedroid.docs"
WHO = "Android app “Docs”"
# Longer than the ten seconds of a desktop's own program: a whole Android app starts.
START = 40

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and HELLO.exists()
        and DOCS.exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)


class World:
    """The desktop with Docs open on it; `restart` ends the app and starts it again with what it had."""

    def __init__(self, desk: Desk):
        self.desk, self.you = desk, Person(desk)
        self.home = desk.folder / "home"
        self.documents = self.home / "Documents"
        (self.documents / "sub").mkdir(parents=True)
        for name in ("a.txt", "b.txt"):
            (self.documents / name).write_text(f"this is {name}")
        self.runs = 0
        self.start()

    def start(self) -> None:
        self.runs += 1
        link = self.desk.folder / f"run{self.runs}.sock"
        helper = ["env", f"PYTHONPATH={ROOT / 'host'}", "python3", "-m", "kitedroid.daemon"]
        # The folder beside the socket, which holds what is kept, has the app's id: the same every time.
        self.desk.start([*helper, "--app", str(link), "org.kitedroid.App", "Docs"], name=f"helper{self.runs}")
        wait_for(link.exists, "the helper's socket")
        given = [f"{name}={os.environ[name]}" for name in ("KD_PREPARED", "KD_NATIVE", "CLASSPATH")]
        start = ["python3", "tools/boxed.py", "--level", "I", "--package", str(DOCS), "--link", str(link)]
        data = ["--data", str(self.desk.folder / "data"), APP, "org.kitedroid.Main", "--app", "@app"]
        self.desk.start(["env", *given, *start, *data], name=f"app{self.runs}", cwd=ROOT)
        self.said("ready", START)

    def restart(self) -> None:
        own = [one for one in self.nodes("Docs") if "Android app" not in one["name"]]
        self.desk.run(["swaymsg", f"[con_id={own[0]['id']}] kill"])
        wait_for(lambda: not self.nodes("Docs"), "the app's window to go")
        pid = self.desk.pid_of(f"app{self.runs}")
        wait_for(lambda: not Path(f"/proc/{pid}/task").exists() or len(family(pid)) == 1, "the app to end")
        self.start()

    # --- what the app says ---

    def log(self) -> str:
        return self.desk.log(f"app{self.runs}")

    def lines(self) -> list[str]:
        return [line.partition(" docs: ")[2] for line in self.log().splitlines() if " docs: " in line]

    def said(self, text: str, timeout: float = 20) -> str:
        """The first line that begins with this, waited for."""
        found = wait_for(
            lambda: next((line for line in self.lines() if line.startswith(text)), None),
            f"the app to say '{text}'; it said {self.lines()[-20:]}",
        )
        return found

    # --- the desktop ---

    def nodes(self, title: str) -> list[dict]:
        tree = [json.loads(self.desk.run(["swaymsg", "-t", "get_tree"]))]
        found = []
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid") and title in (node.get("name") or ""):
                found.append(node)
        return found

    def window(self, title: str = WHO) -> dict:
        node = wait_for(lambda: self.nodes(title), f"a window '{title}'\n{self.log()[-3000:]}")[0]
        self.you.wait_still()
        return node

    def gone(self) -> None:
        wait_for(lambda: not self.nodes("Android app"), "the file window to go")

    # --- the person ---

    def press(self, button: str) -> None:
        self.you.press(*self.you.find_text(button))

    def accept(self, node: dict) -> None:
        """The button at the top right: Open, Select or Save."""
        place = node["rect"]
        self.you.press(place["x"] + place["width"] - 48, place["y"] + 23)

    def cancel(self, node: dict) -> None:
        place = node["rect"]
        self.you.press(place["x"] + 47, place["y"] + 23)

    def choose(self, button: str, path: Path) -> None:
        """Presses the app's button and takes `path` in the window that comes."""
        self.press(button)
        node = self.window()
        self.you.type(str(path))
        self.accept(node)
        self.gone()


@pytest.fixture
def world():
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        it = None
        try:
            it = World(desk)
            yield it
        finally:
            if it:
                print(desk.log(f"helper{it.runs}")[-2000:], it.log()[-5000:])


def thumbnail(world: World, path: Path) -> None:
    """A picture in the desktop's cache, as a file manager would have made it."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    head = struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)
    rows = (b"\0" + b"\x30\x60\x90" * 8) * 8
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + chunk(b"IDAT", zlib.compress(rows))
    folder = world.home / ".cache/thumbnails/normal"
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.md5(path.as_uri().encode(), usedforsecurity=False).hexdigest()
    picture = folder / f"{name}.png"
    picture.write_bytes(png + chunk(b"IEND", b""))
    # The app writes the file before it asks: a picture older than the file is not shown.
    later = time.time() + 600
    os.utime(picture, (later, later))


def test_open_save_and_keep_over_a_restart(world):
    b = world.documents / "b.txt"
    thumbnail(world, b)
    world.choose("Open", b)
    world.said("result 1 done")
    assert world.said("resolves") == "resolves true"
    assert world.said("name") == "name b.txt size 13 type text/plain document true"
    assert world.said("read [") == "read [this is b.txt]"
    assert world.said("may write") == "may write true"
    assert world.said("after wa") == "after wa [this is b.txt+more]"
    assert world.said("after rw") == "after rw [This is b.txt+more]"
    assert world.said("after wt") == "after wt [short]"
    assert world.said("persisted") == "persisted 1"
    assert world.said("thumbnail") == "thumbnail 8x8"
    assert b.read_text() == "short"
    # The caller was paused under the desktop's window and came back, and was never stopped.
    # (The app is made anew once at its start, as the window's size comes.)
    asked = world.lines()[world.lines().index("resolves true") :]
    assert "paused" in asked and "stopped" not in asked, asked
    assert str(world.home) not in world.log()

    world.press("Save")
    node = world.window(f"{WHO}: save a file")
    world.you.type("kept")
    world.accept(node)
    world.said("result 3 done")
    assert world.said("persisted 2")
    assert (world.documents / "kept.txt").read_text() == "saved by the app"

    # What is not kept is forgotten at the end; what is kept is there again.
    world.choose("Content", world.documents / "a.txt")
    world.said("result 5 done")
    assert "not persisted" in world.lines()

    world.restart()
    # A pick before anything asked what is kept: its answer must not wait for a question of its own.
    world.choose("Content", world.documents / "a.txt")
    world.said("result 5 done", 10)
    # Also of a chooser around a picker.
    assert world.said("resolves") == "resolves true"
    world.press("Kept")
    world.said("Kept done")
    assert world.said("kept ") == "kept 2"
    assert "kept file [short] write true" in world.lines()
    assert "kept file [saved by the app] write true" in world.lines()

    world.press("Release")
    world.said("Release done")
    assert world.said("released") == "released, kept 0"
    world.restart()
    world.press("Kept")
    assert world.said("kept ") == "kept 0"
    # Forgotten by the desktop's side too.
    notes = next(world.desk.folder.glob("org.kitedroid.App/kept.json"))
    assert "b.txt" not in notes.read_text()


def test_a_folder_is_listed_and_changed(world):
    sub = world.documents / "sub"
    (sub / "old.txt").write_text("old")
    (world.documents / "secret.txt").write_text("not for the app")
    (sub / "way out").symlink_to(world.documents / "secret.txt")
    world.choose("Folder", sub)
    world.said("result 4 done")
    assert world.said("folder") == "folder sub holds [old.txt]"
    assert world.said("made") == "made made.txt [in the folder]"
    assert world.said("may write child") == "may write child true"
    assert world.said("renamed") == "renamed renamed.txt"
    assert world.said("deleted") == "deleted true"
    assert world.said("deep") == "deep [deep down] child true"
    assert world.said("now") == "now [inner, old.txt]"
    assert (sub / "inner/deep.txt").read_text() == "deep down"
    assert not (sub / "made.txt").exists() and not (sub / "renamed.txt").exists()

    world.restart()
    world.press("Kept")
    assert world.said("kept folder") == "kept folder holds [inner, old.txt]"


def test_several_photos_and_what_was_never_given(world):
    world.press("Several")
    node = world.window(f"{WHO}: choose files")
    place = node["rect"]
    # A band drawn over the first two rows.
    right = place["x"] + place["width"] - 60
    world.you.drag(right, place["y"] + 162, place["x"] + 300, place["y"] + 128)
    world.accept(node)
    world.said("result 2 done")
    assert world.said("several") == "several [this is a.txt, this is b.txt]"

    world.choose("Photo", world.documents / "a.txt")
    world.said("result 6 done")

    world.press("Wrong")
    world.said("Wrong done")
    assert world.said("wrong: File").startswith("wrong: FileNotFoundException")
    assert "wrong: may read false" in world.lines() and "wrong: not persisted" in world.lines()
    assert str(world.home) not in world.log()

    # Cancelled, and asked again without a press between: no window, and never a wait.
    world.press("Open")
    world.cancel(world.window())
    assert world.said("result 1 cancelled")
    world.press("Open")
    world.cancel(world.window())
    wait_for(lambda: world.lines().count("result 1 cancelled") == 2, "the second answer")
