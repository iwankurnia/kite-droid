"""The runner of the Java tests: a failing test has to fail, and picking nothing is not a pass."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SAMPLE = """package org.kitedroid;
public final class SampleTest {
    public void testRight() {}
    public void testWrong() { assert 1 + 1 == 3 : "sums"; }
}
"""


@unittest.skipUnless(shutil.which("javac"), "javac is in the build container: tools/kd test")
class RunnerTest(unittest.TestCase):
    def ran(self, name: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "SampleTest.java").write_text(SAMPLE)
            command = [sys.executable, str(ROOT / "tools/java_test.py"), name, "--tests", folder]
            done = subprocess.run(command, capture_output=True, text=True, check=False)
        return done.returncode, done.stdout + done.stderr

    def test_a_failure_fails_the_run(self):
        code, said = self.ran("")
        self.assertEqual(code, 1, said)
        self.assertIn("1 passed, 1 failed", said)
        self.assertIn("FAIL SampleTest.testWrong", said)

    def test_a_name_picks_tests(self):
        code, said = self.ran("right")
        self.assertEqual(code, 0, said)
        self.assertIn("1 passed, 0 failed", said)

    def test_a_name_that_picks_nothing(self):
        code, said = self.ran("nothing_of_the_kind")
        self.assertEqual(code, 5, said)


if __name__ == "__main__":
    unittest.main()
