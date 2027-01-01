"""Ten real apps from F-Droid each show their first screen. `tools/kd test apps` has each draw it, in a box of
its own, and this reads the words off the pictures, in the desktop's image, and says in a table how each did.

Look at the pictures too, in build/apps/: words can be found on a screen that is wrong in other ways.
"""

import functools
import importlib.util
import json
import re
import subprocess
from pathlib import Path

import gi
import pytest

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "build/apps"
FETCH = "python3 tests/apps/fetch.py"


def load_fetch():
    spec = importlib.util.spec_from_file_location("fetch_apps", ROOT / "tests/apps/fetch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch = load_fetch()
# An app that says `for` was pinned for another test.
APPS = [app for app in fetch.known() if "for" not in app]


def why_skipped() -> str:
    if not all(fetch.is_pinned_file(fetch.package_file(app), app) for app in APPS):
        return f"the apps are not downloaded: {FETCH}"
    if not (RUNS / "results.json").is_file():
        return "there are no pictures of the apps: tools/kd test apps takes them (needs tools/kd fetch)"
    return ""


pytestmark = pytest.mark.skipif(bool(why_skipped()), reason=why_skipped())


@functools.cache
def runs() -> dict[str, dict]:
    return json.loads((RUNS / "results.json").read_text())


@functools.cache
def read(app: str) -> str:
    """The text on the app's picture, without capitals; nothing where there is no picture. It is read twice,
    one line each: as words scattered anywhere (tesseract's page mode 11), which misses the text on filled
    buttons, and as one block of text (6), which finds it and muddles what is scattered."""
    if not runs()[app]["picture"]:
        return ""
    readings = []
    for mode in ("11", "6"):
        command = ["tesseract", str(RUNS / f"{app}.png"), "stdout", "--psm", mode]
        done = subprocess.run(command, capture_output=True, text=True, check=True, timeout=60)
        readings.append(" ".join(done.stdout.split()).casefold())
    return "\n".join(readings)


def missing(app: dict) -> list[str]:
    return [word for word in app["words"] if word.casefold() not in read(app["id"])]


def outcome(app: dict) -> str:
    run = runs()[app["id"]]
    if not run["picture"]:
        ended = "did not end in time" if run["exit"] is None else f"ended with {run['exit']}"
        return f"no picture: {ended}"
    return f"not on the screen: {', '.join(missing(app))}" if missing(app) else "ok"


def figure(app: str, pattern: str) -> str:
    found = re.search(pattern, (RUNS / f"{app}.out").read_text(errors="replace"))
    return found[1] if found else "-"


def unanswered(app: str) -> list[str]:
    """The lines of `kd run --calls`: how often, and the call."""
    return re.findall(r"^ *\d+  \S+$", (RUNS / f"{app}.out").read_text(errors="replace"), re.MULTILINE)


@pytest.mark.parametrize("app", APPS, ids=lambda app: app["id"])
def test_the_first_screen_shows_its_words(app):
    assert app["words"], "known.toml says no words for this app"
    result = outcome(app)
    if "fails" in app:
        assert result != "ok", f"{app['name']} shows its words now: take `fails` out of known.toml"
    else:
        assert result == "ok", f"{app['name']}: {result}. See build/apps/{app['id']}.png and .log"


def alike(one: Path, other: Path) -> float:
    """How much of two pictures is the same but for the rounding of colours: within 8 of 255."""
    pictures = []
    for path in (one, other):
        picture = GdkPixbuf.Pixbuf.new_from_file(str(path))
        lines, wide = picture.get_pixels(), picture.get_width() * picture.get_n_channels()
        rows = [lines[y * picture.get_rowstride() :][:wide] for y in range(picture.get_height())]
        pictures.append((picture.get_width(), picture.get_n_channels(), b"".join(rows)))
    (width, channels, first), (other_width, other_channels, second) = pictures
    assert (width, channels, len(first)) == (other_width, other_channels, len(second))
    far = {place // channels for place, (a, b) in enumerate(zip(first, second)) if abs(a - b) > 8}
    return 1 - len(far) * channels / len(first)


@pytest.mark.parametrize("app", [app for app in APPS if "fails" not in app], ids=lambda app: app["id"])
def test_the_chip_draws_what_the_processor_draws(app):
    without = f"{app['id']}-processor"
    if without not in runs():
        pytest.skip("there is no graphics chip here, or its libraries were not found")
    assert runs()[without]["picture"], f"no picture without the chip. See build/apps/{without}.log"
    same = alike(RUNS / f"{app['id']}.png", RUNS / f"{without}.png")
    assert same > 0.99, f"{app['name']}: only {same:.1%} is alike. See build/apps/{app['id']}*.png"


def test_the_table():
    """Printed, for the hand-off."""
    print(f"\n{'app':16} {'first screen':>12} {'own memory':>11} {'unanswered':>10}  result")
    for app in APPS:
        name = app["id"]
        start = figure(name, r"first screen resumed in (\d+) ms")
        memory = figure(name, r"own memory ([\d.]+) MB")
        result = outcome(app)
        if "fails" in app:
            result = f"known to fail ({app['fails']}): {result}"
        calls = len(unanswered(name))
        print(f"{app['name']:16} {start:>9} ms {memory:>8} MB {calls:>10}  {result}")
