"""Tests that need something a computer may not have are skipped there, and the run says why (`-rs`)."""

import importlib.util
import os
import subprocess
import tempfile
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


@pytest.fixture(scope="session")
def android_environment():
    """For tests that start the runtime (`in_android`): our classes and Android-side libraries, built now from
    the sources as they are, and the environment platform/start.sh wants."""
    spec = importlib.util.spec_from_file_location("kd_build_for_android", ROOT / "runtime/java/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    # Under /data: Android's linker refuses a library in /tmp (T57).
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        jar = build.build(Path(folder))
        make = ["make", "--no-print-directory", "-C", str(ROOT / "runtime/native"), f"BUILD={folder}/native"]
        subprocess.run(make, check=True)
        yield {**os.environ, "CLASSPATH": str(jar), "KD_NATIVE": f"{folder}/native"}
