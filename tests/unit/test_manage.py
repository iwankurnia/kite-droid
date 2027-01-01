"""What the person changes of an app: deletions that stay in the app's own folder, data that is kept for
its signer alone, and sizes."""

import json
import os
from pathlib import Path

import pytest
from kitedroid import desktop_entry, install, library, manage, paths, scheduler, settings
from kitedroid.door.store import Entry, Store
from test_install import APP, ONE, TWO, Box, app, part, put


@pytest.fixture
def apps(tmp_path) -> library.Library:
    return library.Library(tmp_path / "share/kite-droid/apps")


@pytest.fixture
def menu(tmp_path) -> desktop_entry.Menu:
    return desktop_entry.Menu(tmp_path / "share")


def filled(tmp_path: Path, apps: library.Library) -> tuple[Path, Path]:
    """An installed app with data, caches, and links that point at the person's own files."""
    assert put(tmp_path, apps, Box(part(), app_said=app())) == APP
    own = tmp_path / "Pictures"
    (own / "inner").mkdir(parents=True)
    (own / "inner/mine.jpg").write_bytes(b"x" * 100_000)
    data = apps.folder(APP) / "data"
    for name in ("user/files", "user/cache/deep", "user_de", "external", "shaders"):
        (data / name).mkdir(parents=True)
    (data / "user/files/kept").write_bytes(b"k" * 8192)
    (data / "user/cache/deep/made").write_bytes(b"c" * 8192)
    (data / "user/files/away").symlink_to(own)
    (data / "user/cache/away").symlink_to(own / "inner/mine.jpg")
    # A whole cache folder that is a link.
    (data / "user_de/cache").symlink_to(own)
    Store(apps.folder(APP) / "kept.json").keep("key", Entry(str(own / "inner/mine.jpg"), False, False))
    settings.change(apps.folder(APP) / "settings.json", "pictures", "on")
    (apps.folder(APP) / scheduler.FILE).write_text("{}")
    return own / "inner/mine.jpg", data


def test_clearing_the_cache_follows_no_link(tmp_path, apps):
    mine, data = filled(tmp_path, apps)
    manage.clear_cache(apps, APP)
    assert not (data / "user/cache").exists() and not os.path.lexists(data / "user_de/cache")
    assert (data / "user/files/kept").exists() and mine.stat().st_size == 100_000
    assert Store(apps.folder(APP) / "kept.json").kept


def test_a_link_on_the_way_to_a_cache_is_not_followed(tmp_path, apps):
    _, data = filled(tmp_path, apps)
    other = tmp_path / "other"
    (other / "cache").mkdir(parents=True)
    (data / "external").rmdir()
    (data / "external").symlink_to(other)
    manage.clear_cache(apps, APP)
    assert (other / "cache").is_dir() and not (data / "user/cache").exists()


def test_data_without_a_record_can_be_deleted(tmp_path, apps, menu):
    data = kept(tmp_path, apps, menu)
    (apps.folder(APP) / library.KEPT).unlink()
    apps.remove(APP)
    assert not data.exists()


def test_clearing_the_data_follows_no_link_and_forgets_the_picked_files(tmp_path, apps):
    mine, data = filled(tmp_path, apps)
    # An app can take our rights away from its folders.
    (data / "user").chmod(0)
    manage.clear_data(apps, APP)
    assert not data.exists() and mine.stat().st_size == 100_000
    assert not Store(apps.folder(APP) / "kept.json").kept
    assert not (apps.folder(APP) / scheduler.FILE).exists(), "its alarms go with what they meant"
    assert settings.load(apps.folder(APP) / "settings.json")["pictures"]
    assert apps.installed() == [APP]


def test_a_running_app_loses_nothing(tmp_path, apps):
    _, data = filled(tmp_path, apps)
    with apps.locked():
        held = apps.hold(APP)
    for deed in (manage.clear_data, manage.clear_cache, library.Library.remove, library.Library.keep_data):
        with pytest.raises(library.StillRunning):
            deed(apps, APP)
    os.close(held)
    assert (data / "user/files/kept").exists() and apps.installed() == [APP]


def test_a_deletion_that_is_cut_short_leaves_the_data_gone_and_the_app_whole(tmp_path, apps, monkeypatch):
    mine, data = filled(tmp_path, apps)

    def killed(folder):
        raise KeyboardInterrupt

    monkeypatch.setattr(library, "erase", killed)
    with pytest.raises(KeyboardInterrupt):
        manage.clear_data(apps, APP)
    monkeypatch.undo()
    assert not data.exists() and apps.installed() == [APP] and apps.info(APP)["id"] == APP
    with apps.locked():
        apps.clean()
    assert not (apps.apps / library.INCOMING).exists() and mine.exists()


def kept(tmp_path, apps, menu, version=2) -> Path:
    _, data = filled(tmp_path, apps)
    info = apps.info(APP)
    assert info["version_code"] == 1
    manage.uninstall(apps, menu, tmp_path / "logs", APP, keep_data=True, at_login=tmp_path / "autostart")
    assert apps.installed() == [] and (data / "user/files/kept").exists()
    assert not (apps.folder(APP) / "versions").exists()
    assert not (apps.folder(APP) / "settings.json").exists()
    assert not (apps.folder(APP) / scheduler.FILE).exists()
    assert not Store(apps.folder(APP) / "kept.json").kept
    return data


@pytest.mark.parametrize("past", [(), (ONE,)], ids=["same signer", "handed on"])
def test_kept_data_goes_back_to_its_signer(tmp_path, apps, menu, past):
    data = kept(tmp_path, apps, menu)
    signers = (TWO,) if past else (ONE,)
    again = Box(part(version=2, signers=signers, past=past), app_said=app())
    assert put(tmp_path, apps, again) == APP
    assert (data / "user/files/kept").exists() and not (apps.folder(APP) / library.KEPT).exists()


@pytest.mark.parametrize("record", ["as it was", "lost", "spoilt"])
def test_somebody_else_does_not_get_kept_data(tmp_path, apps, menu, record):
    data = kept(tmp_path, apps, menu)
    if record == "lost":
        (apps.folder(APP) / library.KEPT).unlink()
    if record == "spoilt":
        (apps.folder(APP) / library.KEPT).write_text("[")
    signers = (ONE,) if record != "as it was" else (TWO,)
    with pytest.raises(paths.Problem, match="data was kept"):
        put(tmp_path, apps, Box(part(version=2, signers=signers), app_said=app()))
    assert apps.installed() == [] and (data / "user/files/kept").exists()
    if record != "lost":
        # `remove` is what the message says, and then it installs, with no data.
        apps.remove(APP)
        assert put(tmp_path, apps, Box(part(signers=(TWO,)), app_said=app())) == APP
        assert not data.exists()


def test_sizes_count_no_link_and_part_the_cache_from_the_data(tmp_path, apps):
    filled(tmp_path, apps)
    sizes = manage.sizes(apps, APP)
    assert 8192 <= sizes.data < 50_000 and 8192 <= sizes.cache < 50_000 and sizes.app > 0 and sizes.whole


def test_the_kept_record_holds_the_signers(tmp_path, apps, menu):
    kept(tmp_path, apps, menu)
    assert json.loads((apps.folder(APP) / library.KEPT).read_text())["signers"] == [ONE]


def test_without_the_check_of_the_signer_somebody_else_would_get_the_data(tmp_path, apps, menu, monkeypatch):
    data = kept(tmp_path, apps, menu)
    monkeypatch.setattr(install, "_check_kept", lambda *_: None)
    assert put(tmp_path, apps, Box(part(signers=(TWO,)), app_said=app())) == APP
    assert apps.installed() == [APP] and (data / "user/files/kept").exists()


def test_the_planted_links_do_lead_to_the_persons_files(tmp_path, apps):
    """What a deletion that followed them would reach."""
    _, data = filled(tmp_path, apps)
    assert (data / "user/files/away/inner/mine.jpg").is_file()
    assert (data / "user_de/cache/inner/mine.jpg").is_file()
