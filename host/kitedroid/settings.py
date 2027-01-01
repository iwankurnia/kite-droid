"""The person's settings: a small JSON file. Only what differs from the default is written."""

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .paths import Problem


@dataclass(frozen=True)
class Setting:
    default: bool
    means: str


# An app that asks for all files is given the folder for writing (door/media.py).
CHANGES = "; one that manages all files may also change and delete in it"

KNOWN = {
    "chip": Setting(True, "draw with the graphics chip"),
    "network": Setting(True, "give apps that ask for it a connection to the network"),
    "certificates": Setting(False, "apps also trust the certificate authorities added on this computer"),
    # The person's folders, each for one app only; until the person has said yes, the answer is no.
    "pictures": Setting(False, "the app gets your Pictures folder" + CHANGES),
    "videos": Setting(False, "the app gets your Videos folder" + CHANGES),
    "music": Setting(False, "the app gets your Music folder" + CHANGES),
    "documents": Setting(False, "the app gets your Documents folder" + CHANGES),
    "downloads": Setting(False, "the app gets your Downloads folder" + CHANGES),
    "camera": Setting(False, "the app may use the camera"),
    "microphone": Setting(False, "the app may use the microphone"),
    "notifications": Setting(False, "the app may show notifications"),
    "links": Setting(False, "the desktop offers the app for the links it claims, such as mailto:"),
    "background": Setting(False, "the app may go on in the background, and starts when you log in"),
    # As Android 14, which asks the person for apps that are neither clocks nor calendars.
    "exact_alarms": Setting(False, "the app may wake at an exact time, not only roughly"),
}
# What can be set for one app only: saying yes for every app at once is not offered.
FOLDERS = ("pictures", "videos", "music", "documents", "downloads")
# What the person is asked about that is no folder.
DEVICES = ("camera", "microphone", "notifications")
ONLY_FOR_AN_APP = (*FOLDERS, *DEVICES, "links", "background", "exact_alarms")
# What can be set for one app, in the app's own folder.
FOR_AN_APP = ("network", *ONLY_FOR_AN_APP)
WORDS = {"on": True, "yes": True, "true": True, "off": False, "no": False, "false": False}


CHANNELS_AT_MOST = 32


def _changed(file: Path) -> dict[str, object]:
    try:
        found = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as error:
        raise Problem(
            f"Reading the settings in {file} failed: {error}. Correct or remove the file."
        ) from error
    if not isinstance(found, dict):
        raise Problem(f"{file} does not hold settings. Correct or remove the file.")
    return found


def load(file: Path) -> dict[str, bool]:
    """Every known setting. Names of a newer version are passed over, and so is a value of the wrong kind."""
    changed = _changed(file)
    return {
        name: changed[name] if isinstance(changed.get(name), bool) else setting.default
        for name, setting in KNOWN.items()
    }


def change(file: Path, name: str, word: str) -> bool:
    """Writes one setting and gives its new value."""
    if name not in KNOWN:
        raise Problem(f"There is no setting {name!r}. The settings are: {', '.join(KNOWN)}.")
    if word.lower() not in WORDS:
        raise Problem(f"{name} is on or off, not {word!r}.")
    value = WORDS[word.lower()]
    found = _changed(file)
    found[name] = value
    # Switched here, it is the usual folder again, not one that was chosen when the app asked.
    found.pop(f"{name}_folder", None)
    found.pop(f"{name}_refused", None)
    _write(file, found)
    return value


def decided(file: Path, name: str) -> bool | None:
    """The person's yes or no, or None where neither was ever said."""
    value = _changed(file).get(name)
    return value if isinstance(value, bool) else None


def decide(file: Path, name: str, value: bool, folder: str = "") -> None:
    """Keeps the answer to a question, with the folder chosen instead of the usual one."""
    found = _changed(file)
    found[name] = value
    found.pop(f"{name}_folder", None)
    found.pop(f"{name}_refused", None)
    if folder:
        found[f"{name}_folder"] = folder
    _write(file, found)


def refuse(file: Path, name: str) -> None:
    """The person said no to a question. The first time the app may ask once more, as on Android; the second
    time is the last."""
    if refused_once(file, name):
        decide(file, name, False)
        return
    found = _changed(file)
    found[f"{name}_refused"] = True
    _write(file, found)


def refused_once(file: Path, name: str) -> bool:
    """One no, and the app may still ask."""
    return decided(file, name) is None and _changed(file).get(f"{name}_refused") is True


def note_asked(file: Path, name: str) -> None:
    """For a question that is put once: it was shown, and closed without an answer."""
    found = _changed(file)
    found[f"{name}_asked"] = True
    _write(file, found)


def was_asked(file: Path, name: str) -> bool:
    """Is there an answer, or was the one question put already?"""
    return decided(file, name) is not None or _changed(file).get(f"{name}_asked") is True


def channels(file: Path) -> dict[str, dict]:
    """The notification channels that an app has used: id to its name and whether the person switched it
    off."""
    found = _changed(file).get("channels")
    return {
        key: {"name": str(one.get("name", "")), "off": one.get("off") is True}
        for key, one in (found if isinstance(found, dict) else {}).items()
        if isinstance(one, dict)
    }


def note_channels(file: Path, named: dict[str, str]) -> None:
    """Keeps channels for the settings window, by id. An app gets no more of them than CHANNELS_AT_MOST."""
    found = channels(file)
    before = {key: one["name"] for key, one in found.items()}
    for key, name in named.items():
        if key in found or len(found) < CHANNELS_AT_MOST:
            found[key] = {"name": name, "off": found.get(key, {}).get("off", False)}
    if {key: one["name"] for key, one in found.items()} != before:
        _write(file, _changed(file) | {"channels": found})


def switch_channel(file: Path, key: str, on: bool) -> None:
    found = channels(file)
    if key in found:
        found[key]["off"] = not on
        _write(file, _changed(file) | {"channels": found})


def chosen_folder(file: Path, name: str) -> str:
    value = _changed(file).get(f"{name}_folder")
    return value if isinstance(value, str) and value.startswith("/") else ""


def _write(file: Path, found: dict[str, object]) -> None:
    new = file.with_name(f"{file.name}.new")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
        os.replace(new, file)
    except OSError as error:
        raise Problem(f"Writing the settings to {file} failed: {error}.") from error
