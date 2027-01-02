"""Takes Android's images apart, without root and without mounting, and keeps only the files of
platform/files.toml.

    <data>/android/fetched/<key>/   system/ apex/ product/, whole; never changed
    <data>/android/fetched/.new-*/  one being made; whatever is found of it later is removed
    <data>/android/current          a link to the one in use, changed in one step
    <data>/android/download/        what is being fetched

The images come from outside. Their checksums are checked before they get here (fetch.py); beside that the
tools that read them run in a sandbox that can write one new folder only, and what they made is looked over
before any of it is used.
"""

import contextlib
import errno
import fcntl
import hashlib
import os
import re
import resource
import secrets
import shutil
import stat
import subprocess
import tomllib
import zipfile
from collections.abc import Callable
from pathlib import Path

from . import bundles, fetch
from .library import erase, sync, sync_tree
from .paths import Problem
from .setup import PLATFORM, _platform

LISTED = PLATFORM / "files.toml"
WEB_VIEW = "app/webview"
MODULE_NAME = re.compile(r"[A-Za-z0-9_.]+")
# The folders of Android that a link of Android's may name.
ROOTS = ("system", "apex", "product", "vendor", "system_ext", "system_dlkm", "data", "proc", "dev")
# No module comes near this, and nothing an image holds is larger than an image.
LARGEST_MODULE = 400 * 1024 * 1024
LARGEST_FILE = 2 * 1024**3
# The most that is on the disk at once: both the system image and what comes out of it (MEASUREMENTS.md).
NEEDED = 3_200_000_000
SECONDS = 900
Progress = Callable[[str], None]


def listed(path: Path = LISTED) -> set[str]:
    return {
        name for group in tomllib.loads(path.read_text(encoding="utf-8")).values() for name in group["files"]
    }


def key(parts: dict, names: set[str]) -> str:
    said = "".join(parts[one].sha256 for one in sorted(parts)) + "\n".join(sorted(names))
    return hashlib.sha256(said.encode()).hexdigest()[:16]


def _limits() -> None:
    resource.setrlimit(resource.RLIMIT_FSIZE, (LARGEST_FILE, LARGEST_FILE))


# The packages that bring the two unpacking tools.
TOOLS = {"fsck.erofs": "erofs-utils", "debugfs": "e2fsprogs"}


def tool(name: str, path: str | None = None) -> str | None:
    """Where an unpacking tool is. debugfs lies in sbin, which a person's PATH often leaves out."""
    path = os.environ.get("PATH", os.defpath) if path is None else path
    return shutil.which(name, path=f"{path}:/usr/sbin:/sbin")


def _sandboxed(image: Path, out: Path, words: list[str]) -> str:
    """The tool sees the system's programs, the one image at /image and the one folder at /out."""
    program = tool(words[0])
    if not program:
        raise Problem(f"{words[0]} is not there: install the package `{TOOLS[words[0]]}`")
    command = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL"]
    command += ["--ro-bind", "/usr", "/usr"]
    for name in ("lib", "lib64", "bin", "sbin"):
        command += ["--symlink", f"usr/{name}", f"/{name}"]
    command += [
        "--ro-bind",
        str(image),
        "/image",
        "--bind",
        str(out),
        "/out",
        "--remount-ro",
        "/",
        "--",
        program,
        *words[1:],
    ]
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            preexec_fn=_limits,
            timeout=SECONDS,
            check=False,
        )
    except FileNotFoundError:
        raise Problem("bubblewrap is not installed (`kite-droid doctor` says what is needed)") from None
    except subprocess.TimeoutExpired:
        raise Problem("Android could not be unpacked: it took far too long") from None
    if done.returncode:
        if shutil.disk_usage(out).free < 10 * 1024 * 1024:
            raise OSError(errno.ENOSPC, "no room left")
        raise Problem(f"Android could not be unpacked ({words[0]}): {done.stderr.strip()[-300:]}")
    return done.stderr


def extract(image: Path, out: Path) -> None:
    """The files of an erofs or ext4 image, put into `out`, which does not exist yet."""
    with image.open("rb") as file:
        head = file.read(1082)
    out.mkdir()
    if head[1024:1028] == b"\xe2\xe1\xf5\xe0":
        _sandboxed(image, out, ["fsck.erofs", "--extract=/out", "--overwrite", "--no-preserve", "/image"])
    elif head[1080:1082] == b"\x53\xef":
        said = _sandboxed(image, out, ["debugfs", "-R", 'rdump / "/out"', "/image"])
        # debugfs ends with success whatever happened; that it cannot give files away is as wanted.
        wrong = [
            line
            for line in said.splitlines()
            if line and not line.startswith("debugfs ") and "while changing ownership of" not in line
        ]
        if wrong:
            raise Problem("Android could not be unpacked:\n" + "\n".join(wrong[:5]))
        shutil.rmtree(out / "lost+found", ignore_errors=True)
    else:
        raise Problem("Android could not be unpacked: this is no file system image we read")
    # Folders stay writable for their owner, so that they can be removed again.
    for place, folders, _ in os.walk(out):
        for name in folders:
            path = os.path.join(place, name)
            if not os.path.islink(path):
                os.chmod(path, os.lstat(path).st_mode | stat.S_IRWXU)


def _bad_name(name: str) -> bool:
    return "\\" in name or not name.isprintable()


def _stays_inside(tree: Path, link: str) -> bool:
    """Follows the link as Android would, its folders at the top of `tree`: never out of it."""
    steps, place, hops = link.split("/"), [], 0
    while steps:
        step = steps.pop(0)
        if step in ("", "."):
            continue
        if step == "..":
            if not place:
                return False
            place.pop()
            continue
        path = tree.joinpath(*place, step)
        if not path.is_symlink():
            place.append(step)
            continue
        hops += 1
        target = os.readlink(path)
        if hops > 40 or (target.startswith("/") and target.split("/")[1] not in ROOTS):
            return False
        if target.startswith("/"):
            place = []
        steps = target.split("/") + steps
    return True


def check_tree(tree: Path) -> None:
    """Only folders, ordinary files and links, with sensible names, and no link that leads out."""
    for place, folders, names in os.walk(tree):
        for name in [*folders, *names]:
            path = Path(place) / name
            relative = path.relative_to(tree).as_posix()
            if _bad_name(name):
                raise Problem(f"Android's image holds a file with a bad name: {relative[:100]!r}")
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                if not _stays_inside(tree, relative):
                    raise Problem(f"Android's image holds a link that leads out of it: {relative[:100]}")
            elif stat.S_ISDIR(mode):
                # Android's own modes (0750, 0751) mean its users and groups, which are not here.
                path.chmod(0o755)
            elif not stat.S_ISREG(mode):
                raise Problem(
                    f"Android's image holds what is neither file, folder nor link: {relative[:100]}"
                )


def _prune(tree: Path, below: str, keep: set[str]) -> None:
    for place, _, names in os.walk(tree / below):
        for name in names:
            path = Path(place) / name
            if not path.is_symlink() and path.relative_to(tree).as_posix() not in keep:
                path.unlink()


def _real_folder(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _module(package: Path, new: Path, keep: set[str]) -> None:
    name = package.stem
    if package.is_symlink() or not package.is_file() or not MODULE_NAME.fullmatch(name):
        raise Problem(f"Android's image holds a module that is not a file with a plain name: {name[:100]!r}")
    image = new / "module.img"
    try:
        with bundles.open_zip(package) as archive:
            bundles.check_entries(archive.infolist())
            if "original_apex" in archive.namelist():
                inner = new / "module.apex"
                _take(archive, "original_apex", inner)
                with bundles.open_zip(inner) as real:
                    bundles.check_entries(real.infolist())
                    _take(real, "apex_payload.img", image)
                inner.unlink()
            else:
                _take(archive, "apex_payload.img", image)
    except (zipfile.BadZipFile, KeyError, NotImplementedError, RuntimeError, EOFError, bundles.Problem):
        raise Problem(f"Android's module {name} is broken") from None
    extract(image, new / "apex" / name)
    image.unlink()
    _prune(new, f"apex/{name}", keep)


def _take(archive: zipfile.ZipFile, entry: str, into: Path) -> None:
    left = LARGEST_MODULE
    with archive.open(entry) as source, into.open("xb") as out:
        while piece := source.read(fetch.CHUNK):
            left -= len(piece)
            if left < 0:
                raise Problem("Android's image holds a module that is far too large")
            out.write(piece)


def build(new: Path, system: Path, product: Path, keep: set[str], say: Progress) -> None:
    """Fills `new` with the listed files, and removes the images and module packages as soon as they are
    taken apart."""
    say("Taking Android apart")
    extract(system, new / "raw")
    system.unlink()
    if not _real_folder(new / "raw/system"):
        raise Problem("Android's system image has no folder `system`")
    (new / "raw/system").rename(new / "system")
    erase(new / "raw")

    say("Taking Android's modules apart")
    apex = new / "system/apex"
    if not _real_folder(apex):
        raise Problem("Android's system image has no modules")
    (new / "apex").mkdir()
    packages = sorted([*apex.glob("*.apex"), *apex.glob("*.capex")], key=lambda path: path.stem)
    # The list Android's linker configuration is made from; written while the packages are still there.
    (new / "apex/apex-info-list.xml").write_text(_platform("unpack").module_list(packages), encoding="utf-8")
    _prune(new, "system", keep | {f"system/apex/{one.name}" for one in packages})
    for package in packages:
        _module(package, new, keep)
        package.unlink()

    say("Taking Android's web view")
    extract(product, new / "raw")
    product.unlink()
    view = new / "raw" / WEB_VIEW
    if not (_real_folder(new / "raw/app") and _real_folder(view)):
        raise Problem(f"Android's product image has no folder `{WEB_VIEW}`")
    (new / "product/app").mkdir(parents=True)
    view.rename(new / "product" / WEB_VIEW)
    erase(new / "raw")
    _prune(new, "product", keep)

    check_tree(new)
    for name in keep:
        path = new / name
        inside = os.path.realpath(path.parent) == os.path.join(os.path.realpath(new), os.path.dirname(name))
        if not inside or path.is_symlink() or not path.is_file():
            raise Problem(f"Android's images lack {name}")


@contextlib.contextmanager
def _locked(android: Path):
    android.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(android / "lock", "a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("Android is being fetched or removed by another kite-droid already") from None
        yield


def _in_use(android: Path) -> bool:
    """Whether an app runs: it holds what was made from the Android it uses (setup.hold)."""
    for hold in android.glob("made/*/hold"):
        with contextlib.suppress(FileNotFoundError), hold.open() as file:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    return False


def _clean(android: Path, current: str) -> None:
    """Removes what was left half made, and older ones while no app runs. Call with the lock held."""
    (android / "current.new").unlink(missing_ok=True)
    fetched = android / "fetched"
    if not fetched.is_dir():
        return
    for one in fetched.iterdir():
        if one.name != current and (one.name.startswith(".new-") or not _in_use(android)):
            erase(one)


def present(android: Path, which: str) -> bool:
    return (
        os.path.realpath(android / "current") == os.path.realpath(android / "fetched" / which)
        and (android / "current/system").is_dir()
    )


OLDER = "Android here is older than the one this kite-droid names: `kite-droid setup` fetches that one."


def older(ours: Path, android: Path) -> bool:
    """Whether what was fetched into `android` is behind the newest build that we name. `ours` is where a
    package may have put Android beside our own parts, which is not for `setup` to replace. Nothing is asked
    of the network."""
    if (ours / "system").is_dir() or not (android / "current/system").is_dir():
        return False
    first = fetch.builds()[0]
    if present(android, key(first.parts, listed())):
        return False
    try:
        # A later one than we name is not older: our package went back.
        return int((android / "current/build").read_text(encoding="ascii")) <= int(first.build)
    except (OSError, ValueError):
        return True


def install(
    android: Path,
    about: fetch.Android,
    say: Progress,
    given: Path | None = None,
    keep: set[str] | None = None,
    secure: bool = True,
    needed: int = NEEDED,
) -> bool:
    """Fetches, checks and unpacks; the one in use stays in use until the new one is whole. False where it
    is there already. A break leaves the download to go on from; a cancel or a full disk leaves nothing."""
    keep = listed() if keep is None else keep
    which = key(about.parts, keep)
    # Each build's download in a folder of its own: a half one of another build is never gone on from.
    downloads = android / "download" / which[:16]
    with _locked(android):
        for other in (android / "download").glob("*"):
            if other.name != downloads.name:
                shutil.rmtree(other, ignore_errors=True)
        _clean(android, os.path.basename(os.path.realpath(android / "current")))
        if present(android, which):
            return False
        try:
            fetch.room(android, needed)
            new = android / "fetched" / f".new-{secrets.token_hex(8)}"
            new.mkdir(parents=True, mode=0o700)
            try:
                images = {}
                for name, part in about.parts.items():
                    if given:
                        say(f"Reading {part.file}")
                        images[name] = fetch.from_copy(part, given, downloads)
                    else:
                        say(f"Fetching {part.file} ({part.packed / 1e6:.0f} MB)")
                        images[name] = fetch.download(part, downloads, secure)
                build(new, images["system"], images["product"], keep, say)
                (new / "build").write_text(about.build, encoding="ascii")
                sync_tree(new)
                target = android / "fetched" / which
                if target.exists():
                    erase(target)
                new.rename(target)
            finally:
                if new.exists():
                    erase(new)
            os.symlink(f"fetched/{which}", android / "current.new")
            os.replace(android / "current.new", android / "current")
            sync(android)
        except (KeyboardInterrupt, fetch.Gone):
            shutil.rmtree(downloads.parent, ignore_errors=True)
            raise
        except OSError as error:
            if error.errno in (errno.ENOSPC, errno.EDQUOT):
                shutil.rmtree(downloads.parent, ignore_errors=True)
                raise Problem("there is not enough room on the disk for Android; nothing was kept") from None
            raise Problem(f"Android could not be fetched: {error.strerror or error}") from None
        shutil.rmtree(downloads.parent, ignore_errors=True)
        _clean(android, which)
    return True


def install_first(
    android: Path, known: list[fetch.Android], say: Progress, given: Path | None = None, **more
) -> bool:
    """`install` of the first build that is still there. Only a build that is gone leads to the next one:
    whatever else goes wrong, a wrong checksum before all, stops here."""
    if given:
        known = [fetch.which_build(known, given)]
    for number, about in enumerate(known):
        if number:
            say(f"Taking {about.name} instead ({about.download / 1e6:.0f} MB)")
        try:
            return install(android, about, say, given, **more)
        except fetch.Gone as gone:
            say(f"{about.name} is no longer at Google: {gone}")
    raise Problem(
        "Google has none of the builds of Android that kite-droid knows any more. With a copy of one:"
        " `kite-droid setup --from FILE`. Otherwise update kite-droid. An Android that is here already goes"
        " on working."
    )


def remove(android: Path) -> bool:
    """Frees the room. Apps and their data stay. False where there was nothing."""
    if not android.is_dir():
        return False
    with _locked(android):
        if _in_use(android):
            raise Problem("an app is running: close your apps first (`kite-droid stop ID`)")
        found = False
        (android / "current").unlink(missing_ok=True)
        (android / "current.new").unlink(missing_ok=True)
        for name in ("fetched", "download", "made"):
            folder = android / name
            if folder.is_dir():
                found = True
                for one in folder.iterdir():
                    erase(one) if one.is_dir() else one.unlink()
                folder.rmdir()
    return found
