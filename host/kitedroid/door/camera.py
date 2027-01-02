"""The door's cameras: a socket on which an app asks for pictures and gets memory to read them from. The
helper films, by bridge/view.c; the app has no connection to PipeWire (docs/camera.md, T190).

Whether an app may film is asked anew whenever something changes, and what it films with is closed at once
when it may not. What the app's process believes counts for nothing here.
"""

import ctypes
import os
from collections.abc import Callable
from pathlib import Path

from gi.repository import GLib

# An app's process asks once.
ASKED_AT_MOST = 4


def kinds(devices: Path = Path("/sys/class/video4linux")) -> list[str]:
    """Which kinds of camera the computer has, for what an app is told of it at its start: "front" for one
    that is built in, which looks at the person, and "external" for one at a cable. bridge/view.c says the
    same of each."""
    found = set()
    for device in sorted(devices.glob("video*")):
        try:
            # A camera has more than one device file; those after the first are not for pictures.
            if (device / "index").read_text().strip() != "0":
                continue
            loose = (device / "device/../removable").read_text().strip() == "removable"
        except OSError:
            # Not at a USB port: built in.
            loose = False
        found.add("external" if loose else "front")
    return sorted(found)


class Camera:
    """One app's cameras, for one start of it. `may` says whether it may film now; `filming` hears when it
    begins and when it stops."""

    def __init__(
        self,
        library: Path,
        app_id: str,
        label: str,
        may: Callable[[], bool],
        filming: Callable[[bool], None] = lambda on: None,
    ) -> None:
        self.library, self.app_id, self.label = library, app_id, label
        self.may, self.filming = may, filming
        self.asked = 0
        self.seen = True
        self.films = False
        self.view: ctypes.CDLL | None = None
        self.handles: list[int] = []
        self.bell = -1
        self.watch = 0

    def connection(self) -> tuple[dict, int | None]:
        """The answer to send, and the app's end of the socket, or why there is none."""
        self.asked += 1
        if self.asked > ASKED_AT_MOST:
            return {"ok": False, "why": "asked too often", "errno": 0}, None
        if not self.view:
            try:
                self.view = ctypes.CDLL(str(self.library))
            except OSError:
                # Ours is not there, or the desktop has no PipeWire.
                return {"ok": False, "why": "there are no cameras here", "errno": 0}, None
        if self.bell < 0:
            self.bell = os.eventfd(0, os.EFD_CLOEXEC | os.EFD_NONBLOCK)
            self.watch = GLib.unix_fd_add_full(
                GLib.PRIORITY_DEFAULT, self.bell, GLib.IOCondition.IN, self._rung
            )
        handle = ctypes.c_uint(0)
        names = (one.encode("utf-8", "replace").replace(b"\0", b"") for one in (self.app_id, self.label))
        file = self.view.kd_view_for(*names, self.bell, ctypes.byref(handle))
        if file < 0:
            return {"ok": False, "why": os.strerror(-file), "errno": 0}, None
        self.handles.append(handle.value)
        self.look()
        return {"ok": True, "file": True}, file

    def show(self, seen: bool) -> None:
        """An app that the person does not see does not film."""
        self.seen = seen
        self.look()

    def look(self) -> None:
        """Something that counts may have changed."""
        if not self.handles:
            return
        allowed = self.seen and self.may()
        for handle in self.handles:
            self.view.kd_view_allow(handle, allowed)
        self._tell()

    def close(self) -> None:
        for handle in self.handles:
            self.view.kd_view_end(handle)
        self.handles.clear()
        self._tell()
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.bell >= 0:
            os.close(self.bell)
            self.bell = -1

    def _rung(self, *_: object) -> bool:
        os.eventfd_read(self.bell)
        self._tell()
        return True

    def _tell(self) -> None:
        films = any(self.view.kd_view_filming(handle) for handle in self.handles)
        if films != self.films:
            self.films = films
            self.filming(films)
