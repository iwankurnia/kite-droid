"""kite-droid's folders, app ids, settings and command."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

from kitedroid import cli, paths, settings

HOME = {"HOME": "/h"}


def test_usual_folders():
    found = paths.find({**HOME, "XDG_RUNTIME_DIR": "/run/u"})
    assert found.apps == Path("/h/.local/share/kite-droid/apps")
    assert found.settings == Path("/h/.config/kite-droid/settings.json")
    assert found.logs == Path("/h/.local/state/kite-droid/logs")
    assert found.sockets == Path("/run/u/kite-droid")


def test_xdg_variables_count_only_when_absolute():
    found = paths.find({**HOME, "XDG_DATA_HOME": "/d", "XDG_CONFIG_HOME": "c", "XDG_STATE_HOME": ""})
    assert found.data == Path("/d/kite-droid")
    assert found.config == Path("/h/.config/kite-droid")
    assert found.state == Path("/h/.local/state/kite-droid")


def test_nothing_to_start_from():
    with pytest.raises(paths.Problem, match="HOME"):
        paths.find({})
    with pytest.raises(paths.Problem, match="XDG_RUNTIME_DIR"):
        _ = paths.find(HOME).sockets


def test_android_of_the_system_or_the_persons(tmp_path):
    own = paths.Paths(tmp_path, tmp_path, tmp_path, None, system_parts=tmp_path / "usr")
    assert own.android == tmp_path / "android"
    (tmp_path / "usr").mkdir()
    assert own.android == tmp_path / "usr"


@pytest.mark.parametrize("name", ["org.example.app", "a", "A_b.C9", "a" * 255])
def test_app_ids(name):
    assert paths.find(HOME).app(name).name == name


@pytest.mark.parametrize(
    "name", ["", ".", "..", ".hidden", "../x", "a/b", "a b", "a-b", "a\n", "a\0", "é", "a" * 256]
)
def test_names_that_are_no_app_id(name):
    with pytest.raises(paths.Problem):
        paths.find(HOME).app(name)


DEFAULTS = {name: setting.default for name, setting in settings.KNOWN.items()}
# What is set for all apps at once: not the person's folders.
EVERYWHERE = {name: value for name, value in DEFAULTS.items() if name not in settings.ONLY_FOR_AN_APP}


def test_settings(tmp_path):
    file = tmp_path / "new" / "settings.json"
    assert settings.load(file) == DEFAULTS
    assert settings.change(file, "chip", "Off") is False
    assert settings.load(file) == {**DEFAULTS, "chip": False}
    # What a newer version wrote is kept, and a value of the wrong kind is passed over.
    file.write_text(json.dumps({"chip": "no", "later": 3}))
    assert settings.load(file) == DEFAULTS
    settings.change(file, "chip", "on")
    assert json.loads(file.read_text()) == {"chip": True, "later": 3}
    for name, word in (("colour", "on"), ("chip", "maybe")):
        with pytest.raises(paths.Problem):
            settings.change(file, name, word)
    for broken in ("{", "[]", "[" * 100_000):
        file.write_text(broken)
        with pytest.raises(paths.Problem, match="remove the file"):
            settings.load(file)


def test_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert cli.main(["settings", "chip", "off"]) == 0
    assert cli.main(["--json", "settings"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {"settings": {**EVERYWHERE, "chip": False}}
    # `--json` after the command too, and a fault is answered the same way.
    assert cli.main(["logs", "x", "--json"]) == 1
    assert "not installed" in json.loads(capsys.readouterr().out)["error"]
    assert cli.main(["run", "../x", "--json"]) == 1
    assert "not an app id" in json.loads(capsys.readouterr().out)["error"]
    assert cli.main(["--json", "dance"]) == 1
    assert "dance" in json.loads(capsys.readouterr().out)["error"]
    assert cli.main(["run"]) == 1
    assert capsys.readouterr().err.startswith("kite-droid: ")
