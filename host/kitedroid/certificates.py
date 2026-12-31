"""Android's certificate authorities with those that the computer's owner added, for an app whose person has
switched that on."""

import hashlib
import shutil
import ssl
from pathlib import Path

# Where Debian, Arch and Fedora keep what was added on this computer; all of it written by root.
ADDED = (
    Path("/usr/local/share/ca-certificates"),
    Path("/etc/ca-certificates/trust-source/anchors"),
    Path("/etc/pki/ca-trust/source/anchors"),
)
# Where Android looks, below the two folders that a box shows.
PLACES = {"apex": "com.android.conscrypt/cacerts", "system": "etc/security/cacerts"}
_BEGIN, _END = "-----BEGIN CERTIFICATE-----", "-----END CERTIFICATE-----"
LARGEST = 1024 * 1024


def added(folders: tuple[Path, ...] = ADDED) -> list[str]:
    """Each added certificate, in PEM."""
    found = []
    for folder in folders:
        for file in sorted(folder.rglob("*")):
            try:
                if not file.is_file() or file.stat().st_size > LARGEST:
                    continue
                text = file.read_text(encoding="ascii", errors="replace")
            except OSError:
                continue
            for block in text.split(_BEGIN)[1:]:
                if _END in block:
                    found.append(f"{_BEGIN}{block.split(_END)[0]}{_END}\n")
    return found


def _element(data: bytes, at: int) -> tuple[int, int]:
    """Of the DER element at `at`: where its content begins, and where it ends."""
    length, start = data[at + 1], at + 2
    if length & 0x80:
        count = length & 0x7F
        length = int.from_bytes(data[start : start + count], "big")
        start += count
    return start, start + length


def name(pem: str) -> str:
    """The name Android gives the file: OpenSSL's older hash of the subject."""
    der = ssl.PEM_cert_to_DER_cert(pem)
    certificate, _ = _element(der, 0)
    at, _ = _element(der, certificate)
    if der[at] == 0xA0:  # the version, where it is said
        at = _element(der, at)[1]
    for _ in range(4):  # serial number, algorithm, issuer, validity
        at = _element(der, at)[1]
    digest = hashlib.md5(der[at : _element(der, at)[1]], usedforsecurity=False).digest()
    return f"{int.from_bytes(digest[:4], 'little'):08x}"


def merged(apex: Path, into: Path, folders: tuple[Path, ...] = ADDED) -> Path | None:
    """Makes `into` with Android's authorities and the added ones. None where there are none to add."""
    extra = added(folders)
    if not extra:
        return None
    shutil.copytree(apex / PLACES["apex"], into)
    into.chmod(0o755)
    for pem in extra:
        try:
            stem = name(pem)
        except (ValueError, IndexError):
            continue
        number = 0
        while (into / f"{stem}.{number}").exists():
            number += 1
        (into / f"{stem}.{number}").write_text(pem, encoding="ascii")
    return into
