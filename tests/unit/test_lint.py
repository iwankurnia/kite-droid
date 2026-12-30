"""Each rule of `tools/lint.py` fails on a bad file, and leaves alone what it should."""

import contextlib
import importlib.util
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("lint", ROOT / "tools/lint.py")
lint = importlib.util.module_from_spec(spec)
sys.modules["lint"] = lint
spec.loader.exec_module(lint)

# Put together here, so that this file does not break the rule itself.
SOMEBODY = "/ho" + "me/somebody/notes"
LONG = "# " + "x" * 109 + "\n"
PLAN = """# M0
## M0.1 First
Status: open
Needs: -
Model: Sonnet
Proof: -

**Goal** a **Files** b **Done when** c
"""
# A small project that passes every check.
CLEAN = {
    "tools/plan.py": (ROOT / "tools/plan.py").read_text(encoding="utf-8"),
    "ruff.toml": (ROOT / "ruff.toml").read_text(encoding="utf-8"),
    "docs/TRAPS.md": "- **T1 Something.** Text\n",
    "docs/PLAN.md": "[M0](plan/M0-ground.md)\n",
    "docs/plan/M0-ground.md": PLAN,
    "proof/README.md": "",
}


@unittest.skipUnless(
    shutil.which("ruff") and shutil.which("shellcheck"),
    "ruff and shellcheck are in the build container: tools/kd test",
)
class LintTest(unittest.TestCase):
    def lint(self, extra: dict[str, str]) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as folder:
            for name, text in {**CLEAN, **extra}.items():
                path = Path(folder) / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                if text.startswith("#!"):
                    path.chmod(0o755)
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                code = lint.main(Path(folder))
        return code, said.getvalue()

    def test_a_clean_project_passes(self):
        code, said = self.lint({})
        self.assertEqual(code, 0, said)

    def test_each_rule_finds_its_fault(self):
        cases = [
            ("ruff check", "a.py", "import os\n"),
            ("ruff check", "tools/kd", "#!/usr/bin/env python3\nimport os\n"),
            ("ruff format", "a.py", "x = [1,2]\n"),
            ("shellcheck", "a.sh", "#!/bin/sh\necho $1\n"),
            ("shellcheck", "tools/start", "#!/usr/bin/env bash\necho $1\n"),
            ("plan", "docs/plan/M0-ground.md", PLAN.replace("Needs: -", "Needs: M0.9")),
            ("line length", "runtime/a.java", LONG),
            ("home paths", "a.toml", f'path = "{SOMEBODY}"\n'),
            ("home paths", "docs/note.md", f"See {SOMEBODY}\n"),
            ("standalone", "host/a.py", "# Only on KiteOS\n"),
            ("standalone", "bridge/kiteos.c", "int x;\n"),
            ("standalone", "runtime/a.java", "// org.kiteos.Phone\n"),
            ("proof imports", "a.py", "import proof.scripts\n"),
            ("proof imports", "a.py", "from proof import scripts\n\nprint(scripts)\n"),
            ("proof imports", "a.py", "from .. import proof\n\nprint(proof)\n"),
            ("proof imports", "runtime/A.java", "import proof.App;\n"),
            ("proof imports", "bridge/a.c", '#include "../proof/src/ndk.h"\n'),
            ("proof imports", "a.sh", "#!/bin/sh\n. proof/scripts/box.sh\n"),
        ]
        for check, name, text in cases:
            with self.subTest(check, file=name, text=text[:40]):
                code, said = self.lint({name: text})
                self.assertEqual(code, 1, said)
                self.assertIn(f"FAIL {check}", said)

    def test_left_alone(self):
        fine = {
            "proof/a.py": f"import os\n{LONG}# {SOMEBODY}\n",
            "build/a.py": "import os\n",
            "docs/long.md": "x" * 200 + "\n",
            "host/kitedroid/backends/kiteos.py": "# KiteOS\n",
            "tools/a.py": "# KiteOS\n# The proof of it is in proof/\n",
            "docs/mention.md": "No absolute `/home/` path\n",
            "picture.png": "\0" + "x" * 200,
        }
        code, said = self.lint(fine)
        self.assertEqual(code, 0, said)


@unittest.skipUnless(importlib.util.find_spec("pytest"), "pytest is in the build container: tools/kd test")
class MarkerTest(unittest.TestCase):
    def test_a_test_that_lacks_android_is_skipped_and_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            tests = Path(folder) / "tests"
            tests.mkdir()
            shutil.copy(ROOT / "tests/conftest.py", tests)
            (tests / "test_x.py").write_text(
                "import pytest\n\n\n@pytest.mark.needs_android\ndef test_x():\n    raise AssertionError\n"
            )
            command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "--strict-markers", "-rs"]
            done = subprocess.run(
                [*command, "tests"], cwd=folder, capture_output=True, text=True, check=False
            )
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("1 skipped", done.stdout)
        self.assertIn("Android's files are not here", done.stdout)


if __name__ == "__main__":
    unittest.main()
