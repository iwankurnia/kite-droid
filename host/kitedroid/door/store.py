"""What is remembered of one app's files over restarts: the keys it may keep, and the folders made for it.

The file lies beside the app's data, not in it: the box never shows it, as it holds real paths.
"""

import json
import os
import sys
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path

# Android's limit on what an app may keep.
KEPT_AT_MOST = 512


@dataclass(frozen=True)
class Entry:
    path: str
    write: bool
    folder: bool


@dataclass(frozen=True)
class Made:
    """A folder made for the app; by its numbers too, so another of the same name is not taken for it."""

    path: str
    dev: int
    ino: int


def _fits(kind: type, about: object) -> bool:
    if not isinstance(about, dict):
        return False
    return all(type(about.get(field.name)) is field.type for field in fields(kind))


class Store:
    def __init__(self, file: Path) -> None:
        self.file = file
        # The app's file thread and the settings window both change it.
        self.lock = threading.RLock()
        # Oldest first.
        self.kept: dict[str, Entry] = {}
        self.made: dict[str, Made] = {}
        # Where the person last chose something for this app.
        self.last = ""
        try:
            found = json.loads(file.read_text(encoding="utf-8"))
            for key, about in found["kept"].items():
                if _fits(Entry, about):
                    self.kept[key] = Entry(about["path"], about["write"], about["folder"])
            if isinstance(found.get("last"), str):
                self.last = found["last"]
            for kind, about in found["made"].items():
                if _fits(Made, about):
                    self.made[kind] = Made(about["path"], about["dev"], about["ino"])
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
            print(f"kite-droidd: {file} cannot be read, so nothing of it counts: {error}", file=sys.stderr)

    def keep(self, key: str, entry: Entry) -> None:
        with self.lock:
            self.kept.pop(key, None)
            self.kept[key] = entry
            while len(self.kept) > KEPT_AT_MOST:
                del self.kept[next(iter(self.kept))]
            self.save()

    def drop(self, key: str) -> None:
        with self.lock:
            if self.kept.pop(key, None):
                self.save()

    def forget_all(self) -> None:
        """Every file and folder that the person once picked for the app."""
        with self.lock:
            self.kept.clear()
            self.last = ""
            self.save()

    def save(self) -> None:
        with self.lock:
            self._save()

    def _save(self) -> None:
        found = {
            "last": self.last,
            "kept": {key: asdict(entry) for key, entry in self.kept.items()},
            "made": {kind: asdict(made) for kind, made in self.made.items()},
        }
        new = self.file.with_name(f"{self.file.name}.new")
        handle = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_CLOEXEC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(found, file)
        os.replace(new, self.file)
