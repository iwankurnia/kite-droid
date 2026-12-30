"""`platform/prepare.py`: where its work lands, and that it is all of it or nothing.

That what it makes really starts Android is `tests/runtime/test_start.py`."""

import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_prepare", ROOT / "platform/prepare.py")
prepare = importlib.util.module_from_spec(spec)
sys.modules["kd_prepare"] = prepare
spec.loader.exec_module(prepare)


class PrepareTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "platform").mkdir()
        for name in prepare.SOURCES:
            shutil.copy(ROOT / "platform" / name, self.root / "platform" / name)
        self.manifest({"system/build.prop": "aa"})

    def manifest(self, files: dict[str, str], source: str = "one") -> None:
        path = self.root / "cache/android/manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"source": source, "files": files}))

    def quietly(self) -> tuple[Path, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            return prepare.prepare(self.root), said.getvalue()

    def test_the_folder_follows_what_it_is_made_from(self):
        first = prepare.folder(self.root)
        self.assertEqual(first.parent, self.root / "cache/prepared")
        self.manifest({"system/build.prop": "aa"}, source="unpacked from elsewhere")
        self.assertEqual(prepare.folder(self.root), first)
        self.manifest({"system/build.prop": "bb"})
        other_android = prepare.folder(self.root)
        self.assertNotEqual(other_android, first)
        (self.root / "platform/props.toml").write_text("[identity]\n")
        self.assertNotIn(prepare.folder(self.root), (first, other_android))

    def test_no_android(self):
        (self.root / "cache/android/manifest.json").unlink()
        with self.assertRaisesRegex(prepare.Problem, "kd fetch"):
            prepare.folder(self.root)

    def test_made_once(self):
        def make(into: Path, root: Path) -> None:
            (into / "boot/x86_64").mkdir(parents=True)
            (into / "boot/x86_64/boot.art").write_bytes(b"image")

        with mock.patch.object(prepare, "make", make):
            target, said = self.quietly()
        self.assertEqual((target / "boot/x86_64/boot.art").read_bytes(), b"image")
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        self.assertIn("prepare: boot image", said)
        with mock.patch.object(prepare, "make", mock.Mock(side_effect=AssertionError("made again"))):
            self.assertEqual(self.quietly(), (target, ""))

    def test_nothing_half_made_stays(self):
        def make(into: Path, root: Path) -> None:
            (into / "boot").mkdir()
            raise prepare.Problem("the compiler failed")

        with mock.patch.object(prepare, "make", make), self.assertRaises(prepare.Problem):
            prepare.prepare(self.root)
        self.assertEqual(list((self.root / "cache/prepared").iterdir()), [])

    def test_the_image_is_for_the_collector_the_apps_run_with(self):
        command = prepare.boot_image_command(["/system/framework/framework.jar"], Path("/out"))
        self.assertIn("-Xgc:CC", command)
        self.assertIn("--base=0x70000000", command)
        self.assertEqual(sum(word.startswith("--profile-file=") for word in command), 2)


if __name__ == "__main__":
    unittest.main()
