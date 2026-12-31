"""Pictures inside a window: what an app draws by itself, in each of the ways there are, is where the app put
it, moves, and stays there while the window is scrolled and changes its size (tests/apps/surfaces)."""

import itertools
import re
import time

import test_app_window
from desk import SCREEN, Desk, wait_for
from person import Person, Picture
from test_app_window import ROOT, open_app

pytestmark = test_app_window.pytestmark
phone_desk = test_app_window.phone_desk

SURFACES = ROOT / "build/tests/surfaces.apk"
BACKGROUND, OVER, FRAME = (0, 96, 96), (80, 80, 80), (0, 128, 255)
# Of each pane: its colour, and that of the bar that moves in it.
PANES = {
    "canvas": ((224, 32, 32), (96, 0, 0)),
    "chip": ((32, 192, 32), (0, 96, 0)),
    "texture": ((32, 64, 224), (0, 0, 96)),
    "native": ((255, 255, 0), (255, 0, 0)),
}
UNDER, ON_TOP = ((192, 32, 192), (96, 0, 96)), (240, 128, 64)
VIOLET, WHITE = (128, 64, 255), (255, 255, 255)

Box = tuple[int, int, int, int]  # left, top, right, bottom


def box(picture: Picture, *colours: tuple[int, int, int]) -> Box | None:
    """Around all pixels of exactly these colours."""
    row, found = picture.width * 3, []
    for colour in map(bytes, colours):
        for y in range(picture.height):
            line = picture.pixels[y * row : (y + 1) * row]
            left, right = line.find(colour), line.rfind(colour)
            while left % 3 and left >= 0:
                left = line.find(colour, left + 1)
            while right % 3 and right >= 0:
                right = line.rfind(colour, 0, right + 2)
            if left >= 0 and right >= 0:
                found.append((left // 3, y, right // 3 + 1, y + 1))
    if not found:
        return None
    lefts, tops, rights, bottoms = zip(*found, strict=True)
    return min(lefts), min(tops), max(rights), max(bottoms)


def told(desk: Desk) -> dict[str, tuple[int, int, int, int]]:
    """Where the app has put each pane last: left, top, width, height in its window."""
    lines = re.findall(r"pane (\w+): (\d+) (\d+) (\d+) (\d+)", desk.log("app"))
    return {name: tuple(map(int, place)) for name, *place in lines}


def near(one: Box | None, other: Box, by: int = 2) -> bool:
    return one is not None and all(abs(a - b) <= by for a, b in zip(one, other, strict=True))


def wrong(desk: Desk, picture: Picture) -> list[str]:
    """What is not where the app says."""
    places = told(desk)
    whole = box(picture, BACKGROUND)
    if whole is None or "all" not in places:
        return ["the window is not there"]
    found = []
    for name, colours in {"all": [BACKGROUND], "over": [OVER], **PANES}.items():
        left, top, width, height = places[name]
        left, top = left + whole[0], top + whole[1]
        seen = box(picture, *colours)
        if not near(seen, (left, top, left + width, top + height)):
            found.append(f"{name} is at {seen}, not at {(left, top, left + width, top + height)}")
    return found


def wait_until_right(desk: Desk, you: Person, seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while found := wrong(desk, you.picture(2)):
        assert time.monotonic() < deadline, "\n".join(found)
        time.sleep(0.2)


def everything_moves(you: Person) -> None:
    """For two seconds. Two pictures alike are no fault: a busy computer may skip half a second."""
    places: dict[str, list[Box | None]] = {name: [] for name in PANES}
    for _ in range(8):
        picture = you.picture(2)
        for name, (_, bar) in PANES.items():
            places[name].append(box(picture, bar))
        time.sleep(0.25)
    still = {name: seen for name, seen in places.items() if len(set(seen)) < 5}
    assert not still, f"these stand still: {still}"


def column(picture: Picture, x: int, top: int, bottom: int) -> list[tuple[bytes, int]]:
    """The colours down one column, each with how many pixels it goes on."""
    runs: list[tuple[bytes, int]] = []
    for y in range(top, bottom):
        at = (y * picture.width + x) * 3
        colour = picture.pixels[at : at + 3]
        if runs and runs[-1][0] == colour:
            runs[-1] = (colour, runs[-1][1] + 1)
        else:
            runs.append((colour, 1))
    return runs


def test_every_kind_is_where_the_app_put_it(phone_desk):
    you = Person(phone_desk)
    open_app(phone_desk, "org.kitedroid.surfaces", SURFACES, "Surfaces")
    wait_until_right(phone_desk, you, 40)
    everything_moves(you)
    picture = you.picture(2)
    # The bar that the chip draws is in the lower half: nothing is upside down.
    chip, bar = box(picture, *PANES["chip"]), box(picture, PANES["chip"][1])
    assert abs(bar[1] - (chip[1] + chip[3]) / 2) <= 2 and abs(bar[3] - chip[3]) <= 2

    # Scrolled: both surfaces move with the frames that the window draws around them, in every picture, and
    # neither shows outside the pane that scrolls.
    left, top, width, height = told(phone_desk)["scrolling"]
    whole = box(picture, BACKGROUND)
    left, top = left + whole[0], top + whole[1]
    middle, bottom = left + width // 2, top + height
    frame, heights = bytes(FRAME), set()
    for _ in range(40):
        picture = you.picture(2)
        for colours in (UNDER, (ON_TOP,)):
            seen = box(picture, *colours)
            assert seen is None or (seen[1] >= top - 1 and seen[3] <= bottom + 1), f"{seen} is outside"
        seen = box(picture, ON_TOP)
        for x in (middle, (seen[0] + seen[2]) // 2 if seen else middle):
            runs = column(picture, x, top, bottom)
            for (colour, size), (after, _) in itertools.pairwise(runs[1:]):
                if colour == frame and after != bytes(BACKGROUND):
                    # 8 dp of frame, and nothing between it and what is inside.
                    assert abs(size - 16) <= 1, f"a frame of {size} pixels: {runs}"
        seen = box(picture, *UNDER)
        if seen and seen[1] > top + 20 and seen[3] < bottom - 20:
            heights.add(seen[1])
            assert abs(seen[3] - seen[1] - 128) <= 2, f"{seen} is cut off or stretched"
            inside = [colour for colour, _ in column(picture, middle, seen[1] - 1, seen[3] + 1)]
            assert set(inside) <= {frame, *map(bytes, UNDER)}, f"a gap at the edge: {inside}"
    assert len(heights) > 3, "it does not scroll"


def test_they_stay_there_when_the_window_changes_its_size(phone_desk):
    you = Person(phone_desk)
    open_app(phone_desk, "org.kitedroid.surfaces", SURFACES, "Surfaces")
    wait_until_right(phone_desk, you, 40)
    phone_desk.run(["swaymsg", "floating", "enable"])
    for size in ((300, 500), (340, 420), (250, 600), (350, 630)):
        before = told(phone_desk)
        phone_desk.run(["swaymsg", "resize set width {} px height {} px".format(*size)])
        phone_desk.run(["swaymsg", "move position center"])
        wait_for(lambda before=before: told(phone_desk) != before, "the app to hear of its new size")
        wait_until_right(phone_desk, you, 10)
        everything_moves(you)
    phone_desk.run(["swaymsg", "output", SCREEN, "power", "off"])
    time.sleep(2)
    before = steps(phone_desk)
    time.sleep(3)
    # A game that nobody sees: ten pictures a second at most, and it is not stuck.
    assert steps(phone_desk) - before <= 60, "it draws on although nobody sees it"
    phone_desk.run(["swaymsg", "output", SCREEN, "power", "on"])
    wait_until_right(phone_desk, you, 10)
    everything_moves(you)


def steps(desk: Desk) -> int:
    return int((re.findall(r"chip has drawn (\d+)", desk.log("app")) or ["0"])[-1])


def test_an_activity_without_java_draws_its_window(phone_desk):
    you = Person(phone_desk)
    open_app(phone_desk, "org.kitedroid.surfaces", SURFACES, "Surfaces")
    wait_until_right(phone_desk, you, 40)
    left, top, right, bottom = box(you.picture(2), OVER)
    whole = box(you.picture(2), BACKGROUND)
    you.press((left + right) // 4, (top + bottom) // 4, still=False)
    wait_for(
        lambda: near(box(you.picture(2), VIOLET, WHITE), whole), "the native activity to fill the window"
    )
    before = box(you.picture(2), WHITE)
    time.sleep(0.4)
    assert box(you.picture(2), WHITE) != before, "it stands still"
    you.key("Escape", still=False)
    wait_for(lambda: "native activity's window has gone" in phone_desk.log("app"), "it to close")
    wait_until_right(phone_desk, you, 10)
    everything_moves(you)
