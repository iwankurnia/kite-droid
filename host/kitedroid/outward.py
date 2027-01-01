"""What one app has the desktop do: open an address or a file, share something, or show its settings. The
app's word is never enough: the person must have pressed something in the app's window in the last five
seconds, and one press opens one thing."""

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .door import opening
from .messages import OutwardRequest

PRESS_SECONDS = 5


@dataclass(frozen=True)
class Shared:
    """What an app gave to be shared: text, and copies of files with their types."""

    text: str
    subject: str
    files: tuple[tuple[Path, str], ...]


class Outward:
    def __init__(
        self,
        copies: opening.Copies,
        run: Callable,
        desktop,
        share: Callable[[Shared], bool],
        clock: Callable[[], float] = time.monotonic,
        settings: Callable[[], bool] = lambda: False,
    ) -> None:
        """`run` does a job in the app's own thread (door/worker.py). `desktop` opens addresses and files
        (backends/base.py). `share` shows the share window, or says that one is open already. `settings` shows
        this app's settings window, where it has one."""
        self.copies, self.run, self.desktop, self.share, self.clock = copies, run, desktop, share, clock
        self.settings = settings
        self.pressed_at: float | None = None

    def pressed(self) -> None:
        self.pressed_at = self.clock()

    def forget_press(self) -> None:
        """The window is closed: nothing more is opened for what was pressed in it."""
        self.pressed_at = None

    def _spend(self) -> bool:
        pressed, self.pressed_at = self.pressed_at, None
        return pressed is not None and self.clock() - pressed <= PRESS_SECONDS

    def take(self, request: OutwardRequest, reply: Callable[[dict], None]) -> None:
        """Takes over the request's files."""

        def answer(why: str = "") -> None:
            reply({"id": request.id, "ok": not why, **({"why": why} if why else {})})

        if not self._spend():
            request.close()
            answer("the person has not just pressed anything")
        elif request.do == "open-settings":
            request.close()
            answer("" if self.settings() else "this app has no settings window")
        elif request.do == "open-uri":
            request.close()
            if uri := opening.address(request.uri):
                self.desktop.open_uri(uri)
                answer()
            else:
                answer("such an address is not opened")
        else:
            self._copy(request, answer)

    def _copy(self, request: OutwardRequest, answer: Callable[..., None]) -> None:
        handles, request.files = request.files, ()

        def job() -> object:
            try:
                return tuple(
                    (self.copies.take(handle, name, mime), mime)
                    for handle, (name, mime) in zip(handles, request.named, strict=True)
                )
            except opening.Refused as error:
                return str(error)
            except OSError:
                return "the file could not be copied"
            finally:
                for handle in handles:
                    os.close(handle)

        def done(result: object) -> None:
            if isinstance(result, str):
                answer(result)
            elif request.do == "open-file":
                self.desktop.open_file(result[0][0])
                answer()
            else:
                shared = Shared(request.text, request.subject, result)
                answer("" if self.share(shared) else "something is being shared already")

        if not self.run(job, done):
            for handle in handles:
                os.close(handle)
            answer("busy")
