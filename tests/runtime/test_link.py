"""The link from Android to the desktop's side, with a test at the desktop's end. In a process of its own:
it needs the main looper, which the other Java tests set up for themselves."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.in_android


def test_the_link_to_the_desktop(java_in_android, tmp_path):
    environment = java_in_android([ROOT / "tests/runtime/link/LinkTest.java"], tmp_path)
    command = [sys.executable, "platform/logd.py", "--level", "E", "--", "platform/start.sh"]
    done = subprocess.run(
        [*command, "org.kitedroid.Runner", "", "org.kitedroid.link.LinkTest"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout + done.stderr[-6000:]
