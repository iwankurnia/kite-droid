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


KNOWN = {
    "chip": Setting(True, "draw with the graphics chip"),
    "network": Setting(True, "give apps that ask for it a connection to the network"),
    "certificates": Setting(False, "apps also trust the certificate authorities added on this computer"),
}
# What can be set for one app too, in the app's own folder.
FOR_AN_APP = ("network",)
WORDS = {"on": True, "yes": True, "true": True, "off": False, "no": False, "false": False}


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
    new = file.with_name(f"{file.name}.new")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps(found, indent=2) + "\n", encoding="utf-8")
        os.replace(new, file)
    except OSError as error:
        raise Problem(f"Writing the settings to {file} failed: {error}.") from error
    return value
