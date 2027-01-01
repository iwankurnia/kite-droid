"""Android's native methods replaced by ours, from the table made at build time (docs/redirect.md)."""

import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.in_android

ANSWERS = """package org.kitedroid.nativecalls;

/** Answers for android.media.PublicFormatUtils's native methods, as a test. */
public final class FormatAnswers {
    static int calls;

    public static int nativeGetHalFormat(Object self, int format) {
        calls++;
        return 100 + format;
    }

    public static int nativeGetHalDataspace(Object self, int format) {
        calls++;
        return 200 + format;
    }
}
"""

TEST = """package org.kitedroid.nativecalls;

import java.lang.reflect.Method;

/** Calls Android's own native methods after Replace.install: ours answer, and the rest answer nothing. */
public final class RedirectTest {
    private static int call(Class<?> target, String name, Class<?>[] types, Object... args) throws Exception {
        Method method = target.getDeclaredMethod(name, types);
        method.setAccessible(true);
        return (Integer) method.invoke(null, args);
    }

    public static void main(String[] args) throws Exception {
        Class<?> target = Class.forName("android.media.PublicFormatUtils");
        Replace.install(target);
        int before = FormatAnswers.calls;
        int format = call(target, "nativeGetHalFormat", new Class<?>[] {int.class}, 5);
        int dataspace = call(target, "nativeGetHalDataspace", new Class<?>[] {int.class}, 6);
        int publicFormat = call(target, "nativeGetPublicFormat", new Class<?>[] {int.class, int.class}, 7, 8);
        if (format != 105) {
            throw new AssertionError("format " + format);
        }
        if (dataspace != 206) {
            throw new AssertionError("dataspace " + dataspace);
        }
        if (publicFormat != 0) {
            throw new AssertionError("public format " + publicFormat);
        }
        if (FormatAnswers.calls != before + 2) {
            throw new AssertionError("our methods were not called: " + FormatAnswers.calls + " of " + before);
        }
        System.out.println("native calls ok");
        System.exit(0);
    }
}
"""


def test_native_calls(java_in_android, tmp_path):
    with tempfile.TemporaryDirectory(dir="/data") as scratch:
        folder = Path(scratch)
        folder.chmod(0o755)
        sources = [tmp_path / "FormatAnswers.java", tmp_path / "RedirectTest.java"]
        sources[0].write_text(ANSWERS)
        sources[1].write_text(TEST)
        environment = java_in_android(sources, folder / "java")
        # The table for this test's pair, from the real Android class and the class just compiled.
        targets = folder / "targets.txt"
        targets.write_text("android.media.PublicFormatUtils = org.kitedroid.nativecalls.FormatAnswers\n")
        generated = folder / "native_calls.c"
        subprocess.run(
            [
                sys.executable,
                "tools/native_calls.py",
                "--android-jar",
                "cache/downloads/android-classes.jar",
                "--classes",
                str(folder / "java/classes"),
                "--targets",
                str(targets),
                "--into",
                str(generated),
            ],
            cwd=ROOT,
            check=True,
        )
        # The library with the generated table, built as runtime/native/Makefile builds ours.
        subprocess.run(
            [
                "make",
                "--no-print-directory",
                "-C",
                "runtime/native",
                f"BUILD={folder}",
                f"{folder}/libkd_redirect.so",
            ],
            cwd=ROOT,
            check=True,
        )
        # The preload libraries are still the built ones; only the redirect library is this test's.
        native = folder / "native"
        native.mkdir()
        for library in Path(environment["KD_NATIVE"]).glob("*.so"):
            if library.name != "libkd_redirect.so":
                (native / library.name).symlink_to(library)
        (native / "libkd_redirect.so").symlink_to(folder / "libkd_redirect.so")
        (folder / "libkd_redirect.so").chmod(0o555)
        run = {**environment, "KD_NATIVE": str(native)}
        done = subprocess.run(
            [
                sys.executable,
                "platform/logd.py",
                "--level",
                "F",
                "--",
                "platform/start.sh",
                "org.kitedroid.nativecalls.RedirectTest",
            ],
            cwd=ROOT,
            env=run,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
            check=False,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        assert "native calls ok" in done.stdout, done.stdout + done.stderr
