"""The door's screen sharing (docs/screen.md): a socket on which one app gets pictures of what the person
picked, until either side stops. The helper takes the pictures, by bridge/view.c; the app has no connection to
PipeWire or to the portal.

Each share is asked about twice, every time: by us, with the app's name (T27), and by the desktop, which
alone says which screen or window.
"""

import ctypes
import os
from collections.abc import Callable
from pathlib import Path

from gi.repository import GLib

from ..portal import Cast, Portal

# Said to the app in the words of Android's consent screen: it was not given.
NOT_GIVEN = "the person did not share the screen"
# So many questions of one app's may end without a share; then it is not asked again until it is started anew.
ASKED_IN_VAIN_AT_MOST = 3

Question = Callable[[Callable[[bool], None]], Callable[[], None]]
Sign = Callable[[Callable[[], None]], Callable[[], None]]


class Screen:
    """One app's share of the screen, one at a time. `may` says whether it may go on now; `question` asks the
    person and `sign` shows that it is shared, with what stops it; both give back what takes them away."""

    def __init__(
        self,
        library: Path,
        app_id: str,
        label: str,
        portal: Portal,
        parent: Callable[[Callable[[str, Callable[[], None]], None]], None],
        may: Callable[[], bool],
        question: Question,
        sign: Sign,
        sharing: Callable[[bool], None] = lambda on: None,
    ) -> None:
        self.library, self.app_id, self.label = library, app_id, label
        self.portal, self.parent, self.may = portal, parent, may
        self.question, self.sign, self.sharing = question, sign, sharing
        self.view: ctypes.CDLL | None = None
        self.bell = -1
        self.watch = 0
        # While a question is open: what to tell the app, and what takes the question away.
        self.reply: Callable[[dict, int | None], None] | None = None
        self.withdraw: Callable[[], None] | None = None
        self.cast: Cast | None = None
        self.in_vain = 0
        self.handle = 0
        self.take_down: Callable[[], None] | None = None

    @property
    def shared(self) -> bool:
        return self.handle != 0

    def start(self, reply: Callable[[dict, int | None], None]) -> None:
        """`reply` later gets the answer for the app, and with a yes the app's end of the socket."""
        if self.reply or self.handle:
            reply({"ok": False, "why": "the screen is shared already"}, None)
            return
        if not self.may():
            # An app that gets no pictures must not be able to put up questions either.
            reply({"ok": False, "why": NOT_GIVEN}, None)
            return
        if self.in_vain >= ASKED_IN_VAIN_AT_MOST:
            reply({"ok": False, "why": "asked too often"}, None)
            return
        if not self.view:
            try:
                self.view = ctypes.CDLL(str(self.library))
            except OSError:
                reply({"ok": False, "why": "the screen cannot be shared here"}, None)
                return
        self.in_vain += 1
        self.reply = reply
        answers: list[bool] = []

        def said(yes: bool) -> None:
            # An answer counts once, and for this request alone: the app may have ended it and made another.
            answers.append(yes)
            if self.reply is reply and len(answers) == 1:
                self._said(yes)

        self.withdraw = self.question(said)

    def show(self) -> bool:
        """Pictures may come from now on: the app has the service that Android wants for it."""
        if not self.handle or not self.may():
            return False
        self.view.kd_view_allow(self.handle, 1)
        return True

    def look(self) -> None:
        """Something that counts may have changed: a share that may not go on ends for good."""
        if (self.handle or self.reply) and not self.may():
            self.stop()

    def unseen(self) -> None:
        """The app's window has closed: a share may go on, a question goes."""
        if self.reply:
            self.stop()

    def stop(self) -> None:
        """Ends the share, or the asking. The app's socket is shut when this returns."""
        withdraw, self.withdraw = self.withdraw, None
        if withdraw:
            withdraw()
        self._refuse("stopped")
        if self.handle:
            handle, self.handle = self.handle, 0
            self.view.kd_view_end(handle)
        if self.cast:
            cast, self.cast = self.cast, None
            cast.close()
        if self.take_down:
            take_down, self.take_down = self.take_down, None
            take_down()
            self.sharing(False)

    def close(self) -> None:
        self.stop()
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.bell >= 0:
            os.close(self.bell)
            self.bell = -1

    def _refuse(self, why: str) -> None:
        reply, self.reply = self.reply, None
        if reply:
            reply({"ok": False, "why": why}, None)

    def _said(self, yes: bool) -> None:
        self.withdraw = None
        if not yes or not self.may():
            self._refuse(NOT_GIVEN)
            return
        asked = self.reply

        def named(handle: str, give_up: Callable[[], None]) -> None:
            if self.reply is not asked:
                give_up()
                return

            def picked(cast: Cast | None, problem: str) -> None:
                give_up()
                self.withdraw = None
                if not cast:
                    self._refuse(problem or NOT_GIVEN)
                else:
                    self._share(cast)

            cancel = self.portal.screen_cast(handle, picked, self.stop)
            if self.reply is asked:
                self.withdraw = lambda: (cancel(), give_up())

        self.parent(named)

    def _share(self, cast: Cast) -> None:
        if not self.may():
            cast.close()
            self._refuse(NOT_GIVEN)
            return
        if self.bell < 0:
            self.bell = os.eventfd(0, os.EFD_CLOEXEC | os.EFD_NONBLOCK)
            self.watch = GLib.unix_fd_add_full(
                GLib.PRIORITY_DEFAULT, self.bell, GLib.IOCondition.IN, self._rung
            )
        handle = ctypes.c_uint(0)
        names = (one.encode("utf-8", "replace").replace(b"\0", b"") for one in (self.app_id, self.label))
        file = self.view.kd_view_screen(
            *names, self.bell, cast.take_pipewire(), cast.node, ctypes.byref(handle)
        )
        if file < 0:
            cast.close()
            self._refuse(os.strerror(-file))
            return
        self.cast, self.handle = cast, handle.value
        self.in_vain = 0
        self.take_down = self.sign(self.stop)
        self.sharing(True)
        reply, self.reply = self.reply, None
        reply({"ok": True, "file": True}, file)

    def _rung(self, *_: object) -> bool:
        os.eventfd_read(self.bell)
        # The node has gone, the portal's connection has hung up or the app has closed its end.
        if self.handle and not self.view.kd_view_there(self.handle):
            self.stop()
        return True
