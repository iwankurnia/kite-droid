"""The binder stand-in, asked by hand and by Android's own libraries (tests/runtime/native/binder_test.c)."""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "cache/android"
APEX = ANDROID / "apex"
LIBRARIES = [
    APEX / "com.android.runtime/lib64/bionic",
    ANDROID / "system/lib64",
    APEX / "com.android.art/lib64",
]

spec = importlib.util.spec_from_file_location("measure", ROOT / "tools/measure.py")
measure = importlib.util.module_from_spec(spec)
sys.modules["measure"] = measure
spec.loader.exec_module(measure)


class WithTheProgram(unittest.TestCase):
    # Inside Android its linker loads libraries only from the places Android allows; /data is one.
    place = None

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory(dir=cls.place)
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.library = cls.folder / "libkd_binder.so"
        cls.program = cls.folder / "test/binder_test"
        make = ["make", "-C", ROOT / "runtime/native", f"BUILD={cls.folder}", cls.library, cls.program]
        done = subprocess.run(make, capture_output=True, text=True, check=False)
        if done.returncode:
            raise AssertionError(done.stdout + done.stderr)

    def start(self, *words: object, preload: bool = True) -> subprocess.Popen:
        """The test program, started by Android's own linker."""
        environment = {"LD_LIBRARY_PATH": ":".join(map(str, LIBRARIES))}
        if preload:
            environment["LD_PRELOAD"] = str(self.library)
        command = [APEX / "com.android.runtime/bin/linker64", self.program, *words]
        return subprocess.Popen(
            [str(word) for word in command], env=environment, stdout=subprocess.PIPE, text=True
        )

    def passes(self, *words: object) -> str:
        process = self.start(*words)
        said, _ = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0, said)
        return said


@pytest.mark.needs_android
@unittest.skipUnless(shutil.which("gcc"), "the compiler is in the build container: tools/kd test")
class DriverTest(WithTheProgram):
    def test_the_driver_opens_under_each_of_its_names(self):
        self.passes("driver")

    def test_what_is_not_the_driver_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            self.passes("others", folder)

    def test_calls_are_answered_and_faults_refused(self):
        self.passes("calls")

    def test_without_it_androids_library_ends_the_process(self):
        """So the others pass because of the stand-in, and not by themselves."""
        process = self.start("idle", preload=False)
        process.communicate(timeout=10)
        self.assertLess(process.returncode, 0)

    def test_waiting_threads_cost_nothing(self):
        process = self.start("idle")
        try:
            while (line := process.stdout.readline()) and line != "waiting\n":
                pass
            self.assertEqual(line, "waiting\n")
            self.settle(process.pid)
            cost = measure.measure(process.pid, 2)
        finally:
            process.kill()
            process.wait()
            process.stdout.close()
        # The main one, ours, and those of Android's pool.
        self.assertGreaterEqual(cost["threads"], 3)
        self.assertEqual((cost["wakeups"], cost["cpu_seconds"]), (0, 0))

    def settle(self, pid: int) -> None:
        """Until every thread sleeps, for at most two seconds."""
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            stats = [
                Path(f"/proc/{pid}/task/{task}/stat").read_text() for task in os.listdir(f"/proc/{pid}/task")
            ]
            if len(stats) >= 3 and all(text.rsplit(")", 1)[1].split()[0] == "S" for text in stats):
                return
            time.sleep(0.02)


@pytest.mark.in_android
class MissingServiceTest(WithTheProgram):
    """Inside Android: its library waits, for ever, for the setting `servicemanager.ready` before it goes to
    the driver, and platform/props.py is what makes that setting."""

    place = "/data"

    def test_androids_library_is_told_at_once_that_a_service_is_missing(self):
        # The quickest of three: a wait would be in each, a busy computer is not.
        runs = [
            [int(number) for number in re.findall(r"took (\d+) us", self.passes("service"))] for _ in range(3)
        ]
        self.assertEqual([len(one) for one in runs], [2, 2, 2])
        took = min(runs, key=max)
        # The plan's limit is 5 ms. The first call also sets up Android's library.
        self.assertLess(max(took), 5000, took)


if __name__ == "__main__":
    unittest.main()
