"""Starting at login: the file is there only while an app may run in the background, it names no app, and
login starts those apps alone, one after the other."""

from pathlib import Path

from kitedroid import autostart, manage, settings
from kitedroid.paths import Paths
from test_install import APP
from test_manage import apps, filled, menu  # noqa: F401


def background(library, word: str) -> None:
    settings.change(library.folder(APP) / "settings.json", autostart.NAME, word)


def test_the_file_is_there_only_while_an_app_has_the_yes(tmp_path, apps, menu):  # noqa: F811
    filled(tmp_path, apps)
    into = tmp_path / "config/autostart"
    file = into / autostart.FILE
    autostart.sync(apps, into)
    assert not into.exists(), "nothing at all without a yes"
    manage.set_for_app(apps, menu, APP, autostart.NAME, "on", into)
    assert APP not in file.read_text() and "Exec=kite-droid login\n" in file.read_text()
    manage.set_for_app(apps, menu, APP, autostart.NAME, "off", into)
    assert not file.exists()
    manage.set_for_app(apps, menu, APP, autostart.NAME, "on", into)
    manage.uninstall(apps, menu, tmp_path / "logs", APP, keep_data=True, at_login=into)
    assert not file.exists()


def test_login_starts_the_allowed_apps_and_not_what_was_stopped(tmp_path, apps):  # noqa: F811
    filled(tmp_path, apps)
    where = Paths(tmp_path / "share", tmp_path / "config/kite-droid", tmp_path / "state", tmp_path / "run")
    asked = []

    def ask(request: dict, start: bool) -> dict:
        asked.append((request["app"], start))
        return {"ok": True}

    def login(prepared: bool = True) -> list:
        asked.clear()
        autostart.login(where, apps, lambda _: prepared, ask)
        return asked

    assert login() == [], "no yes"
    background(apps, "on")
    assert login() == [(APP, True)]
    assert login(prepared=False) == [], "preparing shows a window"
    (apps.folder(APP) / autostart.STOPPED).touch()
    assert login() == []


def test_a_question_closed_without_an_answer_is_not_put_again(tmp_path: Path):
    file = tmp_path / "settings.json"
    assert not settings.was_asked(file, autostart.NAME)
    settings.note_asked(file, autostart.NAME)
    assert settings.was_asked(file, autostart.NAME)
    assert settings.decided(file, autostart.NAME) is None
