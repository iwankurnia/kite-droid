"""A thread for one app's file work, so that a folder that hangs holds up this app only and no window."""

import queue
import threading
import traceback
from collections.abc import Callable

from gi.repository import GLib

from .files import AtOnce

# More than this an app cannot have waiting.
WAITING_AT_MOST = 1024


class Worker(AtOnce):
    """Runs jobs one after another in a thread, which starts with the first. What a job gives is handed to
    `done` on the main loop."""

    def __init__(self) -> None:
        self.jobs: queue.Queue = queue.Queue(WAITING_AT_MOST)
        self.thread: threading.Thread | None = None
        self.ended = False

    def __call__(self, job: Callable, done: Callable) -> bool:
        if self.ended:
            return False
        try:
            self.jobs.put_nowait((job, done))
        except queue.Full:
            return False
        if not self.thread:
            # A daemon: a hung network folder must not keep the helper from ending.
            self.thread = threading.Thread(target=self._run, name="files", daemon=True)
            self.thread.start()
        return True

    def end(self) -> None:
        self.ended = True
        try:
            self.jobs.put_nowait(None)
        except queue.Full:
            pass  # it looks at `ended` after each job

    def _run(self) -> None:
        while (given := self.jobs.get()) and not self.ended:
            job, done = given
            try:
                GLib.idle_add(self._hand, done, job())
            except Exception:  # noqa: BLE001 - the next request must still be served
                traceback.print_exc()

    @staticmethod
    def _hand(done: Callable, result: object) -> bool:
        done(result)
        return False
