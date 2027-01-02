"""Waiting for open files without `select`, which ends with an error for any whose number is 1024 or more."""

import math
import select


def readable(handles: list[int], seconds: float | None = None) -> list[int]:
    """Those of `handles` that have something to read, or whose other end has gone; none after `seconds`."""
    poll = select.poll()
    for handle in handles:
        poll.register(handle, select.POLLIN)
    # Upwards: a wait of less than a millisecond would be none.
    return [handle for handle, _ in poll.poll(None if seconds is None else math.ceil(1000 * seconds))]
