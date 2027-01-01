"""Decoders through Android's MediaCodec, as an app calls them: the list of codecs, a film decoded to memory
with the right picture numbers, a sound film decoded to its tone, flush (M5.3, docs/media.md)."""

import os
import re
import shutil
import time
from pathlib import Path

import pytest

pytest.importorskip("gi", reason="the desktop is in its own container: tools/kd test")

from desk import RENDER_NODE, Desk, in_container

pytestmark = pytest.mark.skipif(
    not (
        in_container()
        and shutil.which("sway")
        and Path("/system/bin/app_process64").exists()
        and (Path(__file__).resolve().parents[2] / "build/tests/codec.apk").exists()
    ),
    reason="needs the desktop's container with Android in it, and tools/kd build: tools/kd test",
)

ROOT = Path(__file__).resolve().parents[2]
CODEC_APP = "org.kitedroid.codec"
APP_APK = ROOT / "build/tests/codec.apk"
FILMS = ROOT / "build/films"


def test_codecs_in_an_app(tmp_path: Path) -> None:
    from test_launch import Home

    if not FILMS.is_dir():
        pytest.skip("needs tools/kd build: the made-up films")
    with Desk(gpu=RENDER_NODE.exists()) as desk:
        home = Home(tmp_path, desk)
        assert home.install(APP_APK) == CODEC_APP
        own = home.library.folder(CODEC_APP) / "data/user"
        films = own / "films"
        films.mkdir(parents=True, exist_ok=True)
        for name in ("h264.h264", "aac.aac"):
            shutil.copy2(FILMS / name, films / name)
        home.start_helper()
        log = home.data.parent / "state/kite-droid/logs" / f"{CODEC_APP}.log"
        os.environ["XDG_RUNTIME_DIR"] = str(desk.folder / "run")
        try:
            home.open_entry(CODEC_APP)
        except AssertionError:
            said = log.read_text(errors="replace") if log.exists() else "no log"
            raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}") from None
        deadline = time.monotonic() + 45
        while not (log.exists() and "done" in log.read_text(errors="replace")):
            if time.monotonic() > deadline:
                said = log.read_text(errors="replace") if log.exists() else "no log"
                raise AssertionError(f"app log:\n{said}\nhelper log:\n{desk.log('helper')}")
            time.sleep(0.05)
        said = log.read_text(errors="replace")
        assert "failed:" not in said, said
        assert re.search(r"list \d+ codecs", said), said
        assert re.search(r"avc \S+ chip (true|false)", said), said
        assert "pictures 12" in said, said
        for n in range(12):
            assert f"picture {n} code {n} " in said, said
        assert "before flush [0, 1, 2, 3, 4, 5]" in said, said
        assert "after flush [4, 5, 6, 7]" in said, said
        sound = re.search(r"sound rate (\d+) frames (\d+) hz (\d+)", said)
        assert sound, said
        rate, frames, hz = (int(one) for one in sound.groups())
        assert rate in (44100, 48000), said
        assert abs(frames - rate) < rate / 10, said
        assert abs(hz - 440) < 20, said
