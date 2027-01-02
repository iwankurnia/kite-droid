"""Runs a fuzz target for a time, and says which case failed.

    python3 tests/fuzz/fuzzing.py TARGET [--seconds 3600] [--seed 1] [--case 1234]

Every case has a random source of its own, made from the seed and the case's number: a failure names both, and
`--case` runs that one again. Only `paths` depends on time too, as two processes race there.

No target leaves files waiting in a socket: Linux counts those for the person, not for the container (T243).
"""

import argparse
import contextlib
import os
import random
import resource
import signal
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "host"), str(Path(__file__).resolve().parent)]

SEED = 1
# A case takes well under a millisecond. Longer than this is a loop that the input decides the length of.
SLOWEST = 5
# More than this on top of the start's is memory that the input decides the size of.
MEMORY_MORE = 256 * 1024 * 1024
LOOK_EVERY = 200


class Failed(Exception):
    """What a target says when something got through."""


@dataclass
class Target:
    """`case` gets a random source, and raises for anything but what it expects of the code."""

    case: Callable[[random.Random], None]
    # At the end: did the cases reach what they were made for?
    finish: Callable[[], None] = lambda: None


def open_files() -> int:
    return len(os.listdir("/proc/self/fd"))


def _memory() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024


@contextlib.contextmanager
def _no_longer_than(seconds: float) -> Iterator[None]:
    def late(*_: object) -> None:
        raise Failed(f"took longer than {seconds} s")

    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def run(name: str, target: Target, seconds: float, seed: int = SEED, only: int | None = None) -> int:
    """Gives back how many cases there were."""
    print(f"fuzz {name}: seed {seed}, {seconds:g} s", flush=True)
    number = only or 0
    # The first case opens what stays open.
    files = memory = None
    end = time.monotonic() + seconds
    while True:
        try:
            with _no_longer_than(SLOWEST):
                target.case(random.Random(f"{seed}/{number}"))
            if files is None:
                files, memory = open_files(), _memory()
            elif number % LOOK_EVERY == 0:
                if open_files() > files:
                    raise Failed(f"{open_files() - files} files stayed open in the last {LOOK_EVERY} cases")
                if _memory() > memory + MEMORY_MORE:
                    raise Failed(
                        f"took {(_memory() - memory) >> 20} MiB more, in the last {LOOK_EVERY} cases"
                    )
        except Exception as error:
            raise AssertionError(
                f"{name}, case {number}: {type(error).__name__}: {error}\n"
                f"again with: python3 tests/fuzz/fuzzing.py {name} --seed {seed} --case {number}"
            ) from error
        number += 1
        if only is not None or time.monotonic() >= end:
            break
    if only is None:
        target.finish()
    print(f"fuzz {name}: {number} cases, nothing found", flush=True)
    return number


def main() -> None:
    import targets

    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=targets.ALL)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--case", type=int)
    asked = parser.parse_args()
    with targets.ALL[asked.target]() as target:
        run(asked.target, target, asked.seconds, asked.seed, asked.case)


if __name__ == "__main__":
    main()
