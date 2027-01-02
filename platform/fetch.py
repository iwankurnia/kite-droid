#!/usr/bin/env python3
"""Downloads every part pinned in `pins.toml` once, and checks it. `tools/kd fetch` runs it."""

import argparse
import hashlib
import http.client
import io
import json
import re
import struct
import sys
import time
import tomllib
import urllib.error
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHUNK = 1 << 20
ATTEMPTS = 5
# The most that is read of a build page, and of an archive's list of contents: a server's word for a size is
# not taken.
PAGE_LIMIT = 4 * CHUNK
LIST_LIMIT = 64 * CHUNK
# A generic name: the servers learn nothing about the person or the computer.
AGENT = "kite-droid-fetch"
# What a failed or broken connection raises.
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError)


class Problem(Exception):
    """Something the person can act on. The message starts with the part's name."""


class Gone(Problem):
    """The server no longer has the file. Not for a file that is there and wrong."""


# What a server answers for a file that it has no more.
GONE = (404, 410)


@dataclass(frozen=True)
class Part:
    name: str
    url: str
    file: str
    sha256: str
    size: int
    licence: str
    use: str
    # A file inside a zip archive at `url`; `sha256` and `size` are then the unpacked file's.
    member: str = ""
    # "build-page": `url` is a page of Google's build server which names the real, short-lived address.
    via: str = ""
    # Fetched only when named with `--with`: a download under terms that a person has to accept first.
    asked: bool = False
    # For a `member`: how many bytes it takes packed, where that is pinned too.
    packed: int = 0


def read_pins(path: Path) -> list[Part]:
    """Every table with a `url` is a part, named by the tables it is in: `android-dev.system`."""
    parts: list[Part] = []

    def walk(table: dict, name: str) -> None:
        if "url" not in table:
            for key, inner in table.items():
                if not isinstance(inner, dict):
                    raise Problem(f"{name or path.name}: '{key}' belongs to a part, and a part has a `url`")
                walk(inner, f"{name}.{key}" if name else key)
            return
        try:
            part = Part(name, **table)
        except TypeError as error:
            raise Problem(f"{name}: a key is missing or unknown in {path.name} ({error})") from None
        if not re.fullmatch(r"[0-9a-f]{64}", part.sha256):
            raise Problem(f"{name}: sha256 is not 64 hexadecimal digits")
        if part.use not in ("dev", "release"):
            raise Problem(f"{name}: use is '{part.use}', it must be 'dev' or 'release'")
        if part.via not in ("", "build-page"):
            raise Problem(f"{name}: via is '{part.via}', it can only be 'build-page'")
        if Path(part.file).name != part.file or part.file in ("", ".", ".."):
            raise Problem(f"{name}: file must be a plain name, not '{part.file}'")
        parts.append(part)

    walk(tomllib.loads(path.read_text(encoding="utf-8")), "")
    if len({part.file for part in parts}) != len(parts):
        raise Problem(f"{path.name}: two parts are kept under the same file name")
    return parts


def open_url(url: str, first: int | None = None, last: int | None = None):
    headers = {"User-Agent": AGENT}
    if first is not None:
        headers["Range"] = f"bytes={first}-{last}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)


def address(part: Part) -> str:
    """Where the bytes are now. A build page's address runs out, so it is asked for each time."""
    if part.via != "build-page":
        return part.url
    with open_url(part.url) as answer:
        page = answer.read(PAGE_LIMIT).decode("utf-8", errors="replace")
    found = re.search(r'"artifactUrl":("(?:[^"\\]|\\.)*")', page)
    if not found:
        raise Problem(f"{part.name}: the build page is not as it used to be: {part.url}")
    if not (url := json.loads(found[1])):
        # Google's page for a build that it has deleted: there, and naming no file.
        raise Gone(
            f"{part.name}: the build page names no file. Google deletes old builds: take the files from your"
            f" own backup into cache/downloads, or pin a newer build. Page: {part.url}"
        )
    return url


class Remote(io.RawIOBase):
    """A file on a server as `zipfile` wants to see it: each read asks for just those bytes."""

    def __init__(self, url: str):
        self.url = url
        self.position = 0
        self.given = 0
        with open_url(url, 0, 0) as answer:
            total = answer.headers.get("Content-Range", "").rpartition("/")[2]
        if not total.isdigit():
            raise Problem(f"the server does not give out parts of files: {url.partition('?')[0]}")
        self.length = int(total)

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.position

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        start = {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.length}[whence]
        self.position = start + offset
        return self.position

    def read(self, count: int = -1) -> bytes:
        end = self.length if count < 0 else min(self.position + count, self.length)
        if end <= self.position:
            return b""
        self.given += end - self.position
        if self.given > LIST_LIMIT:
            raise Problem("the server's archive has a list of contents far larger than any build's")
        with open_url(self.url, self.position, end - 1) as answer:
            data = answer.read(end - self.position)
        self.position += len(data)
        return data


@dataclass
class Member:
    """Where the packed bytes of one file lie inside an archive on a server."""

    offset: int
    length: int
    method: int
    crc: int


def find_member(part: Part, url: str) -> Member:
    remote = Remote(url)
    with zipfile.ZipFile(remote) as archive:
        try:
            info = archive.getinfo(part.member)
        except KeyError:
            raise Problem(f"{part.name}: the archive has no {part.member}") from None
    if info.file_size != part.size:
        raise Problem(f"{part.name}: {part.member} has {info.file_size} bytes, pinned are {part.size}")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise Problem(f"{part.name}: {part.member} is packed in a way kite-droid does not read")
    # The archive's local header says how long the name and the extra field before the data are.
    remote.seek(info.header_offset)
    header = remote.read(30)
    name_length, extra_length = struct.unpack("<26xHH", header)
    offset = info.header_offset + 30 + name_length + extra_length
    return Member(offset, info.compress_size, info.compress_type, info.CRC)


def progress(name: str, have: int, total: int, before: int) -> int:
    """A line at every tenth of a large file; `before` is the tenth last shown."""
    tenth = have * 10 // max(total, 1)
    if tenth > before and total > 10 * CHUNK:
        print(f"{name}: {have / 1e6:.0f} of {total / 1e6:.0f} MB", flush=True)
    return tenth


def download(part: Part, partial: Path, pause: float) -> Member | None:
    """Fills `partial`, going on from what it already holds. For a member it holds the packed bytes."""
    failure = "the connection ended early"
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(pause * 2 ** (attempt - 1))
        try:
            url = address(part)
            member = find_member(part, url) if part.member else None
            offset, total = (member.offset, member.length) if member else (0, part.size)
            if member and part.packed and total != part.packed:
                raise Problem(f"{part.name}: the server's file is not the size that is pinned")
            have = partial.stat().st_size if partial.exists() else 0
            if have > total:
                partial.unlink()
                have = 0
            if have == total:
                return member
            shown = have * 10 // max(total, 1)
            with open_url(url, offset + have, offset + total - 1) as answer:
                if answer.status != 206:
                    # The server sends the whole file: of use only when that is what is wanted.
                    if offset or total != part.size:
                        raise Problem(f"{part.name}: the server does not give out parts of files")
                    have = 0
                with partial.open("ab" if have else "wb") as out:
                    while have < total and (data := answer.read(min(CHUNK, total - have))):
                        out.write(data)
                        have += len(data)
                        shown = progress(part.name, have, total, shown)
            if have == total:
                return member
        except NETWORK_ERRORS as error:
            if isinstance(error, urllib.error.HTTPError) and error.code in GONE:
                raise Gone(f"{part.name}: the server no longer has it ({error.code}): {part.url}") from None
            failure = str(error)
            print(f"{part.name}: {failure}; trying again", flush=True)
    raise Problem(f"{part.name}: not fetched after {ATTEMPTS} attempts ({failure}). Run it again to go on.")


def unpack_member(part: Part, packed: Path, member: Member, into: Path) -> None:
    inflate = zlib.decompressobj(-zlib.MAX_WBITS) if member.method == zipfile.ZIP_DEFLATED else None
    crc = 0
    with packed.open("rb") as source, into.open("wb") as out:
        while data := source.read(CHUNK):
            # Never more than a chunk at a time, whatever the packed bytes would grow into.
            while data:
                plain = inflate.decompress(data, CHUNK) if inflate else data
                data = inflate.unconsumed_tail if inflate else b""
                crc = zlib.crc32(plain, crc)
                out.write(plain)
                if out.tell() > part.size:
                    raise Problem(f"{part.name}: {part.member} is larger than pinned")
    if crc != member.crc:
        raise Problem(f"{part.name}: {part.member} arrived damaged; run it again")


def checksum(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def fetch(part: Part, folder: Path, pause: float = 1.0) -> None:
    """Makes `folder/part.file` exist and be the pinned file. Does nothing when it already is."""
    target = folder / part.file
    if target.exists():
        if target.stat().st_size == part.size and checksum(target) == part.sha256:
            return
        # Never replaced by itself: it may be the only copy left of a build that Google has deleted.
        raise Problem(
            f"{part.name}: {target} is not the pinned file. If the pin is new, or the file damaged, remove it"
            " and fetch again."
        )
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / (part.file + ".part")
    unpacked = folder / (part.file + ".unpacked")
    try:
        member = download(part, partial, pause)
        arrived = partial
        if member:
            unpack_member(part, partial, member, unpacked)
            arrived = unpacked
        size, found = arrived.stat().st_size, checksum(arrived)
        if (size, found) != (part.size, part.sha256):
            # It would fail the same way for ever if the next run went on from it.
            partial.unlink()
            raise Problem(
                f"{part.name}: what arrived is not what is pinned.\n  arrived {size} bytes, sha256 {found}\n"
                f"  pinned  {part.size} bytes, sha256 {part.sha256}\nDo not change the pin to get past this."
            )
        arrived.replace(target)
        partial.unlink(missing_ok=True)
    finally:
        unpacked.unlink(missing_ok=True)


def main(words: list[str], say: Callable[[str], None] = print) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pins", type=Path, default=ROOT / "platform/pins.toml")
    parser.add_argument("--into", type=Path, default=ROOT / "cache/downloads")
    parser.add_argument("--with", dest="named", action="append", default=[], help="a part that is `asked`")
    arguments = parser.parse_args(words)
    try:
        parts = read_pins(arguments.pins)
        if unknown := set(arguments.named) - {part.name for part in parts if part.asked}:
            raise Problem(f"{min(unknown)}: no part that `--with` can name")
        for part in parts:
            if part.asked and part.name not in arguments.named:
                continue
            fetch(part, arguments.into)
            say(f"{part.name}: {part.file} is the pinned file")
    except (Problem, OSError) as problem:
        print(f"fetch: {problem}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
