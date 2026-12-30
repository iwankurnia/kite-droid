"""The plan's checker finds each kind of mistake. Run: python3 -m unittest discover -s tests/unit"""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("plan", ROOT / "tools/plan.py")
plan = importlib.util.module_from_spec(spec)
sys.modules["plan"] = plan
spec.loader.exec_module(plan)

GOOD = """# M0
## M0.1 First
Status: open
Needs: -
Model: Sonnet
Proof: -

**Goal** a **Files** b **Watch out** T1 **Done when** c

## M0.2 Second
Status: open
Needs: M0.1
Model: Opus
Proof: App.java

**Goal** a **Files** b **Done when** c
"""


class PlanTest(unittest.TestCase):
    def look(self, text: str) -> tuple[dict, list[str]]:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "docs/plan").mkdir(parents=True)
            (root / "proof/src").mkdir(parents=True)
            (root / "proof/src/App.java").touch()
            (root / "proof/README.md").touch()
            (root / "docs/TRAPS.md").write_text("- **T1 Something.** Text\n")
            (root / "docs/PLAN.md").write_text("[M0](plan/M0-ground.md)\n")
            (root / "docs/plan/M0-ground.md").write_text(text)
            steps = plan.read(root)
            return steps, plan.check(steps, root)

    def test_good_plan(self):
        steps, wrong = self.look(GOOD)
        self.assertEqual(wrong, [])
        self.assertEqual([s.name for s in plan.ready(steps)], ["M0.1"])

    def test_done_opens_the_next(self):
        steps, _ = self.look(GOOD.replace("Status: open", "Status: done", 1))
        self.assertEqual([s.name for s in plan.ready(steps)], ["M0.2"])

    def test_mistakes(self):
        cases = {
            "needs M0.9": ("Needs: M0.1", "Needs: M0.9"),
            "wait for each other": ("Needs: -", "Needs: M0.2"),
            "unknown status": ("Status: open", "Status: maybe"),
            "unknown model": ("Model: Opus", "Model: any"),
            "no 'Done when'": ("**Done when** c\n\n## M0.2", "\n\n## M0.2"),
            "trap T7": ("T1", "T7"),
            "Gone.java": ("App.java", "Gone.java"),
            "leads nowhere": ("# M0\n", "# M0\n[x](gone.md)\n"),
        }
        for expected, (old, new) in cases.items():
            with self.subTest(expected):
                _, wrong = self.look(GOOD.replace(old, new, 1))
                self.assertTrue(any(expected in w for w in wrong), wrong)

    def test_the_real_plan(self):
        self.assertEqual(plan.check(plan.read()), [])


if __name__ == "__main__":
    unittest.main()
