"""Keys and fingers in Android's numbers. Text goes through GTK's input method; this is for the rest."""

from dataclasses import dataclass, field

# GDK's name of a key to Android's KeyEvent code.
CODES = {
    "BackSpace": 67,
    "Delete": 112,
    "KP_Delete": 112,
    "Return": 66,
    "KP_Enter": 160,
    "Tab": 61,
    "ISO_Left_Tab": 61,
    "Left": 21,
    "Right": 22,
    "Up": 19,
    "Down": 20,
    "Home": 122,
    "End": 123,
    "Page_Up": 92,
    "Page_Down": 93,
    "Insert": 124,
    "Menu": 82,
    **{f"F{number}": 130 + number for number in range(1, 13)},
}
SHIFT, ALT, CTRL, META = 0x1, 0x2, 0x1000, 0x10000

# Android's MotionEvent actions.
DOWN, UP, MOVE, CANCEL, POINTER_DOWN, POINTER_UP, HOVER = 0, 1, 2, 3, 5, 6, 7
HOVER_EXIT = 10


def code_of(name: str, meta: int) -> int | None:
    """Android's code for a key that is not text: one of the table, or a letter or digit held with Ctrl,
    Alt or Meta."""
    if name in CODES:
        return CODES[name]
    if meta & (CTRL | ALT | META) and len(name) == 1 and name.isascii():
        if name.isalpha():
            return 29 + ord(name.lower()) - ord("a")
        if name.isdigit():
            return 7 + int(name)
    return None


def hover(x: float, y: float, action: int = HOVER) -> dict:
    """The mouse over the window with no button down."""
    return {
        "ev": "touch",
        "action": action,
        "changed": 0,
        "points": [{"id": 0, "x": x, "y": y, "pressure": 0.0}],
    }


@dataclass
class Fingers:
    """Which fingers are down, to say each change as Android does: all of them, and which one changed."""

    down: dict[object, tuple[int, float, float, float]] = field(default_factory=dict)

    def press(self, finger: object, x: float, y: float, pressure: float = 1.0) -> dict:
        number = min(set(range(len(self.down) + 1)) - {one[0] for one in self.down.values()})
        self.down[finger] = (number, x, y, pressure)
        return self._say(DOWN if len(self.down) == 1 else POINTER_DOWN, finger)

    def move(self, finger: object, x: float, y: float, pressure: float = 1.0) -> dict | None:
        if finger not in self.down:
            return None
        self.down[finger] = (self.down[finger][0], x, y, pressure)
        return self._say(MOVE, finger)

    def lift(self, finger: object, x: float, y: float) -> dict | None:
        if finger not in self.down:
            return None
        number, _, _, pressure = self.down[finger]
        self.down[finger] = (number, x, y, pressure)
        said = self._say(UP if len(self.down) == 1 else POINTER_UP, finger)
        del self.down[finger]
        return said

    def cancel(self) -> dict | None:
        if not self.down:
            return None
        said = self._say(CANCEL, next(iter(self.down)))
        self.down.clear()
        return said

    def _say(self, action: int, finger: object) -> dict:
        order = sorted(self.down, key=lambda one: self.down[one][0])
        points = [
            {"id": number, "x": round(x, 2), "y": round(y, 2), "pressure": pressure}
            for number, x, y, pressure in (self.down[one] for one in order)
        ]
        return {"ev": "touch", "action": action, "changed": order.index(finger), "points": points}
