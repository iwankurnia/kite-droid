"""Android's own windows, drawn by its renderer with this computer's graphics chip into our layers
(runtime/native/layers.c). test_app.py has the same windows drawn by the processor."""

import pytest
import test_app
from test_app import DRIVEN, ROOT, inside

pytestmark = [pytest.mark.in_android, pytest.mark.needs_desktop, pytest.mark.needs_gpu]

hello = test_app.hello


def test_windows_look_right(java_in_android, hello, tmp_path):
    environment = java_in_android([DRIVEN, ROOT / "tests/runtime/window/WindowsTest.java"], tmp_path)
    inside(environment, hello, "org.kitedroid.window.WindowsTest", "")


def test_a_list_scrolls_smoothly(java_in_android, hello, tmp_path, capsys):
    environment = java_in_android([DRIVEN, ROOT / "tests/runtime/window/ScrollTest.java"], tmp_path)
    said = inside(environment, hello, "org.kitedroid.window.ScrollTest", "")
    with capsys.disabled():
        print(f" 1080p: {said.splitlines()[0]}")
