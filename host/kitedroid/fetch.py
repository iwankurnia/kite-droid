"""Gets Android's two images, from Google over https or from a copy of the person's, and lets nothing pass
that is not the pinned file, byte for byte. Everything before the checksum matches is taken as hostile.

The resumable download is platform/fetch.py's; here it may only speak https, also after a redirect.
"""

import hashlib
import shutil
import tomllib
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .paths import Problem
from .setup import _platform

PINS = Path(__file__).resolve().parent / "data/android.toml"
IMAGES = ("system", "product")
CHUNK = 1 << 20


@dataclass(frozen=True)
class Android:
    """What android.toml says."""

    name: str
    server: str
    terms: str
    parts: dict

    @property
    def download(self) -> int:
        return sum(part.packed for part in self.parts.values())


def pins(path: Path = PINS) -> Android:
    told = tomllib.loads(path.read_text(encoding="utf-8"))
    fetch = _platform("fetch")
    parts = {}
    for name in IMAGES:
        one = told[name]
        parts[name] = fetch.Part(
            f"{name}.img",
            told["url"],
            f"{name}.img",
            one["sha256"],
            one["size"],
            "",
            "release",
            member=one["member"],
            via=told.get("via", ""),
            packed=one["packed"],
        )
    return Android(told["name"], told["server"], told["terms"], parts)


def _only_https(url: str) -> str:
    if not url.startswith("https://"):
        raise Problem(f"refused: {url.partition('?')[0][:200]} is not an https address")
    return url


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, url):
        _only_https(url)
        return super().redirect_request(request, file, code, message, headers, url)


def _downloader(secure: bool):
    """platform/fetch.py, opening nothing but what we allow. `secure` is off for the tests' own server."""
    fetch = _platform("fetch")
    opener = urllib.request.build_opener(*([_Redirects] if secure else []))

    def open_url(url: str, first: int | None = None, last: int | None = None):
        if secure:
            _only_https(url)
        headers = {"User-Agent": "kite-droid"}
        if first is not None:
            headers["Range"] = f"bytes={first}-{last}"
        return opener.open(urllib.request.Request(url, headers=headers), timeout=60)

    fetch.open_url = open_url
    return fetch


def _matches(file: Path, part) -> bool:
    if not file.is_file() or file.stat().st_size != part.size:
        return False
    with file.open("rb") as opened:
        return hashlib.file_digest(opened, "sha256").hexdigest() == part.sha256


def download(part, folder: Path, secure: bool = True) -> Path:
    """`folder/part.file`, which is the pinned file. A half download goes on; a wrong one is removed."""
    target = folder / part.file
    if not _matches(target, part):
        target.unlink(missing_ok=True)
        fetch = _downloader(secure)
        try:
            fetch.fetch(part, folder)
        except fetch.Problem as problem:
            raise Problem(str(problem)) from None
    return target


def _copy(source, part, folder: Path) -> Path:
    """At most as many bytes as pinned, then the checksum; anything else is removed."""
    target = folder / part.file
    folder.mkdir(parents=True, exist_ok=True)
    digest, left = hashlib.sha256(), part.size
    try:
        with target.open("wb") as out:
            while piece := source.read(min(CHUNK, left + 1)):
                left -= len(piece)
                if left < 0:
                    break
                digest.update(piece)
                out.write(piece)
        if left or digest.hexdigest() != part.sha256:
            raise Problem(f"{part.file} is not the Android that kite-droid knows (wrong size or checksum)")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def from_copy(part, given: Path, folder: Path) -> Path:
    """The image out of what the person already has: a folder with the images, or the build's zip archive.
    Their file is read, never changed."""
    if given.is_dir():
        file = given / part.file
        if not file.is_file():
            raise Problem(f"{given} has no {part.file}")
        with file.open("rb") as source:
            return _copy(source, part, folder)
    try:
        with zipfile.ZipFile(given) as archive, archive.open(part.member) as source:
            return _copy(source, part, folder)
    except (zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError, EOFError):
        raise Problem(f"{given} is not an archive that holds {part.member}") from None


def room(folder: Path, needed: int) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free < needed:
        raise Problem(
            f"there is not enough room on the disk: {needed / 1e9:.1f} GB are needed in {folder}, and"
            f" {free / 1e9:.1f} GB are free"
        )
