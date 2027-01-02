"""Tests that need something a computer may not have are skipped there, and the run says why (`-rs`)."""

import importlib.util
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

# Text recognition starts a thread for every processor, and on a busy computer they wait for each other:
# half a second became more than thirty. One thread reads the same text.
os.environ["OMP_THREAD_LIMIT"] = "1"

ROOT = Path(__file__).resolve().parent.parent
# Marker: what must exist, and what to say when it does not.
NEEDS = {
    "needs_android": (ROOT / "cache/android/system", "Android's files are not here: tools/kd fetch"),
    # `kd test` gives these a container of their own, with Android in it.
    "in_android": (Path("/system/bin/app_process64"), "not inside Android: tools/kd fetch, tools/kd test"),
    "needs_desktop": (Path("/host/kd_host"), "this computer's own Mesa was not found: hostlibs.py says why"),
    "needs_gpu": (Path("/dev/dri/renderD128"), "no graphics render node here"),
}


def pytest_configure(config):
    for name, (path, _) in NEEDS.items():
        config.addinivalue_line("markers", f"{name}: skipped where {path.name} is missing")
    # tools/kd runs these after everything else.
    config.addinivalue_line("markers", "quiet: measures milliseconds, so nothing else may run beside it")


def pytest_collection_modifyitems(items):
    for item in items:
        for name, (path, reason) in NEEDS.items():
            if item.get_closest_marker(name) and not path.exists():
                item.add_marker(pytest.mark.skip(reason=reason))


def our_build():
    """runtime/java/build.py, which compiles our classes and makes dex of them."""
    spec = importlib.util.spec_from_file_location("kd_build_for_android", ROOT / "runtime/java/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return build


@pytest.fixture(scope="session")
def android_environment():
    """For tests that start the runtime (`in_android`): our classes and Android-side libraries, built now from
    the sources as they are, and the environment platform/start.sh wants."""
    build = our_build()
    # Under /data: Android's linker refuses a library in /tmp (T57).
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        jar = build.build(Path(folder))
        make = ["make", "--no-print-directory", "-C", str(ROOT / "runtime/native"), f"BUILD={folder}/native"]
        subprocess.run(make, check=True)
        # As under `kd run`, where they cannot be written: System.load refuses a library that can.
        for library in Path(folder, "native").glob("*.so"):
            library.chmod(0o555)
        yield {**os.environ, "CLASSPATH": str(jar), "KD_NATIVE": f"{folder}/native"}


@pytest.fixture(scope="session")
def java_in_android(android_environment):
    """Turns Java tests into dex that runs inside Android beside our classes:
    `java_in_android(sources, folder)` gives the environment that runs them, with tests/unit/java's runner."""
    build = our_build()
    ours = Path(android_environment["CLASSPATH"])
    classes = ours.parent / "classes"

    def compiled(sources: list[Path], folder: Path) -> dict[str, str]:
        sources = [*sources, ROOT / "tests/unit/java/Runner.java"]
        javac = ["javac", "--release", "17", "-d", str(folder / "classes")]
        javac += ["-classpath", f"{classes}:{build.ANDROID}", *map(str, sources)]
        subprocess.run(javac, check=True)
        # As build.dex, but with `assert` left in: without the option D8 drops every one (T60).
        d8 = ["java", "-classpath", str(build.R8), "com.android.tools.r8.D8", "--force-enable-assertions"]
        d8 += ["--min-api", build.MIN_API, "--lib", str(build.ANDROID), "--classpath", str(classes)]
        d8 += ["--output", str(folder / "tests.jar")]
        subprocess.run([*d8, *map(str, sorted((folder / "classes").rglob("*.class")))], check=True)
        build.seal(folder / "tests.jar")
        return {**android_environment, "CLASSPATH": f"{folder / 'tests.jar'}:{ours}"}

    return compiled
