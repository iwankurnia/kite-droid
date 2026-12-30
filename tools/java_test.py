#!/usr/bin/env python3
"""Compiles and runs the Java tests that need no Android: the `*Test.java` in tests/unit/java. `tools/kd test`
runs it; a name on the command line picks tests by part of `Class.method`."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests/unit/java"
# What the tests are about, found by javac as they name it; and test code that lives elsewhere.
SOURCES = ROOT / "runtime/java"
ALSO = [ROOT / "tests/runtime/ApiCheck.java"]


def run(only: str = "", tests: Path = TESTS) -> int:
    with tempfile.TemporaryDirectory() as classes:
        javac = ["javac", "--release", "17", "-proc:none", "-encoding", "utf-8", "-Xlint:all", "-Werror"]
        javac += ["-sourcepath", str(SOURCES), "-d", classes]
        sources = [*sorted(tests.glob("*.java")), TESTS / "Runner.java", *ALSO]
        if code := subprocess.run([*javac, *map(str, dict.fromkeys(sources))], check=False).returncode:
            return code
        names = [f"org.kitedroid.{path.stem}" for path in sorted(tests.glob("*Test.java"))]
        if not names:
            print(f"java_test: there is no *Test.java in {tests}", file=sys.stderr)
            return 1
        java = ["java", "-ea", "-classpath", classes, "org.kitedroid.Runner", only, *names]
        return subprocess.run(java, check=False).returncode


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition(":")[0])
    parser.add_argument("name", nargs="?", default="", help="only tests whose name has this")
    parser.add_argument("--tests", type=Path, default=TESTS, help="where the *Test.java are")
    arguments = parser.parse_args(words)
    return run(arguments.name, arguments.tests)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
