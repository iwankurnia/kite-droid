"""What comes to an app from outside: files and links the desktop opens it with, and what another app
shares. Names, links and types here are all somebody else's words."""

import fnmatch
import mimetypes
import os
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

from .door import opening
from .paths import Problem

# How many one `kite-droid run ID ...` takes.
AT_MOST = 16


@dataclass(frozen=True)
class Item:
    """One thing to hand to an app: a link, or files with or without text."""

    uri: str = ""
    paths: tuple[str, ...] = ()
    # Shared with the app (Android's "send"), not opened with it.
    send: bool = False
    # Copies of ours (door/opening.py), which lie where no file of the person's can be picked.
    ours: bool = False
    text: str = ""
    subject: str = ""


def words(given: tuple[str, ...] | list[str]) -> list[dict]:
    """What follows the app's id on the command line, as requests to the helper. A desktop writes files as
    paths or `file:` addresses, and links as they are."""
    if len(given) > AT_MOST:
        raise Problem(f"Open at most {AT_MOST} at once.")
    found = []
    for word in given:
        scheme = word.partition(":")[0].lower() if ":" in word.partition("/")[0] else ""
        if scheme in opening.SCHEMES:
            if not (uri := opening.address(word)):
                raise Problem(f"{word!r} is not a link that can be opened.")
            found.append({"uri": uri})
            continue
        if scheme == "file":
            parts = urlsplit(word)
            if parts.netloc not in ("", "localhost"):
                raise Problem(f"{word!r} is on another computer.")
            word = unquote(parts.path)
        elif "://" in word:
            raise Problem(f"{word!r} is no file on this computer, and no link that is handed on.")
        path = os.path.abspath(word)
        if not os.path.isfile(path):
            raise Problem(f"There is no file {path}.")
        found.append({"path": path})
    return found


def mime_of(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def takes(patterns: list[str], mimes: list[str]) -> bool:
    """Whether every one of `mimes` is among an app's types, such as "image/*"."""
    return bool(mimes) and all(any(fnmatch.fnmatch(one, pattern) for pattern in patterns) for one in mimes)
