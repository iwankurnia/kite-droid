"""The desktop, as one app's part of kite-droid sees it. One back end is made for each app.

Only choosing files is asked for so far; the rest is named here so that it is added in one place.
"""

import abc
from collections.abc import Callable
from pathlib import Path

from ..door.files import Pick

# Calls `then` with the app window's name for the desktop ("wayland:..." or "x11:...", "" where there is
# none) and with what gives that name up again.
Parent = Callable[[Callable[[str, Callable[[], None]], None]], None]


class Backend(abc.ABC):
    @abc.abstractmethod
    def choose_files(self, question: Pick, done: Callable[..., None]) -> Callable[[], None]:
        """Shows the desktop's file window. Later, on the main loop, `done(paths)` gets each chosen path with
        whether it may be written, an empty list where the person cancelled; `done(None, why)` where no window
        could be shown. Gives back what takes the window away again."""

    @abc.abstractmethod
    def open_uri(self, uri: str) -> None:
        """Has the desktop open a checked address."""

    @abc.abstractmethod
    def open_file(self, path: Path) -> None:
        """Has the desktop open a copy of ours, asking the person which program."""

    @abc.abstractmethod
    def compose_email(self, subject: str, body: str, files: list[Path]) -> None:
        """Opens a new message in the person's mail program."""

    def ask_permission(self, what: str, done: Callable[[bool], None]) -> Callable[[], None]:
        """Asks the person whether the app may use the camera or the microphone (M6)."""
        raise NotImplementedError

    def share_screen(self, done: Callable[..., None]) -> Callable[[], None]:
        """Asks which screen or window to share with the app, and gives the stream (M6)."""
        raise NotImplementedError

    def notify(self, notification: dict) -> None:
        """Shows one of the app's notifications (M7)."""
        raise NotImplementedError

    def stay_awake(self, why: str) -> Callable[[], None]:
        """Keeps the computer awake until what it gives back is called (M7)."""
        raise NotImplementedError

    def close(self) -> None:
        """Takes away all that is open; the app has ended."""
