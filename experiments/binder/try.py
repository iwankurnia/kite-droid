#!/usr/bin/env python3
"""Runs the experiment of M11.1 in a container: `try.py broker` asks the broker as a hostile app would,
`try.py android` lets two Android processes call each other, `try.py numbers` measures."""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def kd():
    loader = importlib.machinery.SourceFileLoader("kd", str(ROOT / "tools/kd"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("kd", loader))
    sys.modules["kd"] = module
    loader.exec_module(module)
    return module


def main(words: list[str]) -> int:
    here = "experiments/binder"
    if words[:1] == ["broker"]:
        pytest = ["python3", "-m", "pytest", "-p", "no:cacheprovider", "-q", "-s"]
        return kd().in_container([*pytest, f"{here}/test_broker.py", f"{here}/test_policy.py", *words[1:]])
    return kd().in_container(
        ["python3", "platform/logd.py", "--level", "W", "--", "python3", f"{here}/two.py", *words],
        kind="android",
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
