"""An installed app in the desktop's menu: its desktop entry and icons. Every name comes from a package, so
each value is escaped by the Desktop Entry Specification; `Exec` holds only our command and the checked id."""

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


def render(app: str, info: dict) -> str:
    check_app_id(app)
    lines = ["[Desktop Entry]", "Type=Application", "Version=1.5"]
    lines.append(f"Name={escape(info['label']) or app}")
    seen = set()
    for tag, name in sorted(info.get("labels", {}).items()):
        key = locale_key(tag)
        if key not in seen and name:
            seen.add(key)
            lines.append(f"Name[{key}]={escape(name)}")
    lines += [
        f"Icon={icons.name_of(app)}",
        f"Exec=kite-droid run {app}",
        "Terminal=false",
        "StartupNotify=true",
        f"StartupWMClass={icons.name_of(app)}",
    ]
    if categories := CATEGORIES.get(info.get("category", -1)):
        lines.append(f"Categories={categories}")
    lines.append(f"X-KiteDroid-Id={app}")
    return "\n".join(lines) + "\n"


class Menu:
    """`share` is the person's XDG data folder, such as ~/.local/share."""

    def __init__(self, share: Path) -> None:
        self.applications = share / "applications"
        self.theme = share / "icons/hicolor"

    def entry(self, app: str) -> Path:
        return self.applications / f"{icons.name_of(check_app_id(app))}.desktop"

    def add(self, app: str, info: dict, version: Path) -> None:
        icons.add(self.theme, app, version)
        entry = self.entry(app)
        entry.parent.mkdir(parents=True, exist_ok=True)
        partial = entry.with_suffix(".partial")
        partial.write_text(render(app, info), encoding="utf-8")
        # Some menus start only what may be run.
        partial.chmod(0o755)
        partial.replace(entry)

    def remove(self, app: str) -> None:
        self.entry(app).unlink(missing_ok=True)
        icons.remove(self.theme, app)
