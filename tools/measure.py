#!/usr/bin/env python3
"""What one process costs: its memory now, and its processor time and wake-ups over a while. Prints JSON.

    tools/measure.py PID [--seconds 5]

"own" is memory no other process shares; PSS counts a shared page in parts. A wake-up is counted each time
one of the threads had gone to sleep of its own accord. Threads that end during the measurement take their
wake-ups with them; their processor time is still counted.
"""

import argparse
import collections
import json
import os
import re
import sys
import time
from pathlib import Path

# The first pattern that matches a mapping's name gives its group.
GROUPS = [
    (r"\.(jar|apk|zip)$", "app code files (jar/apk)"),
    (r"\.so|linker64|app_process", "native libraries"),
    (r"\.(art|oat|vdex|odex)\]?$", "preloaded image"),
    (r"\.(ttf|ttc|otf)$", "fonts"),
    (r"dalvik-(main|large|non|zygote)", "Java heap"),
    (r"jit", "JIT"),
    (r"scudo|^\[heap\]$|malloc", "native heap"),
    (r"dalvik", "runtime bookkeeping"),
    (r"^$", "unnamed"),
]
FIELDS = ("Rss", "Pss", "Private_Clean", "Private_Dirty", "Swap")
MAPPING = re.compile(r"^[0-9a-f]+-[0-9a-f]+ ")


def group(name: str) -> str:
    for pattern, title in GROUPS:
        if re.search(pattern, name):
            return title
    # Numbers differ from run to run, so that the same thing keeps one name.
    return "other: " + re.sub(r"\d+", "#", name)[-34:]


def megabytes(kilobytes: dict[str, int]) -> dict[str, float]:
    own = kilobytes.get("Private_Clean", 0) + kilobytes.get("Private_Dirty", 0)
    values = {
        "pss": kilobytes.get("Pss", 0),
        "own": own,
        "own_dirty": kilobytes.get("Private_Dirty", 0),
        "rss": kilobytes.get("Rss", 0),
        "swap": kilobytes.get("Swap", 0),
    }
    return {name: round(value / 1024, 1) for name, value in values.items()}


def memory(smaps: str) -> tuple[dict[str, float], dict[str, dict[str, float]]]:
    """Totals and groups, in MB, from the text of /proc/PID/smaps. The largest group comes first."""
    total: collections.Counter = collections.Counter()
    groups: collections.defaultdict = collections.defaultdict(collections.Counter)
    name = ""
    for line in smaps.splitlines():
        if MAPPING.match(line):
            # Address, rights, offset, device, file number and then the name, which may hold spaces.
            words = line.split(None, 5)
            name = words[5].strip() if len(words) > 5 else ""
            continue
        key, _, value = line.partition(":")
        if key in FIELDS:
            kilobytes = int(value.split()[0])
            total[key] += kilobytes
            groups[group(name)][key] += kilobytes
    largest_first = sorted(groups.items(), key=lambda item: -item[1]["Pss"])
    return megabytes(total), {title: megabytes(values) for title, values in largest_first}


def processor_ticks(pid: int) -> int:
    # What follows "pid (name)": the 12th and 13th fields are the time in the program and in the kernel.
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return int(fields[11]) + int(fields[12])


def sleeps(pid: int) -> dict[str, int]:
    """For each thread, how often it has gone to sleep of its own accord."""
    counts = {}
    for thread in Path(f"/proc/{pid}/task").iterdir():
        try:
            status = (thread / "status").read_text()
        except (FileNotFoundError, ProcessLookupError):
            continue  # ended while we were looking
        counts[thread.name] = int(re.search(r"^voluntary_ctxt_switches:\s+(\d+)", status, re.MULTILINE)[1])
    return counts


def measure(pid: int, seconds: float) -> dict:
    total, groups = memory(Path(f"/proc/{pid}/smaps").read_text())
    ticks, before, start = processor_ticks(pid), sleeps(pid), time.monotonic()
    time.sleep(seconds)
    elapsed, after = time.monotonic() - start, sleeps(pid)
    used = (processor_ticks(pid) - ticks) / os.sysconf("SC_CLK_TCK")
    wakeups = sum(count - before.get(thread, 0) for thread, count in after.items())
    return {
        "pid": pid,
        "memory_mb": total,
        "groups_mb": groups,
        "threads": len(after),
        "seconds": round(elapsed, 2),
        "cpu_seconds": round(used, 2),
        "cpu_percent_of_one_core": round(100 * used / elapsed, 1) if elapsed else 0.0,
        "wakeups": wakeups,
        "wakeups_per_second": round(wakeups / elapsed, 1) if elapsed else 0.0,
    }


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="measure.py", description="What one process costs, as JSON.")
    parser.add_argument("pid", type=int)
    parser.add_argument("--seconds", type=float, default=5, help="how long to count for (default 5)")
    arguments = parser.parse_args(words)
    try:
        result = measure(arguments.pid, arguments.seconds)
    except (FileNotFoundError, ProcessLookupError):
        print(f"measure.py: there is no process {arguments.pid}, or it ended.", file=sys.stderr)
        return 1
    except PermissionError:
        print(f"measure.py: process {arguments.pid} may not be looked into by this user.", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
