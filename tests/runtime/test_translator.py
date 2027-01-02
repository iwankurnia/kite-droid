"""An app with ARM64 code only runs through the translator (docs/translator.md)."""

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# Where `tools/kd` shows the package that `tools/kd translator` made.
TRANSLATOR = Path("/data/translator")
pytestmark = [
    pytest.mark.in_android,
    pytest.mark.skipif(
        not (ROOT / "build/arm64/libarm.so").is_file() or not TRANSLATOR.is_dir(),
        reason="the translator is not built (tools/kd translator)",
    ),
]


def package(folder: Path) -> Path:
    spec = importlib.util.spec_from_file_location("build_test_apps", ROOT / "tests/apps/build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.build("arm", folder)


@pytest.fixture(scope="module")
def started(android_environment, tmp_path_factory) -> tuple[int, str, list[str]]:
    folder = tmp_path_factory.mktemp("arm")
    every = folder / "all.log"
    command = [sys.executable, "platform/logd.py", "--level", "W", "--file", str(every), "--"]
    command += [
        "platform/start.sh",
        "org.kitedroid.Main",
        "--app",
        str(package(folder)),
        "--until",
        "application",
    ]
    done = subprocess.run(
        command,
        cwd=ROOT,
        env={**os.environ, **android_environment, "KD_TRANSLATOR": str(TRANSLATOR)},
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    lines = every.read_text(errors="replace").splitlines()
    said = [found[1] for line in lines if (found := re.search(r"\barm\b\s*: (.*)", line))]
    return done.returncode, done.stdout + done.stderr, said


def test_arm64_code_and_java_call_each_other(started):
    code, printed, said = started
    assert said == [
        "processor aarch64",
        "sum 15",
        "mixed 666.0",
        "through Java 42",
        "caught from ARM64",
        "heard ARM64 on arm64-thread",
        "done",
    ], printed
    assert code == 0, printed
