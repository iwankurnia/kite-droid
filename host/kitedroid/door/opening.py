"""What leaves an app for the desktop: addresses, and files as copies. Everything here was chosen by the
app, so each part is checked before it reaches the portal, and nothing is handed to a shell.

A copy lies in a folder of its own among kite-droid's state, read-only, and on the disk: the runtime
directory would keep it in memory. It is removed a day after it was made, at the next copy or start of a
helper.
"""

import contextlib
import os
import re
import secrets
import shutil
import stat
import time
from pathlib import Path
from urllib.parse import unquote

# The schemes an app may have opened; `file:`, `javascript:`, `intent:` and all others stay inside.
SCHEMES = ("http", "https", "mailto", "tel", "geo")
URI_AT_MOST = 8192
# What a mailto address may set (RFC 6068). Some mail programs also know `attach`, which would send a file of
# the person's that the app chose.
MAIL_FIELDS = ("to", "cc", "bcc", "subject", "body", "in-reply-to")
# Only these ends of a name leave an app: what a desktop shows, and none that it runs. No HTML or SVG, whose
# scripts a browser would run as a file of this computer; no .apk, no .desktop, no script, no macro file.
SUFFIXES = frozenset(
    re.findall(
        r"\.\w+",
        ".jpg .jpeg .png .gif .webp .bmp .tif .tiff .heic .avif "
        ".mp3 .m4a .aac .ogg .opus .flac .wav .mp4 .m4v .mkv .webm .mov .3gp .avi "
        ".txt .md .csv .log .json .ics .vcf .gpx .kml .pdf .epub "
        ".odt .ods .odp .docx .xlsx .pptx .zip",
    )
)
BY_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/csv": ".csv",
    "text/calendar": ".ics",
    "text/vcard": ".vcf",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "application/epub+zip": ".epub",
}
# How the contents of a program begin: such a file leaves under no name.
PROGRAMS = (b"#!", b"\x7fELF", b"MZ", b"[Desktop Entry]")
KIND_STAYS = "this kind of file does not leave an app"
NAME_AT_MOST = 100
FILE_AT_MOST = 256 * 1024 * 1024
# All copies that lie there at once.
ALL_AT_MOST = 512 * 1024 * 1024
KEEP_SECONDS = 24 * 60 * 60


def address(uri: object) -> str | None:
    """The address as it may be opened, or None."""
    if not isinstance(uri, str) or not 0 < len(uri) <= URI_AT_MOST:
        return None
    if not uri.isprintable() or any(one.isspace() for one in uri):
        return None
    scheme, colon, rest = uri.partition(":")
    if not colon or scheme.lower() not in SCHEMES or not rest:
        return None
    if scheme.lower() in ("http", "https") and not re.match(r"//[^/?#]", rest):
        return None
    if scheme.lower() == "mailto":
        rest = _plain_mail(rest)
    return f"{scheme.lower()}:{rest}"


def _plain_mail(rest: str) -> str:
    who, _, fields = rest.partition("?")
    # A second "?" or a ";" separates nothing by the rules, but some programs take it to.
    kept = [
        one
        for one in re.split(r"[&?;]", fields)
        if unquote(one.partition("=")[0]).strip().lower() in MAIL_FIELDS
    ]
    return f"{who}?{'&'.join(kept)}" if kept else who


def clean_name(name: str, mime: str) -> str | None:
    """A file name fit to be seen outside, or None where no such file may go out."""
    name = name.replace("\\", "/").rpartition("/")[2]
    name = "".join(one for one in name if one.isprintable()).strip().lstrip(".").strip()
    stem, suffix = os.path.splitext(name)
    suffix = suffix.lower()
    if not suffix:
        stem, suffix = name, BY_TYPE.get(mime.lower(), "")
    if suffix not in SUFFIXES:
        return None
    # By bytes: a name has 255 of them at most.
    stem = stem.encode(errors="replace")[:NAME_AT_MOST].decode(errors="ignore").strip()
    return (stem or "file") + suffix


class Refused(Exception):
    """The text is for the person and names no path."""


class Copies:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def sweep(self, now: float | None = None) -> None:
        old = (time.time() if now is None else now) - KEEP_SECONDS
        with contextlib.suppress(FileNotFoundError):
            for one in os.scandir(self.folder):
                if one.is_dir(follow_symlinks=False) and one.stat(follow_symlinks=False).st_mtime < old:
                    shutil.rmtree(one.path, ignore_errors=True)

    def _held(self) -> int:
        with contextlib.suppress(FileNotFoundError):
            return sum(one.stat().st_size for one in self.folder.glob("*/*"))
        return 0

    def take(self, handle: int, name: str, mime: str) -> Path:
        """A read-only copy of the open file that the app sent."""
        status = os.fstat(handle)
        # A pipe or a socket could keep the copying thread for ever.
        if not stat.S_ISREG(status.st_mode):
            raise Refused("that is not a file")
        if status.st_size > FILE_AT_MOST:
            raise Refused("the file is too large")
        clean = clean_name(name, mime)
        if clean is None:
            raise Refused(KIND_STAYS)
        self.sweep()
        if status.st_size + self._held() > ALL_AT_MOST:
            raise Refused("too much has left apps today")
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        own = self.folder / secrets.token_hex(8)
        own.mkdir(mode=0o700)
        target = own / clean
        try:
            with open(target, "xb") as out:
                at = 0
                # Read by place: the app shares the file's own position.
                while piece := os.pread(handle, 1 << 20, at):
                    # Seen in what is copied, not before: the app can still change the file.
                    if not at and piece.startswith(PROGRAMS):
                        raise Refused(KIND_STAYS)
                    at += len(piece)
                    if at > FILE_AT_MOST:
                        raise Refused("the file is too large")
                    out.write(piece)
                os.fchmod(out.fileno(), 0o400)
        except BaseException:
            shutil.rmtree(own, ignore_errors=True)
            raise
        return target


def copy_into(folder: str, files: list[Path]) -> None:
    """Copies under the names they have, or a free one; nothing that is there is written over."""
    for path in files:
        stem, suffix = os.path.splitext(path.name)
        for number in range(1, 1000):
            name = path.name if number == 1 else f"{stem} ({number}){suffix}"
            try:
                with open(os.path.join(folder, name), "xb") as out, open(path, "rb") as source:
                    shutil.copyfileobj(source, out)
            except FileExistsError:
                continue
            break
