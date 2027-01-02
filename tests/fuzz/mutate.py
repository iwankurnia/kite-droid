"""Damages sound input: bytes, and the values of a JSON object."""

import random
from copy import deepcopy

NUMBERS = (0, 1, -1, 2, 15, 16, 17, 255, 256, 2**15, 2**16, 2**31 - 1, 2**31, 2**32, 2**63 - 1, 2**63, 2**64)
TEXTS = (
    "",
    " ",
    "\0",
    "\n",
    "\ud800",
    "\u202e",
    "..",
    "../x",
    "/",
    "*/*",
    "%",
    "file://[",
    "a" * 300,
    "é" * 5000,
)
OTHERS = (None, True, False, 1.0, 1e400, [], {}, [[]], [{}], {"": ""}, [None] * 70, 10**400)


def damaged(source: random.Random, data: bytes) -> bytes:
    """One to eight changes. Numbers of two to eight bytes get values from the edges: lengths are such."""
    out = bytearray(data)
    for _ in range(source.randint(1, 8)):
        at = source.randint(0, len(out))
        what = source.randrange(7)
        if what == 0 and at < len(out):
            out[at] ^= 1 << source.randrange(8)
        elif what == 1:
            del out[at:]
        elif what == 2:
            del out[at : at + source.randint(1, 64)]
        elif what == 3:
            out[at:at] = source.randbytes(source.randint(1, 64))
        elif what == 4:
            length = source.choice((2, 4, 8))
            number = source.choice(NUMBERS) % (1 << 8 * length)
            out[at : at + length] = number.to_bytes(length, source.choice(("big", "little")))
        elif what == 5:
            begin = source.randint(0, len(out))
            out[at:at] = out[begin : begin + source.randint(1, 256)]
        elif at < len(out):
            out[at] = source.randrange(256)
    return bytes(out)


def value(source: random.Random) -> object:
    # A copy: the lists among them are changed in their turn.
    return deepcopy(source.choice(source.choice((NUMBERS, TEXTS, OTHERS))))


def _places(about: object) -> list[tuple[dict | list, object]]:
    """Every place in an object where a value stands."""
    found = []
    keys = about.keys() if isinstance(about, dict) else range(len(about)) if isinstance(about, list) else ()
    for key in keys:
        found.append((about, key))
        found += _places(about[key])
    return found


def changed(source: random.Random, about: dict, times: int = 3) -> dict:
    """Up to `times` values of a copy are others, gone, or come twice."""

    def copy(one: object) -> object:
        if isinstance(one, dict):
            return {key: copy(each) for key, each in one.items()}
        return [copy(each) for each in one] if isinstance(one, list) else one

    about = copy(about)
    for _ in range(source.randint(0, times)):
        if not (places := _places(about)):
            break
        holder, key = source.choice(places)
        what = source.randrange(6)
        if what == 0:
            del holder[key]
        elif what == 1 and isinstance(holder[key], list):
            holder[key] = holder[key] * source.choice((2, 3, 70))
        elif what == 2 and type(holder[key]) is int:
            holder[key] += source.choice((-1, 1, 16, -holder[key]))
        else:
            holder[key] = value(source)
    return about
