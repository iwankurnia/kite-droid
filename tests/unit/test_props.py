"""`platform/props.py`: the settings, and the file as bionic reads it."""

import importlib.util
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_props", ROOT / "platform/props.py")
props = importlib.util.module_from_spec(spec)
sys.modules["kd_props"] = props
spec.loader.exec_module(props)

# The numbers below are bionic's (prop_area, prop_trie_node, prop_info), written out again on purpose: a
# reader that borrowed the writer's would agree with any mistake in them.


def word(data: bytes, at: int) -> int:
    return struct.unpack_from("<I", data, at)[0]


def find(content: bytes, key: str) -> str | None:
    """Looks a property up as bionic does."""
    data = content[128:]
    node = 0
    for part in key.encode().split(b"."):
        child = word(data, node + 16)
        while child:
            length = word(data, child)
            name = data[child + 20 : child + 20 + length]
            if name == part:
                break
            child = word(data, child + (8 if (len(part), part) < (length, name) else 12))
        if not child:
            return None
        node = child
    info = word(data, node + 4)
    if not info:
        return None
    serial = word(data, info)
    assert data[info + 4 + 92 :].partition(b"\0")[0] == key.encode(), "the record names another property"
    if serial & (1 << 16):
        offset = word(data, info + 4 + 56)
        assert 0 < offset < len(data), "a long value lies after its record"
        return data[info + offset :].partition(b"\0")[0].decode()
    return data[info + 4 : info + 4 + (serial >> 24)].decode()


# Names that share their beginnings, so that both children and siblings of either side are walked.
SETTINGS = {
    "ro.build.id": "A1",
    "ro.build.type": "userdebug",
    "ro.build": "itself",
    "ro.b": "1",
    "ro.c": "2",
    "ro.abc": "3",
    "persist.sys.locale": "en-GB",
    "debug.empty": "",
    "ro.equals": "a=b c",
}


class AreaTest(unittest.TestCase):
    def test_the_header(self):
        content = props.area(SETTINGS)
        used, serial, magic, version = struct.unpack_from("<4I", content)
        self.assertEqual((serial, magic, version), (0, 0x504F5250, 0xFC6ED0AB))
        self.assertEqual(len(content), 256 * 1024)
        self.assertEqual(content[16:128], bytes(112))
        self.assertEqual(content[128 + used :], bytes(len(content) - 128 - used))

    def test_every_setting_is_found(self):
        content = props.area(SETTINGS)
        for key, value in SETTINGS.items():
            self.assertEqual(find(content, key), value, key)
        for absent in ("ro", "ro.build.i", "ro.build.idx", "persist.sys", "nothing"):
            self.assertIsNone(find(content, absent), absent)

    def test_long_values(self):
        settings = {"ro.short": "s" * 91, "ro.long": "L" * 92, "ro.longer": "M" * 4000, "ro.z": "after"}
        content = props.area(settings)
        for key, value in settings.items():
            self.assertEqual(find(content, key), value, key)

    def test_only_a_read_only_property_may_be_long(self):
        with self.assertRaisesRegex(props.Problem, "only a `ro.` property"):
            props.area({"persist.long": "x" * 92})

    def test_names_that_are_none(self):
        for key in ("", ".a", "a.", "a..b"):
            with self.subTest(key=key), self.assertRaises(props.Problem):
                props.area({key: "1"})

    def test_too_much(self):
        with self.assertRaisesRegex(props.Problem, "more than the file"):
            props.area({"ro.huge": "x" * (256 * 1024)})


OURS = {
    "identity": {key: "kite-droid" for key in ("brand", "device", "manufacturer", "model", "name")},
    "settings": {"ro.zygote": "zygote64", "ro.build.overridden": "ours"},
}


class SettingsTest(unittest.TestCase):
    def test_reading_build_prop(self):
        found = {"ro.kept": "first"}
        text = "# a comment\n\nimport /vendor/build.prop\nro.a=1\nro.b=x=y\nro.kept?=second\nro.c?=3\nodd\n"
        props.read_build_prop(text, found)
        self.assertEqual(found, {"ro.kept": "first", "ro.a": "1", "ro.b": "x=y", "ro.c": "3"})

    def test_who_the_build_says_it_is_is_gone(self):
        build = {
            "ro.product.model": "Some Phone",
            "ro.product.system.brand": "Maker",
            "ro.product.vendor_dlkm.device": "codename",
            "ro.system.build.fingerprint": "Maker/phone/codename:17/X/1:user/release-keys",
            "ro.build.id": "CP4A",
            "ro.build.version.release": "17",
            "ro.build.version.incremental": "42",
            "ro.build.overridden": "theirs",
            "ro.product.locale": "en-US",
        }
        result = props.with_ours(build, OURS)
        fingerprint = "kite-droid/kite-droid/kite-droid:17/CP4A/42:userdebug/test-keys"
        self.assertEqual(result["ro.build.fingerprint"], fingerprint)
        self.assertEqual(result["ro.system.build.fingerprint"], fingerprint)
        for key in ("ro.product.model", "ro.product.system.brand", "ro.product.vendor_dlkm.device"):
            self.assertEqual(result[key], "kite-droid", key)
        self.assertEqual(result["ro.build.overridden"], "ours")
        self.assertEqual(result["ro.product.locale"], "en-US")

    def test_our_own_file_claims_no_other_name(self):
        # No false identity: never a real phone's, never a certified one.
        result = props.with_ours({}, props.tomllib.loads(props.OURS.read_text()))
        for key in ("brand", "device", "manufacturer", "model", "name"):
            self.assertEqual(result[f"ro.product.{key}"], "kite-droid")
        self.assertTrue(result["ro.build.fingerprint"].startswith("kite-droid/kite-droid/kite-droid:"))


class FileTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        (self.folder / "system").mkdir()
        (self.folder / "system/build.prop").write_text("ro.build.id=CP4A\nro.product.model=Phone\n")

    def test_extra_wins(self):
        result = props.properties(self.folder, ["ro.product.model=other", "ro.new=a=b"])
        self.assertEqual((result["ro.product.model"], result["ro.new"]), ("other", "a=b"))
        with self.assertRaisesRegex(props.Problem, "not KEY=VALUE"):
            props.properties(self.folder, ["ro.broken"])

    def test_no_android(self):
        with self.assertRaisesRegex(props.Problem, "kd fetch"):
            props.properties(self.folder / "empty")

    def test_written_so_that_nobody_may_change_it(self):
        path = self.folder / "properties"
        for content in (b"first", b"second"):
            props.write(path, content)
            self.assertEqual(path.read_bytes(), content)
            self.assertEqual(path.stat().st_mode & 0o777, 0o444)


if __name__ == "__main__":
    unittest.main()
