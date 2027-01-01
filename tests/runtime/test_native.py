"""The C of both sides: each hello library is built as its Makefile says and loaded, and the glibc check is
run on real libraries."""

import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ANDROID = ROOT / "cache/android"
RUNTIME_APEX = ANDROID / "apex/com.android.runtime"
GREETING = "hello from Android's side"


def run(*command: object, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Runs a command to its end; the caller looks at how it went."""
    words = [str(word) for word in command]
    return subprocess.run(words, capture_output=True, text=True, env=env, check=False)


def output(*command: object) -> str:
    """What a command that has to work printed."""
    done = run(*command)
    if done.returncode:
        raise AssertionError(f"{command} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def make(folder: str, build: Path, *targets: Path) -> None:
    output("make", "-C", ROOT / folder, f"BUILD={build}", *targets)


def glibc_check(library: Path) -> subprocess.CompletedProcess:
    return run(sys.executable, ROOT / "tools/glibc_check.py", library)


def temporary(case: type[unittest.TestCase]) -> Path:
    folder = tempfile.TemporaryDirectory()
    case.addClassCleanup(folder.cleanup)
    return Path(folder.name)


def glibc() -> tuple[int, ...]:
    """This computer's glibc, or nothing where there is another C library."""
    try:
        said = os.confstr("CS_GNU_LIBC_VERSION") or ""
    except (ValueError, OSError):
        return ()
    return tuple(int(part) for part in re.findall(r"\d+", said))


HAS_TOOLS = all(shutil.which(tool) for tool in ("gcc", "make", "readelf", "objdump"))
NO_TOOLS = "the compiler is in the build container: tools/kd test"


def symbols(library: Path, undefined: bool) -> set[str]:
    """The names it takes from others, or those it offers."""
    table = output("readelf", "--wide", "--dyn-syms", library)
    rows = [line.split() for line in table.splitlines()]
    return {row[7].split("@")[0] for row in rows if len(row) > 7 and (row[6] == "UND") == undefined}


@pytest.mark.needs_android
@unittest.skipUnless(HAS_TOOLS, NO_TOOLS)
class AndroidSideTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = temporary(cls)
        cls.library = folder / "libkd_hello.so"
        cls.loader = folder / "test/load"
        make("runtime/native", folder, cls.library, cls.loader)

    def load(self, library: Path) -> subprocess.CompletedProcess:
        """With Android's own linker, started as a program: it needs no /system or /apex for this."""
        environment = {"LD_LIBRARY_PATH": str(RUNTIME_APEX / "lib64/bionic")}
        return run(RUNTIME_APEX / "bin/linker64", self.loader, library, env=environment)

    def test_it_needs_only_bionic(self):
        table = output("readelf", "--wide", "--dynamic", self.library)
        self.assertEqual(re.findall(r"\(NEEDED\).*\[(.*)\]", table), ["libc.so"])

    def test_it_takes_bionics_functions_and_shows_only_its_own(self):
        table = output("readelf", "--wide", "--dyn-syms", self.library)
        rows = [line.split() for line in table.splitlines()]
        symbols = [(row[6] == "UND", row[7]) for row in rows if len(row) > 7 and row[4] == "GLOBAL"]
        self.assertIn((True, "memcpy@LIBC"), symbols)
        self.assertEqual([name for undefined, name in symbols if not undefined], ["kd_hello"])

    def test_androids_linker_loads_it(self):
        done = self.load(self.library)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"{len(GREETING)} {GREETING}\n", done.stdout)

    def test_the_loader_says_what_would_not_load(self):
        done = self.load(self.library.with_name("not-there.so"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn('not-there.so" not found', done.stdout)


@pytest.mark.needs_android
@unittest.skipUnless(HAS_TOOLS, NO_TOOLS)
class SensorsTest(unittest.TestCase):
    def test_every_method_android_calls_is_answered(self):
        """One left out would reach libsensor's own, which looks for a service there is none of."""
        folder = temporary(type(self))
        make("runtime/native", folder, folder / "libkd_sensors.so")
        called = set()
        for library in ("libandroid_runtime.so", "libandroid.so"):
            names = symbols(ANDROID / "system/lib64" / library, undefined=True)
            called |= {name for name in names if name.startswith("_ZN7android13SensorManager")}
        self.assertGreater(len(called), 10)
        self.assertEqual(called - symbols(folder / "libkd_sensors.so", undefined=False), set())


@pytest.mark.needs_android
@unittest.skipUnless(HAS_TOOLS, NO_TOOLS)
class CrashTest(unittest.TestCase):
    """What libkd_crash.so says of real faults, on the thread that has them."""

    @classmethod
    def setUpClass(cls):
        folder = temporary(cls)
        cls.library = folder / "libkd_crash.so"
        cls.program = folder / "test/crash_test"
        make("runtime/native", folder, cls.library, cls.program)

    def test_a_fault_a_stack_overflow_and_an_abort_are_told_and_still_kill(self):
        environment = {"LD_LIBRARY_PATH": str(RUNTIME_APEX / "lib64/bionic"), "LD_PRELOAD": str(self.library)}
        faults = (("null", "SIGSEGV", 11), ("deep", "SIGSEGV", 11), ("abort", "SIGABRT", 6))
        # The last one faults again while it is described: it still ends, and does not wait for itself.
        for how, name, number in (*faults, ("frames", "SIGSEGV", 7)):
            with self.subTest(how):
                done = run(RUNTIME_APEX / "bin/linker64", self.program, how, env=environment)
                self.assertEqual(done.returncode, -number, done.stdout + done.stderr)
                self.assertEqual(done.stderr.count("KD-CRASH native"), 1, done.stderr)
                self.assertIn(name, done.stderr)
                self.assertRegex(done.stderr, r"  at 0x[0-9a-f]+ \S+\+0x[0-9a-f]+")


@pytest.mark.needs_android
@unittest.skipUnless(HAS_TOOLS, NO_TOOLS)
class RedirectTest(unittest.TestCase):
    """kd_redirect_library on functions 8 bytes apart, run by Android's own linker."""

    def test_two_neighbours_are_replaced_and_what_cannot_be_is_refused_by_name(self):
        folder = temporary(type(self))
        program = folder / "test/redirect_test"
        make("runtime/native", folder, program)
        environment = {"LD_LIBRARY_PATH": f"{RUNTIME_APEX / 'lib64/bionic'}:{folder}"}
        done = run(RUNTIME_APEX / "bin/linker64", program, env=environment)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("redirect ok", done.stdout)


@unittest.skipUnless(HAS_TOOLS, NO_TOOLS)
class DesktopSideTest(unittest.TestCase):
    """Built here with this container's compiler; `kd build` compiles the one we use in its own container."""

    @classmethod
    def setUpClass(cls):
        folder = temporary(cls)
        cls.library = folder / "libkd_hello.so"
        make("bridge", folder, cls.library)

    def test_it_loads(self):
        library = ctypes.CDLL(str(self.library))
        library.kd_hello.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        greeting = ctypes.create_string_buffer(64)
        library.kd_hello(greeting, len(greeting))
        self.assertRegex(greeting.value.decode(), r"^hello from glibc 2\.\d+$")

    def test_it_passes_the_glibc_check(self):
        done = glibc_check(self.library)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


NEW_GLIBC = HAS_TOOLS and glibc() >= (2, 38)


@unittest.skipUnless(NEW_GLIBC, "needs a compiler and glibc 2.38 or later: tools/kd test")
class NewerSymbolTest(unittest.TestCase):
    """The glibc check on libraries that really use a symbol, linked against this container's newer glibc."""

    def built(self, body: str) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        source = Path(folder.name) / "uses.c"
        source.write_text(f"#include <stdlib.h>\n#include <string.h>\n{body}\n")
        library = source.with_suffix(".so")
        output("gcc", "-std=gnu11", "-O2", "-shared", "-fPIC", source, "-o", library)
        return library

    def test_a_newer_symbol_fails_the_check(self):
        # strlcpy came with glibc 2.38.
        done = glibc_check(self.built("size_t cut(char *to, const char *s) { return strlcpy(to, s, 8); }"))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("strlcpy needs GLIBC_2.38, newer than GLIBC_2.36", done.stderr)

    def test_the_newest_allowed_symbol_passes(self):
        # arc4random came with glibc 2.36 itself.
        done = glibc_check(self.built("unsigned number(void) { return arc4random(); }"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
