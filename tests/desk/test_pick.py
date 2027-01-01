"""An app's "open", "save as" and "choose folder" on the hidden desktop: `kite-droidd`, the desktop's own
portal and file window, a made-up app asking and a person answering."""

import json
import select
import shutil
import socket
import stat
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import Desk, in_container, wait_for
from person import Person

pytestmark = pytest.mark.skipif(
    not (in_container() and shutil.which("sway")),
    reason="the desktop is in its own container: tools/kd test",
)

HOST = Path(__file__).resolve().parents[2] / "host"
APP_ID = "org.kitedroid.MadeUp"
WHO = "Android app “Made up”"


class World:
    """The desktop, the app at its end of the socket, and the person."""

    def __init__(self, desk: Desk):
        self.desk, self.you = desk, Person(desk)
        self.home = desk.folder / "home"
        self.documents = self.home / "Documents"
        (self.documents / "sub").mkdir(parents=True)
        for name in ("a.txt", "b.txt"):
            (self.documents / name).write_text(f"this is {name}")
        # With a desktop entry the portal takes the app by its name.
        entries = self.home / ".local/share/applications"
        entries.mkdir(parents=True)
        entry = "[Desktop Entry]\nType=Application\nName=Made up\nExec=true\n"
        (entries / f"{APP_ID}.desktop").write_text(entry)
        rule = "interface='org.freedesktop.impl.portal.FileChooser'"
        desk.start(["dbus-monitor", "--session", rule], name="monitor")
        path = desk.folder / "app.sock"
        helper = ["env", f"PYTHONPATH={HOST}", "python3", "-m", "kitedroid.daemon"]
        desk.start([*helper, "--app", str(path), APP_ID, "Made up"], name="helper")
        wait_for(path.exists, "the helper's socket")
        self.link = socket.socket(socket.AF_UNIX)
        self.link.connect(str(path))
        self.heard = bytearray()
        self.handles: list[int] = []
        self.number = 0
        assert self.answer(self.ask("hello", version=1))["ok"]
        wait_for(lambda: self.nodes("Made up"), "the app's window")

    # --- the app ---

    def ask(self, do: str, **fields) -> int:
        self.number += 1
        self.link.sendall(json.dumps({"id": self.number, "do": do, **fields}).encode() + b"\n")
        return self.number

    def hear(self, seconds: float) -> dict | None:
        """The next line, events too."""
        while b"\n" not in self.heard:
            if not select.select([self.link], [], [], seconds)[0]:
                return None
            data, handles, _, _ = socket.recv_fds(self.link, 65536, 8)
            if not data:
                return {"ev": "gone"}
            self.heard += data
            self.handles += handles
        line, _, rest = bytes(self.heard).partition(b"\n")
        self.heard = bytearray(rest)
        return json.loads(line)

    def answer(self, number: int, seconds: float = 15) -> dict:
        while said := self.hear(seconds):
            if said.get("id") == number:
                return said
            assert said.get("ev") != "gone", self.desk.log("helper")
        raise AssertionError(f"no answer to {number}\n{self.desk.log('helper')}")

    def opened(self, key: str, rel: str = "", mode: str = "r"):
        said = self.answer(self.ask("open", key=key, rel=rel, mode=mode))
        assert said["ok"], said
        return open(self.handles.pop(0), "r+b" if mode != "r" else "rb", buffering=0)

    # --- the desktop ---

    def nodes(self, title: str) -> list[dict]:
        """The windows whose title holds this."""
        tree = [json.loads(self.desk.run(["swaymsg", "-t", "get_tree"]))]
        found = []
        while tree:
            node = tree.pop()
            tree += node.get("nodes", []) + node.get("floating_nodes", [])
            if node.get("pid") and title in (node.get("name") or ""):
                found.append(node)
        return found

    def window(self, title: str = WHO) -> dict:
        """The file window, once it is there and stands still."""
        node = wait_for(lambda: self.nodes(title), f"a window '{title}'")[0]
        self.you.wait_still()
        return node

    def gone(self) -> None:
        wait_for(lambda: not self.nodes("Android app"), "the file window to go")

    def question(self) -> dict | None:
        """GTK's own question over the file window: it has no title."""
        self.you.picture()
        return next((one for one in self.nodes("") if not one["name"]), None)

    # --- the person ---

    def accept(self, node: dict, still: bool = True) -> None:
        """The button at the top right: Open, Select or Save."""
        place = node["rect"]
        self.you.press(place["x"] + place["width"] - 48, place["y"] + 23, still=still)

    def cancel(self, node: dict) -> None:
        place = node["rect"]
        self.you.press(place["x"] + 47, place["y"] + 23)


@pytest.fixture
def world():
    with Desk() as desk:
        it = World(desk)
        try:
            yield it
        finally:
            print(desk.log("helper"), desk.log("xdg-desktop-portal-gtk")[-2000:])


def test_open_one(world):
    number = world.ask("pick", kind="open", mimes=["text/plain"])
    node = world.window(f"{WHO}: open a file")
    # It belongs to the app's window: sway floats only what has a parent.
    assert node["type"] == "floating_con"
    world.you.type(str(world.documents / "b.txt"))
    world.accept(node)
    said = world.answer(number)
    assert [(one["name"], one["write"]) for one in said["files"]] == [("b.txt", True)], said
    assert str(world.home) not in json.dumps(said)
    with world.opened(said["files"][0]["key"]) as file:
        assert file.read() == b"this is b.txt"
    asked = world.desk.log("monitor")
    assert f'string "{APP_ID}"' in asked and 'string "wayland:' in asked
    assert "All files" in asked and "What the app can open" in asked


def test_open_several(world):
    number = world.ask("pick", kind="open", many=True)
    node = world.window(f"{WHO}: choose files")
    place = node["rect"]
    # A band drawn over the first two rows.
    right = place["x"] + place["width"] - 60
    world.you.drag(right, place["y"] + 162, place["x"] + 300, place["y"] + 128)
    world.accept(node)
    said = world.answer(number)
    assert sorted(one["name"] for one in said["files"]) == ["a.txt", "b.txt"], said


def test_save_new(world):
    number = world.ask("pick", kind="save", name="x.txt")
    node = world.window(f"{WHO}: save a file")
    world.you.type("new")  # the name's first part is marked
    world.accept(node)
    said = world.answer(number)
    assert [one["name"] for one in said["files"]] == ["new.txt"], said
    assert (world.documents / "new.txt").read_bytes() == b""
    with world.opened(said["files"][0]["key"], mode="w") as file:
        file.write(b"saved")
    assert (world.documents / "new.txt").read_bytes() == b"saved"


def test_save_over_an_old_one(world):
    number = world.ask("pick", kind="save", name="x.txt")
    node = world.window(f"{WHO}: save a file")
    world.you.type("a")
    world.accept(node)
    # GTK asks whether to replace it, and is not quick to: a press of Save may come before it knows that the
    # file is there, and one on its question before that takes input. So press until the app hears.

    def answered() -> dict | None:
        if question := world.question():
            # A press of Save that crossed the question on its way leaves the question underneath.
            if not question["focused"]:
                world.desk.run(["swaymsg", f"[con_id={question['id']}] focus"])
            place = question["rect"]
            # "Replace" is the right half of the question's foot. The screen does not rest: not waited for.
            where = place["x"] + place["width"] * 3 // 4, place["y"] + place["height"] - 23
            world.you.press(*where, still=False)
        elif world.nodes(WHO):
            world.accept(node, still=False)
        said = world.hear(1)
        return said if said and said.get("id") == number else None

    said = wait_for(answered, "the file to be replaced")
    assert [one["name"] for one in said["files"]] == ["a.txt"], said
    # Untouched until the app writes.
    assert (world.documents / "a.txt").read_text() == "this is a.txt"


def test_save_where_one_may_not(world):
    locked = world.documents / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        number = world.ask("pick", kind="save", name="x.txt")
        node = world.window(f"{WHO}: save a file")
        world.you.type(str(locked / "no.txt"))
        world.accept(node)
        again = world.window("cannot be saved there")
        assert "no.txt" in again["name"] and "Made up" in again["name"]
        world.you.type("yes")
        world.accept(again)
        said = world.answer(number)
        assert [one["name"] for one in said["files"]] == ["yes.txt"], said
        assert (world.documents / "yes.txt").exists() and not list(locked.iterdir())
    finally:
        locked.chmod(0o755)


def test_choose_a_folder(world):
    number = world.ask("pick", kind="folder")
    node = world.window(f"{WHO}: choose a folder")
    world.you.type(str(world.documents / "sub"))
    world.accept(node)
    said = world.answer(number)
    assert [(one["name"], one["dir"]) for one in said["files"]] == [("sub", True)], said
    key = said["files"][0]["key"]
    assert world.answer(world.ask("make", key=key, name="in.txt"))["ok"]
    assert (world.documents / "sub/in.txt").exists()


def test_a_file_that_cannot_be_written_is_given_for_reading(world):
    """The portal does not say so (T28)."""
    (world.documents / "a.txt").chmod(0o444)
    number = world.ask("pick", kind="open")
    node = world.window()
    world.you.type(str(world.documents / "a.txt"))
    world.accept(node)
    said = world.answer(number)
    assert [one["write"] for one in said["files"]] == [False], said
    assert world.answer(world.ask("open", key=said["files"][0]["key"], mode="w"))["why"]
    assert stat.S_IMODE((world.documents / "a.txt").stat().st_mode) == 0o444


def test_cancel_and_asking_again(world):
    number = world.ask("pick", kind="open")
    node = world.window()
    # One window at a time.
    assert world.answer(world.ask("pick", kind="open"))["errno"] == 16
    assert len(world.nodes("Android app")) == 1
    world.cancel(node)
    assert world.answer(number)["why"] == "cancelled"
    world.gone()
    # Closed by the person: no window comes back until they do something in the app's own.
    for _ in range(3):
        assert world.answer(world.ask("pick", kind="open"), 5)["why"] == "cancelled"
    assert not world.nodes("Android app")
    place = world.nodes("Made up")[0]["rect"]
    world.you.press(place["x"] + place["width"] // 2, place["y"] + place["height"] // 2)
    number = world.ask("pick", kind="open")
    world.cancel(world.window())
    assert world.answer(number)["why"] == "cancelled"


def test_a_window_closed_by_the_desktop_does_not_come_back(world):
    number = world.ask("pick", kind="open")
    node = world.window()
    world.desk.run(["swaymsg", f"[con_id={node['id']}] kill"])
    assert not world.answer(number)["ok"]
    world.gone()
    assert world.answer(world.ask("pick", kind="open"), 5)["why"] == "cancelled"
    assert not world.nodes("Android app")


def test_the_app_is_closed_while_the_window_is_open(world):
    world.ask("pick", kind="open")
    world.window()
    app = world.nodes("Made up")
    own = next(one for one in app if "Android app" not in one["name"])
    world.desk.run(["swaymsg", f"[con_id={own['id']}] kill"])
    world.gone()
    wait_for(lambda: "the window was closed" in world.desk.log("helper"), "the app to be let go")


def test_the_app_ends_while_the_window_is_open(world):
    world.ask("pick", kind="save", name="x.txt")
    world.window()
    world.link.close()
    world.gone()


def test_the_portal_ends_while_the_window_is_open(world):
    number = world.ask("pick", kind="open")
    world.window()
    world.desk.run(["pkill", "-9", "-f", "^/usr/libexec/xdg-desktop-portal$"])
    said = world.answer(number)
    assert not said["ok"] and "portal ended" in said["why"], said
    # The helper goes on.
    assert world.answer(world.ask("kept"))["ok"]


def test_the_window_s_maker_ends_while_it_is_open(world):
    number = world.ask("pick", kind="open")
    world.window()
    world.desk.run(["pkill", "-9", "-f", "xdg-desktop-portal-gtk"])
    said = world.answer(number)
    assert not said["ok"] and said["why"] != "cancelled", said
    assert world.answer(world.ask("kept"))["ok"]
