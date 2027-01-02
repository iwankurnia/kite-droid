"""Runs what reads or compiles a package, each in a box with no data, no network and one folder to write."""

import contextlib
import os
import select
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import box, inspected
from .library import erase
from .paths import Problem

# What a tool of ours may print. A hostile package must not fill the disk or the memory through it.
MOST_OUTPUT = 4 * 1024 * 1024
INSPECT_SECONDS = 120
COMPILE_SECONDS = 600
# The app id of the box in which packages are inspected. It is no app's: a package name has no such part.
INSPECTOR = "kitedroid.inspect"
DEX2OAT = "/apex/com.android.art/bin/dex2oat64"
INSPECT = "org.kitedroid.tools.Inspect"


@dataclass(frozen=True)
class Parts:
    """Where Android and our own side of it are."""

    system: Path
    apex: Path
    # What platform/prepare.py made; its name is a digest of what it was made from.
    prepared: Path
    jar: Path
    libraries: Path
    desktop: Mapping[str, Path] = field(default_factory=dict)
    # The web view, where there is one.
    web: Path | None = None

    @classmethod
    def find(cls, folder: Path, prepared: Path | None = None, files: Path | None = None) -> "Parts":
        """In `folder`; `prepared` is where what was made on this computer lies (setup.py), and `files` where
        Android's own folders are if not in `folder` (images.py)."""
        # As it is now: a newer Android fetched meanwhile does not change this one under an app.
        files = files.resolve() if files else folder
        parts = cls(
            files / "system",
            files / "apex",
            prepared or folder / "prepared",
            folder / "kite-droid.jar",
            folder / "native",
            web=files / "product/app/webview" if (files / "product/app/webview").is_dir() else None,
        )
        for needed in (parts.system, parts.apex, parts.prepared / "environment", parts.jar, parts.libraries):
            if not needed.exists():
                raise Problem(f"Android's parts are not all in {folder} ({needed.name} is missing).")
        return parts

    @property
    def version(self) -> str:
        """Prepared code is made again when this changes."""
        return self.prepared.resolve().name


def described(
    parts: Parts, app: str, data: Path, package: Mapping[str, Path], output: Path, **more
) -> box.Box:
    return box.Box(
        app,
        system=parts.system,
        apex=parts.apex,
        prepared=parts.prepared,
        jar=parts.jar,
        libraries=parts.libraries,
        package=package,
        data=data,
        desktop=parts.desktop,
        output=output,
        **more,
    )


@contextlib.contextmanager
def scratch(beside: Path) -> Iterator[Path]:
    """A folder for a box's data, removed afterwards whatever the box made of it."""
    folder = Path(tempfile.mkdtemp(prefix="tool-", dir=beside))
    try:
        yield folder
    finally:
        erase(folder)


def _drain(log: socket.socket) -> None:
    """Android blocks on a full log, so what nobody reads is read away. Ends when the socket is shut."""
    with contextlib.suppress(OSError):
        while log.recv(8192):
            pass


class Cancelled(Problem):
    """The person has called it off."""


class Cancel:
    """A call to stop, from any thread. `fd` is readable from then on, so it can be waited for."""

    def __init__(self) -> None:
        self.fd, self._write = os.pipe()
        self.called = False

    def __call__(self) -> None:
        if not self.called:
            self.called = True
            os.write(self._write, b"x")

    def check(self) -> None:
        if self.called:
            raise Cancelled("cancelled")

    def wait(self, seconds: float) -> None:
        select.select([self.fd], [], [], seconds)
        self.check()


def run(
    description: box.Box,
    command: list[str],
    seconds: float,
    change=lambda words: words,
    cancel: Cancel | None = None,
) -> tuple:
    """The exit code and the output of a command in its own box; ends it when it takes too long, says too much
    or is called off."""
    if cancel:
        cancel.check()
    read, write = os.pipe()
    try:
        with open(write, "wb") as given:
            running = box.start(description, command, change=change, stdout=given, stderr=given)
        drain = threading.Thread(target=_drain, args=(running.log,), daemon=True)
        drain.start()
        output = bytearray()
        deadline = time.monotonic() + seconds
        try:
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise Problem("checking the package took too long")
                ready = select.select([read, *([cancel.fd] if cancel else [])], [], [], left)[0]
                if cancel:
                    cancel.check()
                if read not in ready:
                    continue
                piece = os.read(read, 65536)
                if not piece:
                    break
                output += piece
                if len(output) > MOST_OUTPUT:
                    raise Problem("checking the package gave more output than it may")
            code = running.process.wait(max(deadline - time.monotonic(), 1))
        except subprocess.TimeoutExpired:
            raise Problem("checking the package took too long") from None
        finally:
            with contextlib.suppress(OSError):
                running.log.shutdown(socket.SHUT_RD)
            drain.join()
            running.close()
        return code, bytes(output)
    finally:
        os.close(read)


class Toolbox:
    """Inspects and compiles packages. `change` is for the tests (`for_a_container` of tools/boxed.py)."""

    def __init__(
        self, parts: Parts, language: str = "en", change=lambda words: words, cancel: Cancel | None = None
    ) -> None:
        self.parts, self.language, self.change, self.cancel = parts, language, change, cancel

    def inspect(self, apks: list[Path], out: Path) -> inspected.Said:
        """Verifies each file and describes the app; draws the base's icon into out/icon.png."""
        said = inspected.answer(self._java(["Inspect"], apks, out)[1])
        return inspected.check(said, len(apks))

    def unpack(self, apks: list[Path], out: Path) -> None:
        """The libraries for this processor, into `out`, out of those files."""
        inspected.answer(self._java(["--unpack"], apks, out)[1])

    def _java(self, mode: list[str], apks: list[Path], out: Path) -> tuple:
        names = {f"{number}.apk": apk for number, apk in enumerate(apks)}
        files = [f"/data/app/{INSPECTOR}/{name}" for name in names]
        flags = ["--unpack"] if mode == ["--unpack"] else []
        command = [*box.RUNTIME, INSPECT, *flags, box.OUTPUT, *files]
        with scratch(out.parent) as data:
            description = described(
                self.parts,
                INSPECTOR,
                data,
                names,
                out,
                settings={"KD_LOCALE": self.language},
            )
            code, output = run(description, command, INSPECT_SECONDS, self.change, self.cancel)
        if code and inspected.MARK not in output:
            raise Problem(f"the package could not be checked (the check ended with {code})")
        return code, output

    def compile(self, app: str, apk: Path, out: Path) -> None:
        """Prepares the app's code once (T9) into out/base.odex and out/base.vdex."""
        paths = box.class_paths(self.parts.prepared)
        boot = paths["DEX2OATBOOTCLASSPATH"]
        place = f"/data/app/{app}/base.apk"
        command = [DEX2OAT]
        options = ("-Xms64m", "-Xmx512m", "-Xgc:CC", f"-Xbootclasspath:{boot}")
        for option in (*options, f"-Xbootclasspath-locations:{boot}"):
            command += ["--runtime-arg", option]
        command += [
            f"--boot-image={box.BOOT}/boot.art",
            f"--dex-file={place}",
            f"--dex-location={place}",
            f"--oat-file={box.OUTPUT}/base.odex",
            "--android-root=/system",
            "--instruction-set=x86_64",
            "--compiler-filter=verify",
            "--class-loader-context=PCL[]",
            f"-j{min(os.cpu_count() or 1, 4)}",
        ]
        with scratch(out.parent) as data:
            description = described(self.parts, app, data, {"base.apk": apk}, out)
            code, output = run(description, command, COMPILE_SECONDS, self.change, self.cancel)
        if code or not (out / "base.odex").is_file():
            tail = inspected.printable(output[-400:].decode(errors="replace"), 400)
            raise Problem(f"the app's code could not be prepared (dex2oat ended with {code}). {tail}")
