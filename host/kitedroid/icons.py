"""Puts an app's icons into the person's icon theme, and takes them away again. The files were checked when
the app was installed (inspected.check_icon); they are copied, not decoded."""

import shutil
from pathlib import Path

SIZES = (48, 64, 96, 128, 256, 512)
# The name of the one-colour form in an app's version folder, and in the theme.
SYMBOLIC = "symbolic"


def name_of(app: str) -> str:
    """The name of the app's icon, of its desktop entry and of its window."""
    return f"kite-droid-{app}"


def _places(theme: Path, app: str) -> dict[str, Path]:
    """By the file's name in a version's icons folder, where it goes."""
    places = {f"{size}.png": theme / f"{size}x{size}/apps/{name_of(app)}.png" for size in SIZES}
    places[f"{SYMBOLIC}.png"] = theme / f"symbolic/apps/{name_of(app)}-symbolic.png"
    return places


def add(theme: Path, app: str, version: Path) -> None:
    """`theme` is the folder of the `hicolor` theme. A size that the app lacks is removed."""
    for name, place in _places(theme, app).items():
        source = version / "icons" / name
        if not source.is_file():
            place.unlink(missing_ok=True)
            continue
        place.parent.mkdir(parents=True, exist_ok=True)
        partial = place.with_suffix(".partial")
        shutil.copyfile(source, partial)
        partial.replace(place)


def remove(theme: Path, app: str) -> None:
    for place in _places(theme, app).values():
        place.unlink(missing_ok=True)
