"""The build against Android 17's classes, the list of what our classes need from Android, and the Java tests
that need Android (tests/runtime/java)."""

import contextlib
import importlib.util
import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from dataclasses import dataclass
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


def javac(sources: list[Path], into: Path, classpath: Path | str | None = None) -> None:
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


# A class of the check's own with one handle for a private field and one for what is nowhere: it shows that
# handles are counted, and that Android's limits on hidden members are not in our way. With its limits
# switched on (`-Xhidden-api-policy:enabled`) the private field is refused too; as start.sh starts the
# runtime, they are off, and no option is needed.
PROBE = """package org.kitedroid;

import android.app.ActivityThread;
import android.os.Handler;

public final class HiddenProbe {
    private static final Hidden.Field<ActivityThread, Handler> PRIVATE =
            Hidden.field(ActivityThread.class, "sMainThreadHandler");
    private static final Hidden.Field<ActivityThread, Object> NOWHERE =
            Hidden.field(ActivityThread.class, "noSuchField");
}
"""


@dataclass
class Checker:
    """ApiCheck as dex, to be run inside Android beside our classes."""

    environment: dict[str, str]
    folder: Path

    def run(self, classes: list[str]) -> subprocess.CompletedProcess:
        listed = self.folder / "asked.txt"
        listed.write_text("".join(f"{name}\n" for name in classes))
        command = [sys.executable, "platform/logd.py", "--level", "F", "--", "platform/start.sh"]
        command += ["org.kitedroid.ApiCheck", str(self.folder / "api.txt"), str(listed)]
        return subprocess.run(
            command,
            cwd=ROOT,
            env=self.environment,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )


@pytest.fixture(scope="module")
def checker(android_environment, tmp_path_factory) -> Checker:
    folder = tmp_path_factory.mktemp("check")
    ours = Path(android_environment["CLASSPATH"])
    classes = ours.parent / "classes"
    options = ["--classes", str(classes), "--into", str(folder / "api.txt")]
    assert api_check.main(options) == 0
    probe = folder / "HiddenProbe.java"
    probe.write_text(PROBE)
    javac([ROOT / "tests/runtime/ApiCheck.java", probe], folder / "classes", f"{classes}:{build.ANDROID}")
    build.dex(folder / "classes", folder / "check.jar")
    with_check = {**android_environment, "CLASSPATH": f"{folder / 'check.jar'}:{ours}"}
    return Checker(with_check, folder)


@pytest.mark.in_android
def test_every_reference_is_there_in_the_running_android(checker):
    done = checker.run((checker.folder / "classes.txt").read_text().splitlines())
    assert done.returncode == 0, done.stdout + done.stderr
    asked = len((checker.folder / "api.txt").read_text().splitlines())
    assert f"{asked} there, 0 missing" in done.stdout
    assert " 0 problems" in done.stdout


@pytest.mark.in_android
def test_hidden_handles_are_counted_in_the_running_android(checker):
    classes = (checker.folder / "classes.txt").read_text().splitlines()
    # Only our own class is added: the probe's two handles are all it brings.
    before = checker.run(classes).stdout
    count = int(re.search(r"(\d+) hidden members asked for", before)[1])
    done = checker.run([*classes, "org/kitedroid/HiddenProbe"])
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"{count + 2} hidden members asked for, 1 problems" in done.stdout, done.stdout
    missing = [line for line in done.stdout.splitlines() if line.startswith("missing: ")]
    assert len(missing) == 1 and "noSuchField" in missing[0], done.stdout


@pytest.fixture(scope="module")
def java_tests(android_environment, tmp_path_factory) -> dict[str, str]:
    """tests/runtime/java and the runner of tests/unit/java as dex, beside our classes."""
    folder = tmp_path_factory.mktemp("java")
    ours = Path(android_environment["CLASSPATH"])
    classes = ours.parent / "classes"
    sources = [*sorted((ROOT / "tests/runtime/java").glob("*.java")), ROOT / "tests/unit/java/Runner.java"]
    javac(sources, folder / "classes", f"{classes}:{build.ANDROID}")
    # As build.dex, but with `assert` left in: without the option D8 drops every one.
    d8 = ["java", "-classpath", str(build.R8), "com.android.tools.r8.D8", "--force-enable-assertions"]
    d8 += ["--min-api", build.MIN_API, "--lib", str(build.ANDROID), "--classpath", str(classes)]
    d8 += ["--output", str(folder / "tests.jar")]
    subprocess.run([*d8, *map(str, sorted((folder / "classes").rglob("*.class")))], check=True)
    return {**android_environment, "CLASSPATH": f"{folder / 'tests.jar'}:{ours}"}


def run_java_tests(environment: dict[str, str], only: str = "") -> subprocess.CompletedProcess:
    names = sorted(path.stem for path in (ROOT / "tests/runtime/java").glob("*Test.java"))
    command = [sys.executable, "platform/logd.py", "--level", "E", "--", "platform/start.sh"]
    command += ["org.kitedroid.Runner", only, *(f"org.kitedroid.services.{name}" for name in names)]
    return subprocess.run(
        command,
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=120,
        check=False,
    )


@pytest.mark.in_android
def test_the_java_tests_pass_inside_android(java_tests):
    done = run_java_tests(java_tests)
    assert done.returncode == 0, done.stdout + done.stderr[-6000:]


@pytest.mark.in_android
def test_unanswered_calls_are_printed_on_request(java_tests):
    only = "ServicesTest.testServicesWithoutAHandler"
    silent = run_java_tests(java_tests, only)
    asked = run_java_tests({**java_tests, "KD_CALLS": "1"}, only)
    assert silent.returncode == asked.returncode == 0, asked.stdout + asked.stderr
    assert "unanswered calls:" not in silent.stdout
    assert re.search(r" \d+  IClipboard\.hasPrimaryClip\n", asked.stdout), asked.stdout


if __name__ == "__main__":
    unittest.main()
