"""The build against Android 17's classes, and the list of what our classes need from Android."""

import contextlib
import importlib.util
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


build = load("kd_build", "runtime/java/build.py")
api_check = load("api_check", "tools/api_check.py")

# A small "Android" of our own, to see how each kind of reference is listed.
FAKE = {
    "android/fake/Base.java": """package android.fake;
public class Base {
    public static int count;
    public void start() {}
    public static String[] names(Base[] all) { return new String[0]; }
}
""",
    "android/fake/Listener.java": """package android.fake;
public interface Listener {
    int KIND = Integer.parseInt("1");
    default void listen(long when) {}
}
""",
    "javax/microedition/Gl.java": """package javax.microedition;
public class Gl {}
""",
    "org/kitedroid/Child.java": """package org.kitedroid;
public class Child extends android.fake.Base {
    public void go() {
        start();
        count++;
        android.fake.Base.names(new android.fake.Base[0]);
    }
}
""",
    "org/kitedroid/Grandchild.java": """package org.kitedroid;
public class Grandchild extends Child {
    public void again() {
        go();
        start();
        hashCode();
    }
}
""",
    "org/kitedroid/Hears.java": """package org.kitedroid;
public class Hears implements android.fake.Listener {
    public void now(javax.microedition.Gl gl) {
        listen(KIND + toString().length() + hashCode());
        Runnable later = () -> listen(0);
    }
}
""",
}


def javac(sources: list[Path], into: Path, classpath: Path | None = None) -> None:
    command = ["javac", "--release", "17", "-d", str(into)]
    if classpath:
        command += ["-classpath", str(classpath)]
    subprocess.run([*command, *map(str, sources)], check=True)


@unittest.skipUnless(shutil.which("javac"), "javac is in the build container: tools/kd test")
class ReferencesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        for name, text in FAKE.items():
            path = cls.folder / "src" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        javac(sorted((cls.folder / "src").rglob("*.java")), cls.folder / "classes")
        files = sorted((cls.folder / "classes/org").rglob("*.class"))
        cls.lines = api_check.references([api_check.parse(path.read_bytes()) for path in files])

    def test_exactly_what_is_androids(self):
        self.assertEqual(
            self.lines,
            [
                "android/fake/Base",
                "android/fake/Base.<init>:()V",
                "android/fake/Base.count:I",
                "android/fake/Base.names:([Landroid/fake/Base;)[Ljava/lang/String;",
                "android/fake/Base.start:()V",
                "android/fake/Listener",
                "android/fake/Listener.KIND:I",
                "android/fake/Listener.listen:(J)V",
                "javax/microedition/Gl",
            ],
        )

    def test_not_a_class_file(self):
        for data in (b"PK\x03\x04", b"\xca\xfe\xba\xbe\x00\x00"):
            with self.subTest(data=data), self.assertRaises(ValueError):
                api_check.parse(data)


@pytest.mark.needs_android
class AndroidTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        with contextlib.redirect_stdout(io.StringIO()):
            cls.jar = build.build(cls.folder)
            options = ["--classes", str(cls.folder / "classes"), "--into", str(cls.api_list())]
            assert api_check.main(options) == 0
        javac([ROOT / "tests/runtime/ApiCheck.java"], cls.folder / "check", cls.folder / "classes")

    @classmethod
    def api_list(cls) -> Path:
        return cls.folder / "api.txt"

    def test_the_jar_holds_dex(self):
        with zipfile.ZipFile(self.jar) as archive:
            self.assertEqual(archive.namelist(), ["classes.dex"])
            self.assertEqual(archive.read("classes.dex")[:4], b"dex\n")

    def test_the_list_names_what_main_uses(self):
        lines = self.api_list().read_text().splitlines()
        for expected in (
            "android/app/ActivityThread",
            "android/app/ActivityThread.currentActivityThread:()Landroid/app/ActivityThread;",
            "android/os/Build$VERSION.RELEASE:Ljava/lang/String;",
            "android/os/ServiceManager",
        ):
            self.assertIn(expected, lines)

    def check(self, lines: list[str]) -> subprocess.CompletedProcess:
        """ApiCheck on the computer's Java, against the classes jar we compile with."""
        listed = self.folder / "asked.txt"
        listed.write_text("".join(f"{line}\n" for line in lines))
        classpath = f"{self.folder / 'check'}:{self.folder / 'classes'}:{build.ANDROID}"
        ours = str(self.folder / "classes.txt")
        command = ["java", "-classpath", classpath, "org.kitedroid.ApiCheck", str(listed), ours]
        return subprocess.run(command, capture_output=True, text=True, check=False)

    def test_the_checker_finds_what_is_there(self):
        lines = self.api_list().read_text().splitlines()
        lines += [
            # A private field, a constructor, a nested class, and a method declared by a superclass.
            "android/app/ActivityThread.sMainThreadHandler:Landroid/os/Handler;",
            'android/os/Binder."<init>":()V',
            "android/os/ServiceManager",
            "android/app/Activity.getPackageName:()Ljava/lang/String;",
        ]
        done = self.check(lines)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"{len(lines)} there, 0 missing", done.stdout)

    def test_every_class_of_ours_is_listed(self):
        compiled = self.folder / "classes"
        expected = sorted(
            str(path.relative_to(compiled))[: -len(".class")] for path in compiled.rglob("*.class")
        )
        self.assertIn("org/kitedroid/Hidden$Field", expected)
        self.assertEqual((self.folder / "classes.txt").read_text().splitlines(), expected)

    def test_the_checker_reports_what_is_not_there(self):
        lines = [
            "android/os/NoSuchClass",
            "android/os/ServiceManager.noSuchMethod:()V",
            "android/os/Build$VERSION.RELEASE:I",
            "android/app/ActivityThread.currentActivityThread:()V",
            'android/os/Binder."<init>":(I)V',
        ]
        done = self.check(lines)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for line in lines:
            self.assertIn(f"missing: {line}", done.stdout)


@unittest.skip("waits for M1.2: the runtime does not start yet")
class InsideAndroidTest(unittest.TestCase):
    def test_every_reference_is_there(self):
        """Run ApiCheck as dex inside the running Android, with build/api.txt and build/classes.txt."""


if __name__ == "__main__":
    unittest.main()
