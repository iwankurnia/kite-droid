"""Starting at login: the apps that the person lets run in the background, and no others.

One file in the desktop's autostart folder, there only while some app has that yes. The desktop reads it
with systemd and without. It holds nothing that any app chose: only our own command."""

import os
from collections.abc import Callable
from pathlib import Path

from . import settings
from .library import Library
from .paths import Paths, Problem

NAME = "background"
FILE = "kite-droid-login.desktop"
# In an installed app's folder while the person has stopped it (daemon.py).
STOPPED = "stopped"
ENTRY = """[Desktop Entry]
Type=Application
Name=kite-droid
Comment=Starts the Android apps that you let run in the background
Exec=kite-droid login
Terminal=false
NoDisplay=true
"""


def folder(config: Path) -> Path:
    """`config` is our own configuration folder, beside which the desktop's autostart folder is."""
    return config.parent / "autostart"


def allowed(library: Library) -> list[str]:
    found = []
    for app in library.installed():
        try:
            if settings.decided(library.folder(app) / "settings.json", NAME) is True:
                found.append(app)
        except (OSError, Problem) as problem:
            # One app's unreadable settings count as no, and must not stop the others.
            print(f"kite-droid: {app}: {problem}")
    return found


def sync(library: Library, into: Path) -> None:
    """Writes or removes the file, as the answers are now. One that is there is left as it is: the person
    may have switched it off in the desktop's own list."""
    file = into / FILE
    try:
        if not allowed(library):
            file.unlink(missing_ok=True)
        elif not file.exists():
            into.mkdir(parents=True, exist_ok=True)
            new = file.with_name(f"{FILE}.new")
            new.write_text(ENTRY, encoding="utf-8")
            os.replace(new, file)
    except OSError as error:
        raise Problem(f"Changing what starts at login ({file}) failed: {error}.") from error


def login(
    where: Paths,
    library: Library,
    prepared: Callable[[str], bool],
    ask: Callable[[dict, bool], dict | None],
) -> None:
    """Starts the allowed apps without a window, one after the other. `ask` is the helper (client.py): its
    second argument says whether one may be started, which only the first request may."""
    sync(library, folder(where.config))
    start = True
    for app in allowed(library):
        if (library.folder(app) / STOPPED).exists():
            continue
        if not prepared(app):
            # Preparing shows a window, which nobody asked for at login.
            print(f"kite-droid: {app} is not prepared yet: it starts when you open it.")
            continue
        try:
            if ask({"do": "run", "app": app, "background": True}, start) is None:
                # The helper has been ended since: that is not undone.
                return
        except Problem as problem:
            print(f"kite-droid: {app}: {problem}")
        start = False
