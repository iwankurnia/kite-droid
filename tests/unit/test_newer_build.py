"""tools/newer_build.py: the pins it writes into its copy, and what it says of builds that are gone."""

import importlib.util
import shutil
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("newer_build", ROOT / "tools/newer_build.py")
newer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(newer)


def test_the_new_build_is_named_first_and_the_tests_take_it(tmp_path):
    for name in (newer.ANDROID_TOML, newer.PINS):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    before = tomllib.loads((tmp_path / newer.PINS).read_text())
    names = ("system", "product", "manifest", "sbom")
    made = {
        name: {"sha256": str(number + 1) * 64, "size": 1000 + number, "packed": 10 + number}
        for number, name in enumerate(names)
    }
    newer.pin(tmp_path, "99", made)

    builds = tomllib.loads((tmp_path / newer.ANDROID_TOML).read_text())["build"]
    assert builds[0]["build"] == "99" and builds[0]["system"]["sha256"] == "1" * 64
    assert builds[0]["product"]["packed"] == 11 and "99" in builds[0]["url"]
    assert builds[0]["url"].endswith("/latest/view/aosp_cf_x86_64_only_phone-target_files-99.zip")
    assert max(len(line) for line in (tmp_path / newer.ANDROID_TOML).read_text().splitlines()) <= 110
    assert builds[1:] == tomllib.loads((ROOT / newer.ANDROID_TOML).read_text())["build"]
    after = tomllib.loads((tmp_path / newer.PINS).read_text())
    assert after["android-dev"]["sbom"]["sha256"] == "4" * 64
    assert after["android-dev"]["manifest"]["url"].endswith("manifest_99.xml")
    assert after["android-dev"]["sdk-image"] == before["android-dev"]["sdk-image"]
    assert after["ffmpeg"] == before["ffmpeg"]


def test_a_gone_build_fails_the_weekly_check_loudly(monkeypatch, capsys):
    def gone(url):
        raise newer.downloader.Gone("no such build")

    monkeypatch.setattr(newer, "answers", gone)
    assert newer.still_there() == 1
    assert "::error::" in capsys.readouterr().out
