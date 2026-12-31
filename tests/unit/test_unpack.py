"""`platform/unpack.py` on a tiny Android of our own: one module in ext4, one compressed and in erofs."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_unpack", ROOT / "platform/unpack.py")
unpack = importlib.util.module_from_spec(spec)
sys.modules["kd_unpack"] = unpack
spec.loader.exec_module(unpack)

TOOLS = ("mkfs.erofs", "fsck.erofs", "mke2fs", "debugfs")


def zipped(path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)


@unittest.skipUnless(
    all(shutil.which(tool) for tool in TOOLS), "the image tools are in the build container: tools/kd test"
)
class UnpackTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.target = self.folder / "android"

    def tree(self, name: str, files: dict[str, str]) -> Path:
        root = self.folder / name
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        return root

    def image(self, name: str, kind: str, tree: Path) -> Path:
        image = self.folder / name
        if kind == "erofs":
            command = ["mkfs.erofs", "--quiet", str(image), str(tree)]
        else:
            command = ["mke2fs", "-q", "-t", "ext4", "-d", str(tree), str(image), "4M"]
        subprocess.run(command, check=True, capture_output=True)
        return image

    def system(self, packages: dict[str, dict[str, bytes]]) -> Path:
        """A system image holding these module packages, a private file and a link."""
        tree = self.tree("system-tree", {"system/build.prop": "ro.x=1\n", "system/bin/sh": "shell\n"})
        (tree / "system/build.prop").chmod(0o600)
        (tree / "system/vendor").symlink_to("/vendor")
        (tree / "system/apex").mkdir()
        for name, entries in packages.items():
            zipped(tree / "system/apex" / name, entries)
        return self.image("system.img", "erofs", tree)

    def module(self, name: str, kind: str) -> bytes:
        tree = self.tree(f"{name}-tree", {"lib64/lib.so": f"library of {name}\n"})
        return self.image(f"{name}.payload", kind, tree).read_bytes()

    def good(self) -> Path:
        inner = self.folder / "inner.apex"
        zipped(inner, {"apex_payload.img": self.module("com.android.two", "erofs")})
        return self.system(
            {
                "com.android.one.apex": {"apex_payload.img": self.module("com.android.one", "ext4")},
                "com.android.two.capex": {"original_apex": inner.read_bytes()},
            }
        )

    def product(self) -> Path:
        """A product image with the web view and an app that is not to be taken; made once in a test."""
        image = self.folder / "product.img"
        if not image.exists():
            tree = self.tree("product-tree", {"app/webview/webview.apk": "web\n", "app/other/o.apk": "no\n"})
            self.image("product.img", "erofs", tree)
        return image

    def unpack(self, image: Path) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        words = ["--image", str(image), "--product", str(self.product()), "--into", str(self.target)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = unpack.main(words)
        return code, out.getvalue() + err.getvalue()

    def test_system_modules_list_and_manifest(self):
        code, said = self.unpack(self.good())
        self.assertEqual(code, 0, said)
        self.assertEqual(sorted(os.listdir(self.target)), ["apex", "manifest.json", "product", "system"])
        # Of the product image, the web view and nothing else.
        self.assertEqual(os.listdir(self.target / "product/app"), ["webview"])
        self.assertEqual(
            sorted(os.listdir(self.target / "apex")),
            ["apex-info-list.xml", "com.android.one", "com.android.two"],
        )
        for name in ("com.android.one", "com.android.two"):
            library = self.target / "apex" / name / "lib64/lib.so"
            self.assertEqual(library.read_text(), f"library of {name}\n")
        listed = (self.target / "apex/apex-info-list.xml").read_text()
        self.assertIn('moduleName="com.android.two" modulePath="/system/apex/com.android.two.capex"', listed)

        files = json.loads((self.target / "manifest.json").read_text())["files"]
        digest = hashlib.sha256(b"shell\n").hexdigest()
        self.assertEqual(files["system/bin/sh"], {"size": 6, "sha256": digest})
        self.assertEqual(files["system/vendor"], {"link": "/vendor"})
        self.assertIn("apex/com.android.one/lib64/lib.so", files)
        self.assertNotIn("manifest.json", files)
        # Strict rights stay, and the file is the caller's (Android starts without settings otherwise).
        status = (self.target / "system/build.prop").stat()
        self.assertEqual((status.st_mode & 0o777, status.st_uid), (0o600, os.getuid()))

    def test_done_once(self):
        image = self.good()
        self.unpack(image)
        (self.target / "mark").write_text("still here")
        self.assertIn("unpacked already", self.unpack(image)[1])
        self.assertTrue((self.target / "mark").exists())
        os.utime(image, ns=(0, 0))
        self.assertEqual(self.unpack(image)[0], 0)
        self.assertFalse((self.target / "mark").exists())

    def test_an_entry_that_leaves_the_folder_is_refused(self):
        for entry in ("../x", "a/../../x", "/x"):
            with self.subTest(entry):
                payload = self.module("com.android.one", "ext4")
                image = self.system({"bad.apex": {"apex_payload.img": payload, entry: b"out"}})
                code, said = self.unpack(image)
                self.assertEqual(code, 1)
                self.assertIn(f"refused, the entry '{entry}' leaves its folder", said)
                self.assertFalse((self.folder / "x").exists())
                shutil.rmtree(self.folder / "system-tree")
                image.unlink()

    def test_a_broken_run_leaves_nothing_half_done(self):
        self.unpack(self.good())
        before = (self.target / "manifest.json").read_text()
        shutil.rmtree(self.folder / "system-tree")
        (self.folder / "system.img").unlink()
        broken = self.system({"bad.apex": {"apex_payload.img": b"junk" * 1000}})
        code, said = self.unpack(broken)
        self.assertEqual(code, 1)
        self.assertIn("neither an erofs nor an ext4 image", said)
        self.assertEqual((self.target / "manifest.json").read_text(), before)
        self.assertEqual([p.name for p in self.folder.glob("android*")], ["android"])

    def test_debugfs_failing_is_noticed(self):
        image = self.folder / "torn.img"
        image.write_bytes(bytes(1080) + b"\x53\xef" + bytes(100))
        with self.assertRaisesRegex(unpack.Problem, "did not unpack"):
            unpack.extract_image(image, self.folder / "out")


if __name__ == "__main__":
    unittest.main()
