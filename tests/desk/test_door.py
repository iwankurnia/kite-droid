"""`kite-droidd` answers an app's file requests on the app's own socket, with a made-up app asking."""

import shutil
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import Desk, in_container, wait_for

pytestmark = pytest.mark.skipif(
    not (in_container() and shutil.which("sway")),
    reason="the desktop is in its own container: tools/kd test",
)

HOST = Path(__file__).resolve().parents[2] / "host"

# It asks one after the other, writes into the file it is handed and prints each answer.
APP = """
import json, os, socket, sys
link = socket.socket(socket.AF_UNIX)
link.connect(sys.argv[1])
heard, handles = bytearray(), []
def ask(number, do, **fields):
    link.sendall(json.dumps({"id": number, "do": do, **fields}).encode() + b"\\n")
    while True:
        while b"\\n" not in heard:
            data, files, _, _ = socket.recv_fds(link, 65536, 4)
            assert data
            heard.extend(data)
            handles.extend(files)
        line, _, rest = bytes(heard).partition(b"\\n")
        heard[:] = rest
        said = json.loads(line)
        # Events of the window come in between.
        if said.get("id") == number:
            print(line.decode(), flush=True)
            return said, handles
assert ask(1, "hello", version=1)[0]["features"] == ["files"]
made = ask(2, "make", key="own.Pictures", name="drawn.txt")[0]["file"]
ask(3, "open", key="own.Pictures", rel=made["rel"], mode="w")
handle = handles.pop()
os.write(handle, b"from the app")
ask(4, "delete", key="own.Pictures", rel=made["rel"])
ask(5, "make", key="own.Music", name="stays.txt")
ask(6, "pick", kind="open")
"""


def test_the_helper_serves_an_apps_files():
    with Desk() as desk:
        path = desk.folder / "app.sock"
        helper = ["env", f"PYTHONPATH={HOST}", "python3", "-m", "kitedroid.daemon"]
        desk.start([*helper, "--app", str(path), "org.kitedroid.MadeUp", "Made up"], name="helper")
        wait_for(path.exists, "the helper's socket")
        desk.start(["python3", "-c", APP, str(path)], name="app")
        try:
            wait_for(lambda: '"id":6' in desk.log("app"), "the last answer")
        finally:
            print(desk.log("helper"), desk.log("app"))
        said = desk.log("app")
        assert "there is no file window here" in said and said.count('"ok":true') == 5
        home = desk.folder / "home"
        assert (home / "Music/Made up/stays.txt").is_file()
        assert not (home / "Pictures/Made up/drawn.txt").exists()
        assert (home / ".local/share/Trash/files/drawn.txt").read_text() == "from the app"
