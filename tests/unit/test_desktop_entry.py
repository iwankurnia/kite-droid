"""The menu entry of an app, from names that are trying to break out of it; the app's icons; and the
helper's client, against a made-up helper."""

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

from kitedroid import client, desktop_entry, paths
from kitedroid.paths import Problem

APP = "org.example.app"
HOSTILE = [
    " Leading space",
    "Two\nExec=rm -rf ~",
    "Return\rand\ttab",
    'Quote " and \\ backslash \\n',
    "100% %f %U",
    "[Desktop Entry]",
    "Ünïcode ☃; and = signs",
]


def info(label: str, **more) -> dict:
    return {"label": label, "labels": {}, "category": -1, **more}


def keys(text: str) -> dict[str, str]:
    """The main group's; after it comes the one action, which holds nothing of the package's."""
    main, _, action = text.partition("\n\n")
    settings = ["[Desktop Action settings]", "Name=Settings", f"Exec=kite-droid settings {APP}"]
    assert action.splitlines() == settings
    lines = main.splitlines()
    assert lines[0] == "[Desktop Entry]"
    pairs = [line.split("=", 1) for line in lines[1:]]
    assert len({key for key, _ in pairs}) == len(pairs), "a key twice"
    return dict(pairs)


def unescape(value: str) -> str:
    """As a reader of the file does it."""
    table = {"s": " ", "n": "\n", "r": "\r", "t": "\t", "\\": "\\"}
    out, at = "", 0
    while at < len(value):
        if value[at] == "\\":
            out += table[value[at + 1]]
            at += 2
        else:
            out += value[at]
            at += 1
    return out


@pytest.mark.parametrize("name", HOSTILE)
def test_a_hostile_name_stays_a_name(name, tmp_path):
    text = desktop_entry.render(APP, info(name, labels={"de-AT": name}))
    found = keys(text)
    assert unescape(found["Name"]) == name and unescape(found["Name[de_AT]"]) == name
    assert found["Exec"] == f"kite-droid run {APP}"
    assert found["X-KiteDroid-Id"] == APP
    if shutil.which("desktop-file-validate"):
        file = tmp_path / f"kite-droid-{APP}.desktop"
        file.write_text(text)
        check = ["desktop-file-validate", str(file)]
        done = subprocess.run(check, capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stdout


def test_an_id_that_is_not_one_makes_no_entry():
    for bad in ("../x", "a b", "a;rm", "a%f", ""):
        with pytest.raises(Problem):
            desktop_entry.render(bad, info("x"))


def test_locales_and_categories():
    assert desktop_entry.locale_key("de") == "de"
    assert desktop_entry.locale_key("pt-BR") == "pt_BR"
    assert desktop_entry.locale_key("es-419") == "es_419"
    assert desktop_entry.locale_key("sr-Latn-RS") == "sr_RS@latin"
    assert keys(desktop_entry.render(APP, info("x", category=0)))["Categories"] == "Game;"
    assert "Categories" not in keys(desktop_entry.render(APP, info("x", category=-1)))
    # Two tags that come to one key give one line.
    two = info("x", labels={"zh-Hans-CN": "a", "zh-CN": "b"})
    assert "Name[zh_CN]" in keys(desktop_entry.render(APP, two))


def test_the_menu_is_given_the_entry_and_the_icons_and_loses_them(tmp_path):
    version = tmp_path / "version"
    (version / "icons").mkdir(parents=True)
    for name in ("48", "128", "symbolic"):
        (version / "icons" / f"{name}.png").write_bytes(name.encode())
    menu = desktop_entry.Menu(tmp_path / "share")
    menu.add(APP, info("Example"), version)
    theme = tmp_path / "share/icons/hicolor"
    assert (theme / f"48x48/apps/kite-droid-{APP}.png").read_bytes() == b"48"
    assert (theme / f"symbolic/apps/kite-droid-{APP}-symbolic.png").exists()
    assert menu.entry(APP).stat().st_mode & 0o111
    # A version with fewer sizes leaves none of the older one's.
    (version / "icons/48.png").unlink()
    menu.add(APP, info("Example"), version)
    assert not (theme / f"48x48/apps/kite-droid-{APP}.png").exists()
    menu.remove(APP)
    assert not menu.entry(APP).exists()
    assert not [path for path in theme.rglob("*") if path.is_file()]


FAKE = """
import json, socket, sys
listening = socket.socket(socket.AF_UNIX)
listening.bind(sys.argv[1])
listening.listen()
print("kite-droidd: listening", flush=True)
for _ in range(2):
    link = listening.accept()[0]
    asked = json.loads(link.recv(4096))
    link.sendall(json.dumps({"ok": asked["app"] == "good", "why": "no such app"}).encode() + b"\\n")
    link.close()
"""


def test_a_helper_is_started_once_and_its_answers_are_passed_on(tmp_path):
    where = paths.find(
        {"HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / "run"), "XDG_STATE_HOME": str(tmp_path)}
    )
    where.sockets.parent.mkdir()
    fake = tmp_path / "fake.py"
    fake.write_text(textwrap.dedent(FAKE))
    command = [sys.executable, str(fake), str(where.sockets / client.SOCKET)]
    assert client.ask(where, {"app": "other"}, start=False) is None
    assert client.ask(where, {"app": "good"}, command=command)["ok"]
    with pytest.raises(Problem, match="no such app"):
        client.ask(where, {"app": "bad"}, command=["false"])


def test_a_helper_that_does_not_start_is_told(tmp_path):
    where = paths.find(
        {"HOME": str(tmp_path), "XDG_RUNTIME_DIR": str(tmp_path / "run"), "XDG_STATE_HOME": str(tmp_path)}
    )
    where.sockets.parent.mkdir()
    with pytest.raises(Problem, match="did not start"):
        client.ask(where, {"app": "x"}, command=["true"])
