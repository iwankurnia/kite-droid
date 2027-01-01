"""An installed app in the desktop's menu: its desktop entry and icons. Every name comes from a package, so
each value is escaped by the Desktop Entry Specification; `Exec` holds only our command and the checked id."""

import contextlib
import re
import shutil
import subprocess
from pathlib import Path

from . import icons
from .paths import check_app_id

# Android's ApplicationInfo.category, as the menu's registered categories.
CATEGORIES = {
    0: "Game;",
    1: "AudioVideo;Audio;",
    2: "AudioVideo;Video;",
    3: "Graphics;",
    4: "Network;",
    5: "Network;News;",
    6: "Utility;",
    7: "Office;",
    8: "Utility;Accessibility;",
}
# What a desktop entry can name of the types that an app's manifest offers to open.
MIME = re.compile(r"[a-z0-9][a-z0-9.+_-]{0,63}/[a-z0-9][a-z0-9.+_-]{0,63}")
WILDCARDS = {
    "image": ("jpeg", "png", "gif", "webp", "bmp"),
    "audio": ("mpeg", "mp4", "ogg", "flac", "x-wav"),
    "video": ("mp4", "webm", "x-matroska", "quicktime"),
    "text": ("plain", "markdown", "csv"),
}
# Not kinds of files: addresses and folders, which an entry offers only as `links` says.
NOT_FILES = ("x-scheme-handler/", "inode/", "x-content/")
# The links an app may be offered for, when the person switches that on.
LINK_SCHEMES = ("mailto", "tel", "geo", "http", "https")
# Language tags with a script, as the locales of the specification write it.
SCRIPTS = {"Latn": "latin", "Cyrl": "cyrillic"}


def escape(value: str) -> str:
    """A value of type string or localestring. A leading space would be dropped by readers, and a line break
    would begin a new key."""
    value = value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return "\\s" + value[1:] if value.startswith(" ") else value


def locale_key(tag: str) -> str:
    """`de-AT` as `de_AT`, `sr-Latn-RS` as `sr_RS@latin`."""
    language, *rest = tag.split("-")
    region = next((part for part in rest if len(part) == 2 or (len(part) == 3 and part.isdigit())), "")
    script = next((SCRIPTS[part] for part in rest if part in SCRIPTS), "")
    return language + (f"_{region.upper()}" if region else "") + (f"@{script}" if script else "")


def mime_types(patterns: list[str]) -> list[str]:
    """The manifest's types as a desktop entry writes them; one of `*/*` names nothing."""
    found = {}
    for pattern in patterns:
        kind, _, sub = pattern.partition("/")
        for one in [f"{kind}/{each}" for each in WILDCARDS.get(kind, ())] if sub == "*" else [pattern]:
            if MIME.fullmatch(one) and not one.startswith(NOT_FILES):
                found[one] = True
    return list(found)


def render(app: str, info: dict, links: bool = False) -> str:
    check_app_id(app)
    lines = ["[Desktop Entry]", "Type=Application", "Version=1.5"]
    lines.append(f"Name={escape(info['label']) or app}")
    seen = set()
    for tag, name in sorted(info.get("labels", {}).items()):
        key = locale_key(tag)
        if key not in seen and name:
            seen.add(key)
            lines.append(f"Name[{key}]={escape(name)}")
    types = mime_types(info.get("opens", []))
    if links:
        claimed = sorted(set(info.get("links", [])))
        types += [f"x-scheme-handler/{one}" for one in claimed if one in LINK_SCHEMES]
    if types:
        lines.append("MimeType=" + "".join(f"{one};" for one in types))
    lines += [
        f"Icon={icons.name_of(app)}",
        # Nothing of the package's is on this line but the checked id; %U is the desktop's own.
        f"Exec=kite-droid run {app}" + (" %U" if types else ""),
        "Terminal=false",
        "StartupNotify=true",
        f"StartupWMClass={icons.name_of(app)}",
        "Actions=settings;",
    ]
    if categories := CATEGORIES.get(info.get("category", -1)):
        lines.append(f"Categories={categories}")
    lines.append(f"X-KiteDroid-Id={app}")
    lines += ["", "[Desktop Action settings]", "Name=Settings", f"Exec=kite-droid settings {app}"]
    return "\n".join(lines) + "\n"


class Menu:
    """`share` is the person's XDG data folder, such as ~/.local/share."""

    def __init__(self, share: Path) -> None:
        self.applications = share / "applications"
        self.theme = share / "icons/hicolor"

    def entry(self, app: str) -> Path:
        return self.applications / f"{icons.name_of(check_app_id(app))}.desktop"

    def add(self, app: str, info: dict, version: Path, links: bool = False) -> None:
        icons.add(self.theme, app, version)
        entry = self.entry(app)
        entry.parent.mkdir(parents=True, exist_ok=True)
        partial = entry.with_suffix(".partial")
        partial.write_text(render(app, info, links), encoding="utf-8")
        # Some menus start only what may be run.
        partial.chmod(0o755)
        partial.replace(entry)
        self._index()

    def remove(self, app: str) -> None:
        self.entry(app).unlink(missing_ok=True)
        icons.remove(self.theme, app)
        self._index()

    def _index(self) -> None:
        """Desktops find which programs open a type in a list made from the entries."""
        if tool := shutil.which("update-desktop-database"):
            # Without the list the app still starts; an install or a removal must not fail by it.
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run([tool, str(self.applications)], check=False, capture_output=True, timeout=30)
