"""The door's sound: a socket on which an app asks for streams and gets memory to write them into, or to read
what the microphone hears from. Playing and recording are done here, by bridge/speaker.c; the app has no
connection to PipeWire (docs/sound.md, T190).

Whether an app may hear is asked anew whenever something changes, and until it may what it records is
silence. What the app's process believes counts for nothing here.
"""

import ctypes
import os
from collections.abc import Callable
from pathlib import Path

from gi.repository import GLib

from .. import icons

# An app's process asks once.
ASKED_AT_MOST = 4


class Sound:
    """One app's sound, for one start of it. `may` says whether it may hear the microphone now; `hearing` is
    told when it begins and when it stops."""

    def __init__(
        self,
        library: Path,
        app_id: str,
        label: str,
        may: Callable[[], bool] = lambda: False,
        hearing: Callable[[bool], None] = lambda on: None,
    ) -> None:
        self.library, self.app_id, self.label = library, app_id, label
        self.may, self.hearing = may, hearing
        self.asked = 0
        self.hears = False
        self.speaker: ctypes.CDLL | None = None
        self.handles: list[int] = []
        self.bell = -1
        self.watch = 0

    def connection(self) -> tuple[dict, int | None]:
        """The answer to send, and the app's end of the socket, or why there is none."""
        self.asked += 1
        if self.asked > ASKED_AT_MOST:
            return {"ok": False, "why": "asked too often", "errno": 0}, None
        if not self.speaker:
            try:
                self.speaker = ctypes.CDLL(str(self.library))
            except OSError:
                # Ours is not there, or the desktop has no PipeWire.
                return {"ok": False, "why": "there is no sound here", "errno": 0}, None
        if self.bell < 0:
            self.bell = os.eventfd(0, os.EFD_CLOEXEC | os.EFD_NONBLOCK)
            self.watch = GLib.unix_fd_add_full(
                GLib.PRIORITY_DEFAULT, self.bell, GLib.IOCondition.IN, self._rung
            )
        icon = icons.name_of(self.app_id)
        names = (self.app_id, self.label, icon)
        words = [one.encode("utf-8", "replace").replace(b"\0", b"") for one in names]
        handle = ctypes.c_uint(0)
        file = self.speaker.kd_speaker_for(*words, self.bell, ctypes.byref(handle))
        if file < 0:
            return {"ok": False, "why": os.strerror(-file), "errno": 0}, None
        self.handles.append(handle.value)
        self.look()
        return {"ok": True, "file": True, "name": self.label, "icon": icon}, file

    def look(self) -> None:
        """Something that counts may have changed."""
        if not self.handles:
            return
        allowed = self.may()
        # Every one is told, whether or not another already hears.
        heard = [self.speaker.kd_speaker_hear(handle, allowed) for handle in self.handles]
        self._tell(any(heard))

    def close(self) -> None:
        for handle in self.handles:
            self.speaker.kd_speaker_end(handle)
        self.handles.clear()
        self._tell(False)
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.bell >= 0:
            os.close(self.bell)
            self.bell = -1

    def _rung(self, *_: object) -> bool:
        os.eventfd_read(self.bell)
        self.look()
        return True

    def _tell(self, hears: bool) -> None:
        if hears != self.hears:
            self.hears = hears
            self.hearing(hears)
