"""Where kite-droid keeps its files, by the XDG rules, and which names may become part of a path."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

NAME = "kite-droid"
# Android's parts when the system's packages bring them.
SYSTEM_PARTS = Path("/usr/lib") / NAME
APP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]{0,254}")


def _installed() -> Path:
    """The folder our code is installed in, where it is: an archive may be put anywhere. A copy of the
    repository has no jar there, and keeps the packages' place."""
    beside = Path(__file__).resolve().parents[2]
    return beside if (beside / "kite-droid.jar").is_file() else SYSTEM_PARTS


INSTALLED = _installed()


class Problem(Exception):
    """Something the person can act on. The message says what was attempted and what to do."""


def check_app_id(name: str) -> str:
    """An app's id comes from its package, so it is checked before it becomes part of a path."""
    if not APP_ID.fullmatch(name):
        raise Problem(
            f"{name[:80]!r} is not an app id: only letters, digits, '_' and '.', not starting with a dot,"
            " and at most 255 characters. `kite-droid list` shows the installed apps."
        )
    return name


def _base(environment: Mapping[str, str], variable: str, usual: str) -> Path:
    # The XDG rules: a value that is empty or not absolute counts as not set.
    value = environment.get(variable, "")
    if os.path.isabs(value):
        return Path(value)
    home = environment.get("HOME", "")
    if not os.path.isabs(home):
        raise Problem(f"Neither {variable} nor HOME names a folder. Set HOME to your home folder.")
    return Path(home, usual)


@dataclass(frozen=True)
class Paths:
    data: Path
    config: Path
    state: Path
    # None where the session has no runtime folder.
    runtime: Path | None
    system_parts: Path = INSTALLED

    @property
    def apps(self) -> Path:
        return self.data / "apps"

    def app(self, name: str) -> Path:
        """The package and the data of one app."""
        return self.apps / check_app_id(name)

    @property
    def settings(self) -> Path:
        return self.config / "settings.json"

    @property
    def logs(self) -> Path:
        return self.state / "logs"

    @property
    def sockets(self) -> Path:
        if self.runtime is None:
            raise Problem("XDG_RUNTIME_DIR is not set. Start kite-droid from your desktop session.")
        return self.runtime

    @property
    def android(self) -> Path:
        """Android's shared parts: the system's where a package installed them, else the person's own."""
        return self.system_parts if self.system_parts.is_dir() else self.data / "android"

    @property
    def android_files(self) -> Path:
        """Where Android's own folders are: beside ours where something put them there, else what was fetched
        (images.py)."""
        beside = self.android
        return beside if (beside / "system").is_dir() else self.data / "android/current"


def find(environment: Mapping[str, str] = os.environ) -> Paths:
    runtime = environment.get("XDG_RUNTIME_DIR", "")
    return Paths(
        data=_base(environment, "XDG_DATA_HOME", ".local/share") / NAME,
        config=_base(environment, "XDG_CONFIG_HOME", ".config") / NAME,
        state=_base(environment, "XDG_STATE_HOME", ".local/state") / NAME,
        runtime=Path(runtime) / NAME if os.path.isabs(runtime) else None,
    )
