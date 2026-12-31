"""An app's log on disk, the words of a crash, and when an app is asked whether it still answers."""

import importlib.util
import os
import stat
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

from kitedroid import logs
from kitedroid.paths import Problem

APP = "org.example.app"
LIFE = Path(__file__).resolve().parents[2] / "host/kitedroid/life.py"


def test_a_log_is_private_and_never_more_than_two_files_of_a_megabyte(tmp_path):
    folder = tmp_path / "logs"
    log = logs.Log(folder, APP)
    for number in range(400):
        log.write(f"{number:06} ".encode() + b"x" * 9993 + b"\n")
    log.close()
    log.close()
    files = sorted(folder.iterdir())
    assert [path.name for path in files] == [f"{APP}.log", f"{APP}.log.1"]
    assert all(path.stat().st_size <= logs.LARGEST for path in files)
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in files)
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert "000399 " in logs.read(folder, APP)
    logs.remove(folder, APP)
    assert not list(folder.iterdir())


def test_a_link_in_a_logs_place_is_not_followed(tmp_path):
    folder = tmp_path / "logs"
    folder.mkdir()
    other = tmp_path / "other"
    other.write_text("kept")
    os.symlink(other, folder / f"{APP}.log")
    with pytest.raises(OSError):
        logs.Log(folder, APP)
    assert logs.read(folder, APP) == "" and other.read_text() == "kept"
    with pytest.raises(Problem):
        logs.Log(folder, "../x")


def life():
    """life.py with a stand-in for GTK, which is not where this runs."""
    gi = type(sys)("gi")
    gi.repository = type(sys)("gi.repository")
    gi.repository.GdkWayland = gi.repository.Gtk = MagicMock()
    kept = {name: sys.modules.get(name) for name in ("gi", "gi.repository")}
    sys.modules.update({"gi": gi, "gi.repository": gi.repository})
    try:
        spec = importlib.util.spec_from_file_location("life_alone", LIFE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, was in kept.items():
            if was:
                sys.modules[name] = was
            else:
                del sys.modules[name]


def test_the_words_of_a_crash_are_cut_and_cleared():
    said = life().report(b"noise\nKD-CRASH java\n\x1b[31mred\x07\n" + b"y" * 1000 + b"\n" + b"z\n" * 500)
    lines = said.split("\n")
    assert lines[:2] == ["java", "[31mred"]
    assert len(lines) <= 200 and max(map(len, lines)) <= 300
    assert life().report(b"nothing of the kind") is None


def test_an_app_is_asked_only_after_input_and_once_at_a_time():
    sent, said, timers = [], [], []

    def timer(seconds, then):
        timers.append(then)
        return lambda: timers.remove(then)

    one = life().Answering(sent.append, lambda: said.append("late"), lambda: None, timer)
    assert sent == [] and timers == []
    one.input()
    one.input()
    assert sent == [1] and len(timers) == 1
    # More was done since it was asked: asked once more, after what was done.
    one.answered(1)
    assert sent == [1, 2]
    one.answered(1)
    assert len(timers) == 1
    one.answered(2)
    assert sent == [1, 2] and timers == []
    one.input()
    timers.pop()()
    assert said == ["late"]
    one.quiet()
    assert timers == []
