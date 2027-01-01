"""The door's sound: a PipeWire connection an app may play through and see nothing else of (docs/sound.md).

The connection is made by bridge/sound.c, which the door loads: the same library the app's own process
plays through, so the two sides agree on what a connection is.
"""

import ctypes
from pathlib import Path

from .. import icons

WHY_AT_MOST = 256


class Sound:
    """One app's sound: the connection it plays through, made when it asks."""

    def __init__(self, library: Path, app_id: str, label: str) -> None:
        self.library, self.app_id, self.label = library, app_id, label
        self._lib: ctypes.CDLL | None = None

    def _loaded(self) -> ctypes.CDLL:
        if self._lib is None:
            lib = ctypes.CDLL(str(self.library))
            lib.kd_sound_connection.restype = ctypes.c_int
            lib.kd_sound_connection.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            self._lib = lib
        return self._lib

    def connection(self) -> tuple[dict, int | None]:
        """The answer to send, and the connection's descriptor, or why there is none."""
        if not self.library.is_file():
            return {"ok": False, "why": "there is no sound here", "errno": 0}, None
        why = ctypes.create_string_buffer(WHY_AT_MOST)
        icon = icons.name_of(self.app_id)
        fd = self._loaded().kd_sound_connection(
            self.app_id.encode("utf-8"), self.label.encode("utf-8"), icon.encode("utf-8"), why, WHY_AT_MOST
        )
        if fd < 0:
            said = why.value.decode("utf-8", "replace") or "no sound"
            return {"ok": False, "why": said, "errno": 0}, None
        return {"ok": True, "file": True, "name": self.label, "icon": icon}, fd
