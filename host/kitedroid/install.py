"""`kite-droid install`: copies the package, has it checked in a box, applies the rules, prepares it beside
the old version and swaps. Whatever goes wrong, the old version stays as it was."""

import contextlib
import errno
import json
import os
import shutil
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from . import bundles, icons, inspected, settings
from .desktop_entry import Menu
from .library import Library, package_files, sync_tree
from .paths import Problem
from .toolbox import Toolbox

# What a package file may be.
LARGEST_FILE = 4 * 1024**3
# What its unpacked libraries and prepared code may be.
LARGEST_MADE = 2 * 1024**3
ABI = "x86_64"
PIECE = 1024 * 1024
# The lists of inspected.py that tell what an app offers to others.
OFFERS = ("opens", "edits", "sends", "sends_many", "links")


class Changed(Problem):
    """The installed app is not the one that was looked at."""


@dataclass(frozen=True)
class Summary:
    """What the person is shown before installing."""

    app: str
    label: str
    version_name: str
    version_code: int
    # "new app", "the same as the installed one" or "a new key, handed on by the installed one".
    signer: str
    fingerprint: str
    debug_key: bool
    permissions: tuple[str, ...]
    old_version_name: str | None
    # The types it says it can edit: a file of one of these that is opened with it may be written.
    changes: tuple[str, ...] = ()


def install(
    file: Path,
    library: Library,
    toolbox: Toolbox,
    confirm: Callable[[Summary], bool],
    menu: Menu | None = None,
) -> str | None:
    """Installs the package in `file`. The app's id, or None where `confirm` said no.

    The lock is not held while the package is checked or the person asked: the installed version is looked at
    again before the new one takes its place."""
    with _telling(library), library.incoming() as work:
        return _install(file, library, toolbox, confirm, menu, work)


@contextlib.contextmanager
def _telling(library: Library) -> Iterator[None]:
    """What can go wrong with the disk, in plain words."""
    try:
        yield
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise Problem("there is not enough room on the disk to install this app") from None
        raise Problem(f"installing failed: {error.strerror or error}") from None
    except Problem:
        if shutil.disk_usage(library.apps).free < PIECE:
            raise Problem("there is not enough room on the disk to install this app") from None
        raise


def _install(file, library, toolbox, confirm, menu, work: Path) -> str | None:
    # What is checked is what is installed: from here on only the copy is read.
    copy = work / "file"
    _copy(file, copy)
    if bundles.is_package(copy):
        apks = [copy]
    else:
        (work / "parts").mkdir()
        apks = bundles.unpack(copy, work / "parts")
    out = work / "said"
    out.mkdir()
    said = toolbox.inspect(apks, out)
    chosen = bundles.choose(list(said.parts), toolbox.language)
    base = next(n for n in chosen if said.parts[n].split is None)
    app = said.parts[base]
    _check_parts(said, chosen)
    if said.app is None:
        raise Problem(inspected.BROKEN)
    if said.app.min_sdk > said.runtime_sdk:
        raise Problem("this app needs a newer Android than kite-droid has")
    with library.locked():
        library.clean()
        judged = library.current(app.package)
        old = library.info(app.package) if judged else None
        signer = _check_kept(library, app) or _check_update(old, app)
    summary = Summary(
        app.package,
        said.app.label or app.package,
        said.app.version_name,
        app.version_code,
        signer,
        app.signers[0],
        app.debug_key,
        said.app.permissions,
        old["version_name"] if old else None,
        said.app.edits,
    )
    if not confirm(summary):
        return None
    made = work / "made"
    made.mkdir()
    files = _place(apks, chosen, base, said, made)
    if ABI in {abi for n in chosen for abi in said.parts[n].abis}:
        _unpack(toolbox, files, work, made)
    _compile(toolbox, app.package, made, work)
    info = _write_info(made, summary, said, base, toolbox)
    _write_icons(out, made)
    _take_over(library, app.package, judged, made, menu, info, app)
    return app.package


def _take_over(
    library, app: str, judged: Path | None, made: Path, menu, info: dict, part: inspected.Part | None = None
) -> None:
    # Before the lock: the disk may take long, and the helper with all its windows may be waiting.
    sync_tree(made)
    with library.locked():
        if library.current(app) != judged:
            raise Changed(f"{app} was changed while this was being installed. Try again.")
        if part:
            # Again: its data may have been kept while the person was being asked.
            _check_kept(library, part)
        library.add(app, made)
        if menu:
            links = settings.load(library.folder(app) / "settings.json")["links"]
            menu.add(app, info, library.current(app), links)


def prepare_again(app: str, library: Library, toolbox: Toolbox) -> None:
    """Makes the app's prepared code anew where Android's parts have changed (info.json's `android`). The
    working version stays until the new one is whole."""
    with library.locked():
        judged = library.current(app)
        info = library.info(app)
    if info.get("android") == toolbox.parts.version:
        return
    with _telling(library), library.incoming() as work:
        made = work / "made"
        made.mkdir()
        for name, file in package_files(judged).items():
            if not name.startswith("oat/"):
                (made / name).parent.mkdir(parents=True, exist_ok=True)
                # The same file: what is read-only stays it, and no room is needed.
                os.link(file, made / name)
        if (judged / "icons").is_dir():
            shutil.copytree(judged / "icons", made / "icons")
        _compile(toolbox, app, made, work)
        info["android"] = toolbox.parts.version
        (made / "info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
        with contextlib.suppress(Changed):
            # Somebody else has been quicker: what is there now is what to start.
            _take_over(library, app, judged, made, None, info)


def _copy(file: Path, into: Path) -> None:
    try:
        fd = os.open(file, os.O_RDONLY | os.O_NONBLOCK)
    except OSError as error:
        raise Problem(f"{file} cannot be opened: {error.strerror}") from None
    with open(fd, "rb") as source:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Problem(f"{file} is not a file")
        left = LARGEST_FILE
        with into.open("xb") as target:
            while piece := source.read(PIECE):
                left -= len(piece)
                if left < 0:
                    raise Problem("this package is refused: it is larger than an app may be")
                target.write(piece)


def _check_parts(said: inspected.Said, chosen: list[int]) -> None:
    """One app, and code this computer runs. Judged over all parts, not only the chosen."""
    parts = [said.parts[n] for n in chosen]
    first = parts[0]
    for part in parts:
        same = (part.package, part.version_code, set(part.signers))
        if same != (first.package, first.version_code, set(first.signers)):
            raise Problem("this package is refused: its parts are not of one app, version and signer")
    abis = {abi for part in said.parts for abi in part.abis}
    if abis and ABI not in abis:
        if any(abi.startswith("arm") for abi in abis):
            raise Problem(
                "this app is made only for ARM processors. It needs the ARM translator, which kite-droid"
                " does not have yet (M12)."
            )
        raise Problem("this app has no code for this computer's processor (64-bit x86)")


def _check_kept(library: Library, app: inspected.Part) -> str | None:
    """Data that was kept when an app was uninstalled goes to the same signer only (or to a key that it handed
    on to). None where there is no such data."""
    data = library.folder(app.package) / "data"
    if library.current(app.package) is not None or not data.exists():
        return None
    try:
        # Without a record nobody can say whose the data is, and then no package gets it.
        if (record := library.kept_data(app.package)) is None:
            raise Problem("unknown signer")
        _check_update(record, app)
    except Problem:
        raise Problem(
            "data was kept of an app with this id that somebody else signed, or of a newer version, and this"
            f" package does not get it. `kite-droid remove {app.package}` deletes that data; then this can be"
            " installed."
        ) from None
    return "the same as before, which gets the data that was kept"


def _check_update(old: dict | None, app: inspected.Part) -> str:
    if old is None:
        return "new app"
    was = set(old["signers"])
    if was == set(app.signers):
        signer = "the same as the installed one"
    elif len(was) == 1 and len(app.signers) == 1 and was <= set(app.past_signers):
        signer = "a new key, handed on by the installed one"
    else:
        raise Problem(
            "this package is signed by somebody else than the installed app, so it cannot replace it."
            f" `kite-droid remove {app.package}` removes the app and its data; then this can be installed."
        )
    if app.version_code < old["version_code"]:
        raise Problem(
            f"version {app.version_code} is older than the installed {old['version_code']}; apps are not"
            " taken back to an older version"
        )
    return signer


def _place(apks, chosen, base, said, made: Path) -> list[Path]:
    """base.apk and split_N.apk, read-only: Android loads no code from a file it can write (T61)."""
    files = []
    for number in chosen:
        name = "base.apk" if number == base else f"split_{number}.apk"
        apks[number].rename(made / name)
        (made / name).chmod(0o444)
        files.append(made / name)
    return files


def _take(folder: Path, names, into: Path) -> None:
    """Moves what a box made, if it is what was asked for: regular files of the expected names, not too
    much of them."""
    total = 0
    into.mkdir(parents=True, exist_ok=True)
    for name in sorted(os.listdir(folder)):
        # Moved first and looked at then: where it is now, nothing left of the box can exchange it.
        path = into / name
        (folder / name).rename(path)
        about = path.lstat()
        total += about.st_size
        if not stat.S_ISREG(about.st_mode) or not names(name) or total > LARGEST_MADE:
            raise Problem(inspected.BROKEN)
        path.chmod(0o444)


def _unpack(toolbox: Toolbox, files: list[Path], work: Path, made: Path) -> None:
    out = work / "libraries"
    out.mkdir()
    toolbox.unpack(files, out)
    _take(out, lambda n: n.startswith("lib") and n.endswith(".so"), made / "lib" / ABI)


def _compile(toolbox: Toolbox, app: str, made: Path, work: Path) -> None:
    out = work / "code"
    out.mkdir()
    toolbox.compile(app, made / "base.apk", out)
    _take(out, lambda n: n in ("base.odex", "base.vdex"), made / "oat" / ABI)


def _write_info(made: Path, summary: Summary, said, base: int, toolbox: Toolbox) -> dict:
    info = {
        "id": summary.app,
        "label": summary.label,
        "labels": said.app.labels,
        "category": said.app.category,
        "splash": said.app.splash,
        "version_name": summary.version_name,
        "version_code": summary.version_code,
        "signers": list(said.parts[base].signers),
        "debug_key": summary.debug_key,
        "permissions": list(summary.permissions),
        "features": list(said.app.features),
        **{name: list(getattr(said.app, name)) for name in OFFERS},
        "target_sdk": said.app.target_sdk,
        # The prepared code belongs to this Android: it is made again for another.
        "android": toolbox.parts.version,
    }
    (made / "info.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def _write_icons(out: Path, made: Path) -> None:
    (made / "icons").mkdir()
    for name in [*map(str, icons.SIZES), icons.SYMBOLIC]:
        with contextlib.suppress(FileNotFoundError):
            fd = os.open(out / f"icon-{name}.png", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with open(fd, "rb") as file:
                data = file.read(inspected.ICON_BYTES + 1)
            (made / "icons" / f"{name}.png").write_bytes(inspected.check_icon(data))
