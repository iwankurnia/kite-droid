"""What the person changes of one installed app: what it may use and how much room it takes. The command
line and the settings window both go through here, so that they cannot come to differ. Nothing here needs
a screen. The app's own folder is the app's to fill: sizes and deletions never follow a link in it."""

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from . import autostart, box, logs, scheduler, settings
from .desktop_entry import LINK_SCHEMES, Menu
from .door.store import Store
from .library import DATA, Library
from .paths import Problem

# What "Clear cache" empties, under the app's data: Android's two cache folders for each user store, the one
# on "external storage", and the graphics chip's compiled shaders.
CACHES = (
    *(f"{DATA}/{store}/{name}" for store in ("user", "user_de") for name in ("cache", "code_cache")),
    f"{DATA}/external/cache",
    f"{DATA}/{box.SHADERS}",
)
# Counting stops here: an app can make as many files as its disk holds.
FILES_COUNTED_AT_MOST = 500_000


@dataclass(frozen=True)
class Sizes:
    app: int
    data: int
    cache: int
    # False where not everything could be counted.
    whole: bool


def set_for_app(library: Library, menu: Menu, app: str, name: str, word: str, at_login: Path) -> bool:
    """One of settings.FOR_AN_APP for one app."""
    info = library.info(app)
    if name not in settings.FOR_AN_APP:
        raise Problem(f"Only {', '.join(settings.FOR_AN_APP)} can be set for one app.")
    file = library.folder(app) / "settings.json"
    value = settings.change(file, name, word)
    if name == "links":
        # The desktop reads from the entry what the app is offered for.
        menu.add(app, info, library.current(app), value)
    if name == autostart.NAME:
        autostart.sync(library, at_login)
    return value


def claims_links(info: dict) -> bool:
    return bool(set(info.get("links", [])) & set(LINK_SCHEMES))


def picked(library: Library, app: str) -> Store:
    """What the person once chose for the app in a file window, and it may still open."""
    return Store(library.folder(app) / "kept.json")


def uninstall(
    library: Library, menu: Menu, logs_folder: Path, app: str, keep_data: bool, at_login: Path
) -> None:
    also = lambda: menu.remove(app)
    if keep_data:
        library.keep_data(app, also)
    else:
        library.remove(app, also)
    logs.remove(logs_folder, app)
    # With its data kept, its folder stays, and its alarms must not.
    if keep_data:
        scheduler.forget(library, app)
    autostart.sync(library, at_login)


def clear_cache(library: Library, app: str) -> None:
    library.info(app)
    library.discard(app, CACHES)


def clear_data(library: Library, app: str) -> None:
    library.info(app)
    library.discard(app, (DATA,))
    # What its alarms and jobs mean was kept there.
    scheduler.forget(library, app)
    # The keys to picked files went with the app's data, as on Android.
    if (library.folder(app) / "kept.json").exists():
        picked(library, app).forget_all()


def sizes(library: Library, app: str) -> Sizes:
    folder = library.folder(app)
    left = [FILES_COUNTED_AT_MOST]
    whole = [True]
    program = _size(folder / "versions", (), left, whole)
    caches = tuple(str(folder / name) for name in CACHES)
    data = _size(folder / DATA, caches, left, whole)
    cache = sum(_size(Path(one), (), left, whole) for one in caches)
    return Sizes(program, data, cache, whole[0])


def _size(top: Path, without: tuple[str, ...], left: list[int], whole: list[bool]) -> int:
    """What the files below `top` take on the disk, leaving out the folders `without`."""
    total, folders = 0, [str(top)]
    while folders:
        folder = folders.pop()
        try:
            held = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            continue
        except OSError:
            # A link is counted where it stands, as a file.
            whole[0] = whole[0] and os.path.islink(folder)
            continue
        try:
            with os.scandir(held) as found:
                for entry in found:
                    if left[0] <= 0:
                        whole[0] = False
                        return total
                    left[0] -= 1
                    about = entry.stat(follow_symlinks=False)
                    total += about.st_blocks * 512
                    path = f"{folder}/{entry.name}"
                    if stat.S_ISDIR(about.st_mode) and path not in without:
                        folders.append(path)
        except OSError:
            whole[0] = False
        finally:
            os.close(held)
    return total
