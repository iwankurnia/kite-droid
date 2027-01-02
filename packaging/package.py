#!/usr/bin/env python3
"""Makes the packages from what `kd build` made. `kd package` runs it, one format in each container.

    package.py FORMAT OUT [--epoch N] [--microg FOLDER]    FORMAT: archive, deb, rpm or arch

The archive comes first: it holds the files and `install.sh`, which lays them out, and the other three are
made from it. Beside it lie FFmpeg's source and how we build it (LGPL 2.1). With `--microg`, a folder with the
files that packaging/microg/pins.toml names, there is a second package, kite-droid-microg, and the first one
recommends it. The same sources give the same bytes: every time is the epoch, and every list is sorted.
"""

import argparse
import hashlib
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGING = ROOT / "packaging"
VERSION = (PACKAGING / "VERSION").read_text(encoding="ascii").strip()
NAME = "kite-droid"
TOP = f"{NAME}-{VERSION}"
MICROG = f"{NAME}-microg"
# What the source of FFmpeg as we ship it consists of, beside its own archive.
FFMPEG_BUILD = (
    "tools/container/build-media.sh",
    "tools/container/media.Dockerfile",
    "bridge/Makefile",
    "bridge/media/*.[ch]",
    "bridge/view_shared.h",
    "platform/pins.toml",
)
# Where a file of the repository (the left; a folder ends with "/") lies in the archive.
PLACES = (
    ("host/", "lib/host/"),
    ("platform/", "lib/platform/"),
    ("build/kite-droid.jar", "lib/kite-droid.jar"),
    ("build/native/", "lib/native/"),
    ("build/bridge/licenses/", "doc/licenses/"),
    ("build/bridge/", "lib/bridge/"),
    ("packaging/apparmor/", "lib/apparmor/"),
    ("packaging/systemd/", "systemd/"),
    ("packaging/completions/", "completions/"),
    ("packaging/archive/", ""),
    ("packaging/NOTICE", "doc/NOTICE"),
    ("LICENSE", "doc/LICENSE"),
)
# Programs, beside what is marked as one in the repository.
PROGRAMS = ("lib/bridge/kd_host",)


class Problem(Exception):
    """Something the person can act on."""


def licences():
    spec = importlib.util.spec_from_file_location("kd_licences", ROOT / "tools/licences.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def place_of(name: str) -> str:
    for source, place in PLACES:
        if name == source or (source.endswith("/") and name.startswith(source)):
            return place + name[len(source) :]
    raise Problem(f"{name} has no place in a package (packaging/package.py, PLACES)")


def contents(root: Path = ROOT) -> dict[str, str]:
    """Each file of the packages: its place in the archive, and where it comes from. Stops where one of
    Android's files, or something made from them, would go in, and where a file has no licence."""
    checked = licences()
    names = checked.would_hold(root)
    android = [root / "cache/android", root / "cache/prepared"]
    if not android[0].is_dir() or "build/kite-droid.jar" not in names:
        raise Problem("Android's files or our build are not here: run tools/kd fetch and tools/kd build")
    if found := checked.faults(root, names, android):
        raise Problem("Nothing was packaged:\n  " + "\n  ".join(found))
    return {place_of(name): name for name in names}


def _mode(source: Path, place: str) -> int:
    return 0o755 if source.stat().st_mode & stat.S_IXUSR or place in PROGRAMS else 0o644


def pin(name: str, root: Path = ROOT) -> dict:
    return tomllib.loads((root / "platform/pins.toml").read_text())[name]


def checked(path: Path, sha256: str) -> Path:
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise Problem(f"{path} is not there, or is not the pinned file")
    return path


def microg_pins(root: Path = ROOT) -> dict:
    return tomllib.loads((root / "packaging/microg/pins.toml").read_text())


def microg_files(folder: Path, root: Path = ROOT) -> tuple[str, list[Path]]:
    """The version and the files of kite-droid-microg: those that are pinned, and no other."""
    pins = microg_pins(root)
    wanted = {one["name"]: one["sha256"] for one in pins.get("file", [])}
    if not wanted:
        raise Problem("packaging/microg/pins.toml names no files yet (step M11.3)")
    there = sorted(path.name for path in folder.iterdir())
    if there != sorted(wanted):
        raise Problem(f"{folder} holds {', '.join(there)}; pinned are {', '.join(sorted(wanted))}")
    return pins["version"], [checked(folder / name, wanted[name]) for name in there]


def stage(folder: Path, root: Path = ROOT, microg: Path | None = None) -> Path:
    """The archive's folder, laid out."""
    top = folder / TOP
    for place, name in contents(root).items():
        target = top / place
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
        target.chmod(_mode(root / name, place))
    # D8 made our dex, and may have put small classes of its own into it (packaging/NOTICE).
    r8 = checked(root / "cache/downloads" / pin("r8", root)["file"], pin("r8", root)["sha256"])
    with zipfile.ZipFile(r8) as jar:
        (top / "doc/licenses").mkdir(parents=True, exist_ok=True)
        (top / "doc/licenses/d8-LICENSE").write_bytes(jar.read("LICENSE"))
    if microg:
        (top / "microg").mkdir()
        for file in microg_files(microg, root)[1]:
            shutil.copyfile(file, top / "microg" / file.name)
    return top


def settle(folder: Path, epoch: int) -> None:
    """One time and one of two modes for everything, whatever the computer's umask."""
    for path in [folder, *folder.rglob("*")]:
        if path.is_dir() and not path.is_symlink():
            path.chmod(0o755)
        os.utime(path, (epoch, epoch), follow_symlinks=False)


def tarball(top: Path, target: Path, epoch: int) -> Path:
    settle(top, epoch)

    def anonymous(member: tarfile.TarInfo) -> tarfile.TarInfo:
        member.uid = member.gid = 0
        member.uname = member.gname = "root"
        member.mtime = epoch
        return member

    with tarfile.open(target, "w:xz", format=tarfile.GNU_FORMAT) as tar:
        # `add` goes through folders in the order of the names.
        tar.add(top, arcname=top.name, filter=anonymous)
    return target


def ffmpeg_source(out: Path, epoch: int, root: Path = ROOT) -> list[Path]:
    """FFmpeg's archive as we built from it, and our files that build it: beside the packages, as LGPL 2.1
    asks."""
    ffmpeg = pin("ffmpeg", root)
    source = checked(root / "cache/downloads" / ffmpeg["file"], ffmpeg["sha256"])
    shutil.copyfile(source, out / source.name)
    with tempfile.TemporaryDirectory() as folder:
        top = Path(folder) / f"{TOP}-ffmpeg-build"
        for pattern in FFMPEG_BUILD:
            found = sorted(root.glob(pattern))
            if not found:
                raise Problem(f"{pattern}: not there, and FFmpeg's source would be incomplete")
            for path in found:
                target = top / path.relative_to(root)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
                target.chmod(0o755 if path.suffix == ".sh" else 0o644)
        return [out / source.name, tarball(top, out / f"{top.name}.tar.xz", epoch)]


def archive(out: Path, epoch: int, root: Path = ROOT, microg: Path | None = None) -> list[Path]:
    with tempfile.TemporaryDirectory() as folder:
        top = stage(Path(folder), root, microg)
        made = [tarball(top, out / f"{TOP}.tar.xz", epoch)]
    if microg:
        # Also alone, to update microG without a new kite-droid.
        version, files = microg_files(microg, root)
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder) / f"{MICROG}-{version}"
            (top / "microg").mkdir(parents=True)
            for file in files:
                shutil.copyfile(file, top / "microg" / file.name)
            made.append(tarball(top, out / f"{top.name}.tar.xz", epoch))
    return made


def _unpacked(out: Path, folder: Path) -> Path:
    with tarfile.open(out / f"{TOP}.tar.xz") as tar:
        tar.extractall(folder, filter="data")
    return folder / TOP


def _run(command: list[str], epoch: int) -> None:
    environment = {**os.environ, "SOURCE_DATE_EPOCH": str(epoch)}
    if subprocess.run(command, env=environment, check=False).returncode:
        raise Problem(f"{command[0]} failed; its messages are above")


def _control(tree: Path, text: str, scripts: tuple[tuple[str, int], ...] = ()) -> None:
    control = tree / "DEBIAN"
    control.mkdir()
    (control / "control").write_text(text)
    (control / "control").chmod(0o644)
    for name, mode in scripts:
        shutil.copyfile(PACKAGING / "deb" / name, control / name)
        (control / name).chmod(mode)


def _dpkg(tree: Path, target: Path, epoch: int) -> Path:
    settle(tree, epoch)
    command = ["dpkg-deb", "--root-owner-group", "-Zxz", "--threads-max=1", "--build"]
    _run([*command, str(tree), str(target)], epoch)
    return target


def _size(tree: Path) -> int:
    return sum(p.stat().st_size for p in tree.rglob("*") if p.is_file() and not p.is_symlink()) // 1024 + 1


def deb(out: Path, epoch: int, microg: Path | None = None) -> list[Path]:
    made = []
    target = out / f"{NAME}_{VERSION}_amd64.deb"
    with tempfile.TemporaryDirectory() as folder:
        top = _unpacked(out, Path(folder))
        tree = Path(folder) / "tree"
        layout = ["sh", str(top / "install.sh"), "--destdir", str(tree), "--prefix", "/usr"]
        _run([*layout, "--zsh-dir", "share/zsh/vendor-completions"], epoch)
        # Debian's place for the licence. The packed NOTICE is the text of it.
        shutil.copyfile(top / "doc/NOTICE", tree / "usr/share/doc/kite-droid/copyright")
        for path in tree.rglob("*"):
            if not path.is_symlink() and path.is_file():
                path.chmod(0o755 if path.stat().st_mode & stat.S_IXUSR else 0o644)
        # microG is a package of its own.
        shutil.rmtree(tree / "usr/lib/kite-droid/microg", ignore_errors=True)
        text = (PACKAGING / "deb/control").read_text()
        text = text.replace("@VERSION@", VERSION).replace("@SIZE@", str(_size(tree)))
        if microg:
            text = text.replace("Recommends: ", f"Recommends: {MICROG}, ")
        _control(tree, text, (("postinst", 0o755), ("prerm", 0o755), ("triggers", 0o644)))
        made.append(_dpkg(tree, target, epoch))
    if microg:
        version, files = microg_files(microg)
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder) / "tree"
            place = tree / "usr/lib/kite-droid/microg"
            place.mkdir(parents=True)
            for file in files:
                shutil.copyfile(file, place / file.name)
                (place / file.name).chmod(0o644)
            text = (PACKAGING / "microg/control").read_text()
            _control(tree, text.replace("@VERSION@", version).replace("@SIZE@", str(_size(tree))))
            made.append(_dpkg(tree, out / f"{MICROG}_{version}_all.deb", epoch))
    return made


def _rpmbuild(out: Path, epoch: int, source: Path, spec_text: str) -> Path:
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "SOURCES").mkdir()
        shutil.copyfile(source, work / "SOURCES" / source.name)
        spec = work / "package.spec"
        spec.write_text(spec_text)
        command = ["rpmbuild", "-bb", "--quiet", str(spec)]
        for setting in (
            f"_topdir {work}",
            "_buildhost reproducible",
            "use_source_date_epoch_as_buildtime 1",
            "clamp_mtime_to_source_date_epoch 1",
        ):
            command += ["--define", setting]
        _run(command, epoch)
        (made,) = (work / "RPMS").rglob("*.rpm")
        target = out / made.name
        shutil.copyfile(made, target)
    return target


def rpm(out: Path, epoch: int, microg: Path | None = None) -> list[Path]:
    spec = (PACKAGING / "rpm/kite-droid.spec").read_text().replace("@VERSION@", VERSION)
    if microg:
        spec = spec.replace("Recommends:     ", f"Recommends:     {MICROG}\nRecommends:     ", 1)
    made = [_rpmbuild(out, epoch, out / f"{TOP}.tar.xz", spec)]
    if microg:
        version = microg_files(microg)[0]
        spec = (PACKAGING / "microg/kite-droid-microg.spec").read_text().replace("@VERSION@", version)
        made.append(_rpmbuild(out, epoch, out / f"{MICROG}-{version}.tar.xz", spec))
    return made


def _makepkg(out: Path, epoch: int, source: Path, recipe: str, beside: tuple[Path, ...] = ()) -> Path:
    # makepkg writes the folder it builds in into the package, so it is the same one every time.
    work = Path(tempfile.gettempdir()) / "kite-droid-makepkg"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir()
    try:
        shutil.copyfile(source, work / source.name)
        recipe = recipe.replace("@SUM@", hashlib.sha256(source.read_bytes()).hexdigest())
        (work / "PKGBUILD").write_text(recipe)
        for file in beside:
            shutil.copyfile(file, work / file.name)
        settle(work, epoch)
        # -d: what it needs at run time is not needed to pack it.
        environment = f"PKGDEST={work}/out", f"BUILDDIR={work}/build", "PKGEXT=.pkg.tar.zst"
        _run(["env", "-C", str(work), *environment, "makepkg", "-d", "--noconfirm"], epoch)
        (made,) = (work / "out").glob("*.pkg.tar.zst")
        target = out / made.name
        shutil.copyfile(made, target)
        # The recipe as built is the one to publish.
        into = out / source.name.removesuffix(".tar.xz")
        into.mkdir()
        for name in ("PKGBUILD", *(file.name for file in beside)):
            shutil.copyfile(work / name, into / name)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return target


def arch(out: Path, epoch: int, microg: Path | None = None) -> list[Path]:
    recipe = (PACKAGING / "arch/PKGBUILD").read_text().replace("@VERSION@", VERSION)
    if microg:
        # Arch has no "recommends": what is optional is named at installing.
        recipe = recipe.replace("optdepends=(", f"optdepends=('{MICROG}: microG, for apps that want it' ")
    script = PACKAGING / "arch/kite-droid.install"
    made = [_makepkg(out, epoch, out / f"{TOP}.tar.xz", recipe, (script,))]
    if microg:
        version = microg_files(microg)[0]
        recipe = (PACKAGING / "microg/PKGBUILD").read_text().replace("@VERSION@", version)
        made.append(_makepkg(out, epoch, out / f"{MICROG}-{version}.tar.xz", recipe))
    return made


FORMATS = {"archive": archive, "deb": deb, "rpm": rpm, "arch": arch}


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("format", choices=FORMATS)
    parser.add_argument("out", type=Path)
    parser.add_argument("--epoch", type=int, default=0)
    parser.add_argument("--microg", type=Path, help="the folder with microG's files")
    arguments = parser.parse_args(words)
    arguments.out.mkdir(parents=True, exist_ok=True)
    try:
        out = arguments.out.resolve()
        named = {"microg": arguments.microg} if arguments.microg else {}
        made = FORMATS[arguments.format](out, arguments.epoch, **named)
        if arguments.format == "archive":
            made += ffmpeg_source(out, arguments.epoch)
    except Problem as problem:
        print(f"package.py: {problem}", file=sys.stderr)
        return 1
    for one in made:
        digest = hashlib.sha256(one.read_bytes()).hexdigest()
        print(f"{one.name}  {one.stat().st_size} bytes  sha256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
