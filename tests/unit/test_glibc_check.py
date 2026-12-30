"""The glibc check, on made-up output of `objdump -T`: this runs on any computer. Real libraries are in
tests/runtime/test_native.py."""

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("glibc_check", ROOT / "tools/glibc_check.py")
glibc_check = importlib.util.module_from_spec(spec)
sys.modules["glibc_check"] = glibc_check
spec.loader.exec_module(glibc_check)


def line(version: str, name: str, where: str = "*UND*") -> str:
    return f"0000000000000000      DF {where}\t0000000000000000 {version} {name}"


class TooNewTest(unittest.TestCase):
    def test_up_to_the_oldest_supported_is_fine(self):
        table = "\n".join(
            [
                "DYNAMIC SYMBOL TABLE:",
                "0000000000000000  w   D  *UND*\t0000000000000000  Base        __gmon_start__",
                line("(GLIBC_2.2.5)", "snprintf"),
                line("(GLIBC_2.34)", "pthread_create"),
                line("(GLIBC_2.36)", "arc4random"),
                line("Base", "kd_hello", ".text"),
            ]
        )
        self.assertEqual(glibc_check.too_new(table), [])

    def test_newer_ones_are_named(self):
        table = "\n".join(
            [
                line("(GLIBC_2.38)", "strlcpy"),
                # Without brackets, as some versions of objdump print it.
                line("GLIBC_2.37", "newer"),
                line("(GLIBC_3.0)", "much_newer"),
                line("(GLIBC_2.36.1)", "a_little_newer"),
                # A variable copied into the program is not marked as undefined, and still comes from glibc.
                "0000000000004040 g    DO .bss\t0000000000000008 (GLIBC_2.39) copied",
                # With the visibility printed before the name.
                line("(GLIBC_2.40) .protected", "seen"),
                line("(GLIBC_PRIVATE)", "__libc_secret"),
            ]
        )
        self.assertEqual(
            glibc_check.too_new(table),
            [
                ("strlcpy", "GLIBC_2.38"),
                ("newer", "GLIBC_2.37"),
                ("much_newer", "GLIBC_3.0"),
                ("a_little_newer", "GLIBC_2.36.1"),
                ("copied", "GLIBC_2.39"),
                ("seen", "GLIBC_2.40"),
                ("__libc_secret", "GLIBC_PRIVATE"),
            ],
        )


class MainTest(unittest.TestCase):
    def check(self, words: list[str], table: str = "") -> tuple[int, str]:
        said = io.StringIO()
        with (
            mock.patch.object(glibc_check, "symbols", lambda file: table),
            contextlib.redirect_stdout(said),
            contextlib.redirect_stderr(said),
        ):
            code = glibc_check.main(words)
        return code, said.getvalue()

    def test_a_newer_symbol_fails_the_check(self):
        code, said = self.check(["a.so"], line("(GLIBC_2.38)", "strlcpy"))
        self.assertEqual(code, 1)
        self.assertIn("a.so: strlcpy needs GLIBC_2.38, newer than GLIBC_2.36", said)

    def test_nothing_to_check_is_not_a_pass(self):
        code, said = self.check([])
        self.assertEqual(code, 2)
        self.assertIn("nothing was checked", said)

    def test_a_file_that_cannot_be_read_is_not_a_pass(self):
        def symbols(file):
            raise OSError("`objdump -T` failed: no such file")

        said = io.StringIO()
        with mock.patch.object(glibc_check, "symbols", symbols), contextlib.redirect_stderr(said):
            self.assertEqual(glibc_check.main(["gone.so"]), 2)
        self.assertIn("no such file", said.getvalue())


if __name__ == "__main__":
    unittest.main()
