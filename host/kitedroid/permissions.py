"""What the person is asked before an app gets one of their folders, and what is remembered of the answer.

The question is a window of the helper's own: no request of the app's can answer it. One is on the screen at
a time, whatever the number of apps. A yes or a no is kept in the app's settings and not asked again; a
window closed without either is not asked again until the app is started anew.
"""

import os
from collections import deque
from collections.abc import Callable
from pathlib import Path

from . import settings
from .door import media

# The kinds that Android has a question for; documents and downloads are switched by `kite-droid settings`.
ASKED_FOR = tuple(name for name, kind in media.KINDS.items() if kind.permission)
YES, NO, OTHER, UNANSWERED = "yes", "no", "other", ""

# `ask(kind, done)` shows the question, and `done(word)` gets one of the four. `choose(kind, done)` shows the
# desktop's folder window, and `done(path)` gets the folder, or None. Each gives back what takes it away.
Ask = Callable[[str, Callable[[str], None]], Callable[[], None]]
Choose = Callable[[str, Callable[[str | None], None]], Callable[[], None]]

# The apps with a question, the first of which has its own on the screen.
_queue: deque["Permissions"] = deque()
# How many requests of one app may wait; further ones are answered "no" at once, so that they cost nothing.
WAITING_AT_MOST = 8


def question(label: str, folder: str, asked: tuple[str, ...] | None) -> tuple[str, str]:
    """The question's headline and what stands below it. An app that asks for all files gets the folder for
    writing too (media.shared), and then the question says so."""
    writes = media.ALL_FILES in (asked or ())
    may = "see and change" if writes else "see"
    more = "be able to change and delete what is in it" if writes else "not be able to change anything in it"
    below = (
        f"{label} is an Android app. It will see everything in the folder, also where pictures were taken, "
        f"and will {more}, until you take this back."
    )
    return f"Let {label} {may} your {folder} folder?", below


class Permissions:
    """One app's questions. `asked` is its manifest (None: a test's own app, which asks for everything);
    `given` is told of each folder the person has just said yes to."""

    def __init__(
        self,
        file: Path,
        asked: tuple[str, ...] | None,
        ask: Ask,
        choose: Choose,
        off_limits: Callable[[str, bool], bool],
        given: Callable[[str], None],
    ) -> None:
        self.file, self.asked = file, asked
        self.ask, self.choose, self.off_limits, self.given = ask, choose, off_limits, given
        self.requests: deque[tuple[tuple[str, ...], Callable[[list[str]], None]]] = deque()
        self.dismissed: set[str] = set()
        self.withdraw: Callable[[], None] | None = None

    def request(self, kinds: tuple[str, ...], done: Callable[[list[str]], None]) -> None:
        """`done` later gets Android's names of those of `kinds` that the person allows."""
        if len(self.requests) >= WAITING_AT_MOST:
            done([])
            return
        self.requests.append((kinds, done))
        if self not in _queue:
            _queue.append(self)
            if _queue[0] is self:
                self._next()

    def close(self) -> None:
        """Takes the question away; nothing is kept of it."""
        self.requests.clear()
        withdraw, self.withdraw = self.withdraw, None
        if withdraw:
            withdraw()
        if self in _queue:
            first = _queue[0] is self
            _queue.remove(self)
            if first and _queue:
                _queue[0]._next()

    def _wanted(self, name: str) -> bool:
        """Does the app's manifest give it a reason to have this folder?"""
        needed = {media.KINDS[name].permission, media.STORAGE, media.ALL_FILES}
        return self.asked is None or bool(needed & set(self.asked))

    def _next(self) -> None:
        while self.requests:
            kinds, done = self.requests[0]
            for name in kinds:
                undecided = settings.decided(self.file, name) is None
                if undecided and name not in self.dismissed and self._wanted(name):
                    self._show(name)
                    return
            self.requests.popleft()
            done(
                [
                    media.KINDS[name].androids
                    for name in kinds
                    if self._wanted(name) and settings.decided(self.file, name)
                ]
            )
        _queue.popleft()
        if _queue:
            _queue[0]._next()

    def _show(self, name: str) -> None:
        def answered(word: str) -> None:
            self.withdraw = None
            if word == OTHER:
                self.withdraw = self.choose(name, chosen)
                return
            if word == UNANSWERED:
                self.dismissed.add(name)
            else:
                settings.decide(self.file, name, word == YES)
                if word == YES:
                    self.given(name)
            self._next()

        def chosen(path: str | None) -> None:
            self.withdraw = None
            if path is not None:
                path = os.path.realpath(path)
            # Nothing chosen, or a folder that no app gets: the question again.
            if path is None or not os.path.isdir(path) or self.off_limits(path, True):
                self._show(name)
                return
            settings.decide(self.file, name, True, path)
            self.given(name)
            self._next()

        self.withdraw = self.ask(name, answered)
