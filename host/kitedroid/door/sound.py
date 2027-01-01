"""The door's sound: a socket on which an app asks for streams and gets memory to write them into. What it
writes is played here, by bridge/speaker.c; the app has no connection to PipeWire (docs/sound.md)."""

import ctypes
import os
from pathlib import Path

from .. import icons

# An app's process asks once.
ASKED_AT_MOST = 4


class Sound:
    """One app's sound, for one start of it."""

    def __init__(self, library: Path, app_id: str, label: str) -> None:
        self.library, self.app_id, self.label = library, app_id, label
        self.asked = 0

    def connection(self) -> tuple[dict, int | None]:
        """The answer to send, and the app's end of the socket, or why there is none."""
        self.asked += 1
        if self.asked > ASKED_AT_MOST:
            return {"ok": False, "why": "asked too often", "errno": 0}, None
        icon = icons.name_of(self.app_id)
        try:
            speaker = ctypes.CDLL(str(self.library)).kd_speaker_for
        except OSError:
            # Ours is not there, or the desktop has no PipeWire.
            return {"ok": False, "why": "there is no sound here", "errno": 0}, None
        speaker.argtypes = [ctypes.c_char_p] * 3
        names = (self.app_id, self.label, icon)
        file = speaker(*(one.encode("utf-8", "replace").replace(b"\0", b"") for one in names))
        if file < 0:
            return {"ok": False, "why": os.strerror(-file), "errno": 0}, None
        return {"ok": True, "file": True, "name": self.label, "icon": icon}, file
