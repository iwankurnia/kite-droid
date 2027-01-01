"""Tells the rules (life_rules.py) the time and what happens, and has what follows carried out."""

import traceback
from collections import deque
from collections.abc import Callable

from gi.repository import GLib

from .life_rules import Change, Power, Rules


def _now() -> int:
    # Stands still while the computer sleeps, as the rules expect.
    return GLib.get_monotonic_time() // 1000


class Keeper:
    """Tells the rules (life_rules.py) what happens to the apps and has `carry` do what follows, in the
    order given. One timer for all apps, and none while nothing is due."""

    def __init__(self, carry: Callable[[Change], None], power: Power = Power.MAINS) -> None:
        self.rules = Rules(_now(), power=power)
        self.carry = carry
        self.timer = 0
        self.changes: deque[Change] = deque()
        self.carrying = False

    def tell(self, event: str, *words: object) -> None:
        """`event` is the name of a method of `Rules`, `words` what it takes before the time."""
        self._take(getattr(self.rules, event)(*words, _now()))

    def _take(self, outcome) -> None:
        self.close()
        if outcome.again is not None:
            self.timer = GLib.timeout_add(max(1, outcome.again - _now()), self._due)
        self.changes.extend(outcome.changes)
        # What carrying out leads to is told at once, and carried out after what came before it.
        if self.carrying:
            return
        self.carrying = True
        try:
            while self.changes:
                try:
                    self.carry(self.changes.popleft())
                except Exception:  # noqa: BLE001
                    # A fault with one app must not hold up the others.
                    traceback.print_exc()
        finally:
            self.carrying = False

    def _due(self) -> bool:
        self.timer = 0
        self.tell("tick")
        return False

    def close(self) -> None:
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
