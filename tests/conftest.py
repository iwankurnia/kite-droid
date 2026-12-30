"""Tests that need something a computer may not have are skipped there, and the run says why (`-rs`)."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# Marker: what must exist, and what to say when it does not.
NEEDS = {
    "needs_android": (ROOT / "cache/android/system", "Android's files are not here: tools/kd fetch"),
    # `kd test` gives these a container of their own, with Android in it.
    "in_android": (Path("/system/bin/app_process64"), "not inside Android: tools/kd fetch, tools/kd test"),
    "needs_gpu": (Path("/dev/dri/renderD128"), "no graphics render node here"),
}


def pytest_configure(config):
    for name, (path, _) in NEEDS.items():
        config.addinivalue_line("markers", f"{name}: skipped where {path.name} is missing")


def pytest_collection_modifyitems(items):
    for item in items:
        for name, (path, reason) in NEEDS.items():
            if item.get_closest_marker(name) and not path.exists():
                item.add_marker(pytest.mark.skip(reason=reason))
