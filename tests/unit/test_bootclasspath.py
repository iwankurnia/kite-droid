"""`platform/bootclasspath.py` on lists of our own, and on Android's where it is unpacked."""

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_bootclasspath", ROOT / "platform/bootclasspath.py")
bootclasspath = importlib.util.module_from_spec(spec)
sys.modules["kd_bootclasspath"] = bootclasspath
spec.loader.exec_module(bootclasspath)

BOOT, DEX2OAT, SYSTEM_SERVER = 1, 3, 2
LIST = "etc/classpaths/bootclasspath.pb"


def varint(value: int) -> bytes:
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    return bytes(out + bytes([value]))


def field(number: int, value: int | str | bytes) -> bytes:
    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    data = value.encode() if isinstance(value, str) else value
    return varint(number << 3 | 2) + varint(len(data)) + data


def jar(path: str, classpath: int = BOOT, min_sdk: str = "", max_sdk: str = "") -> bytes:
    body = field(1, path) + field(2, classpath)
    body += field(3, min_sdk) if min_sdk else b""
    body += field(4, max_sdk) if max_sdk else b""
    return field(1, body)


class ReadingTest(unittest.TestCase):
    def test_every_field(self):
        # A path longer than 127 bytes needs a length of two bytes; a field of a later version is passed over.
        path = f"/apex/com.android.x/javalib/{'long' * 40}.jar"
        data = jar(path, DEX2OAT, "31", "36") + field(9, "something new") + field(10, 300)
        found = bootclasspath.read_list(data)
        self.assertEqual(found, [bootclasspath.Jar(path, DEX2OAT, "31", "36")])

    def test_cut_lists(self):
        whole = jar("/system/framework/framework.jar")
        for data in (whole[:-1], whole[:3], b"\x08", b"\x0d\x00"):
            with self.subTest(data=data), self.assertRaises(bootclasspath.Problem):
                bootclasspath.read_list(data)

    def test_the_sdk(self):
        wanted = bootclasspath.wanted
        self.assertTrue(wanted(bootclasspath.Jar(), 37))
        self.assertTrue(wanted(bootclasspath.Jar(min_sdk="37", max_sdk="37"), 37))
        for other in (
            bootclasspath.Jar(min_sdk="38"),
            bootclasspath.Jar(max_sdk="36"),
            bootclasspath.Jar(min_sdk="CinnamonBun"),
        ):
            self.assertFalse(wanted(other, 37), other)


class JoiningTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.android = Path(folder.name)

    def listed(self, where: str, *entries: bytes) -> None:
        path = self.android / where / LIST
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"".join(entries))

    def file(self, jar_path: str) -> str:
        path = self.android / jar_path.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        return jar_path

    def usual(self) -> None:
        core = self.file("/apex/com.android.art/javalib/core.jar")
        framework = self.file("/system/framework/framework.jar")
        self.listed("apex/com.android.art", jar(core), jar(core, DEX2OAT))
        self.listed("system", jar(framework), jar(framework, DEX2OAT))

    def test_the_order(self):
        self.usual()
        for module in ("com.android.media", "com.android.media.swcodec", "com.android.adservices"):
            path = self.file(f"/apex/{module}/javalib/{module}.jar")
            self.listed(f"apex/{module}", jar(path))
        boot, image = bootclasspath.classpaths(self.android, 37)
        self.assertEqual(
            [Path(path).name for path in boot],
            # Whole paths are compared, so `media.swcodec/` comes before `media/`, as with glob(3).
            [
                "core.jar",
                "framework.jar",
                "com.android.adservices.jar",
                "com.android.media.swcodec.jar",
                "com.android.media.jar",
            ],
        )
        self.assertEqual([Path(path).name for path in image], ["core.jar", "framework.jar"])

    def test_left_out_and_named_twice(self):
        self.usual()
        new = self.file("/apex/com.android.x/javalib/new.jar")
        self.listed(
            "apex/com.android.x",
            jar("/apex/com.android.x/javalib/later.jar", min_sdk="38"),
            jar(new),
            jar(new),
        )
        boot, _ = bootclasspath.classpaths(self.android, 37)
        self.assertEqual(boot.count(new), 1)
        self.assertNotIn("later", " ".join(boot))

    def test_what_is_refused(self):
        theirs = self.file("/system/framework/framework.jar")
        for entry, said in (
            (jar(theirs), "not its own"),
            (jar("/apex/com.android.x/javalib/gone.jar"), "not there"),
            (jar("/apex/com.android.x/javalib/x.jar", SYSTEM_SERVER), "does not belong"),
        ):
            with self.subTest(said=said):
                self.usual()
                self.listed("apex/com.android.x", entry)
                with self.assertRaisesRegex(bootclasspath.Problem, said):
                    bootclasspath.classpaths(self.android, 37)

    def test_no_android(self):
        with self.assertRaisesRegex(bootclasspath.Problem, "kd fetch"):
            bootclasspath.classpaths(self.android, 37)


@pytest.mark.needs_android
class AndroidsListsTest(unittest.TestCase):
    def test_the_image_is_the_start_of_the_class_path(self):
        boot, image = bootclasspath.classpaths(ROOT / "cache/android", 37)
        self.assertTrue(boot[0].endswith("/core-oj.jar"), boot[0])
        self.assertEqual(image, boot[: len(image)])
        self.assertIn("/system/framework/framework.jar", image)
        self.assertGreater(len(boot), len(image))


if __name__ == "__main__":
    unittest.main()
