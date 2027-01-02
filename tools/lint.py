#!/usr/bin/env python3
"""Style and simple mistakes: ruff, shellcheck, the plan and our own rules. `tools/kd test lint` runs it."""

import ast
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINE_LENGTH = 110
# Not ours to judge: the proof is never edited; the rest is downloaded, built or kept by tools.
SKIPPED_AT_TOP = ("proof", "build", "cache", "out", ".worktrees")
# Written by tools/files_used.py: a line holds one of Android's file names, however long.
LISTS = ("platform/files.toml", "platform/files.tsv")
SKIPPED_ANYWHERE = (".git", ".claude", "__pycache__", ".pytest_cache", ".ruff_cache")
# A path into somebody's home folder gives their name away, and works on one computer only.
HOME_PATH = re.compile(r"(?<![\w.])/home/[\w.-]+")
# The desktop side and the runtime are for any Linux. One file may know KiteOS.
STANDALONE = ("host", "runtime", "bridge")
KITEOS_FILE = "host/kitedroid/backends/kiteos.py"
# How C, Java and shell bring in other code; Python is read properly, below.
TAKES_IN = re.compile(r"^\s*(#\s*include|import|source|\.)\s.*\bproof\b")


@dataclass
class Source:
    name: str
    text: str

    @property
    def lines(self) -> Iterator[tuple[int, str]]:
        return enumerate(self.text.splitlines(), start=1)

    def runs_in(self, interpreter: str) -> bool:
        """Whether the first line asks for this interpreter."""
        first = self.text.partition("\n")[0]
        return first.startswith("#!") and re.search(rf"\b{interpreter}\b", first) is not None

    @property
    def is_python(self) -> bool:
        return self.name.endswith(".py") or self.runs_in("python3")

    @property
    def is_shell(self) -> bool:
        return self.name.endswith(".sh") or self.runs_in("(ba|da)?sh")


def sources(root: Path) -> Iterator[Source]:
    """Every text file of ours. Files with a zero byte are not text."""
    for folder, folders, names in os.walk(root):
        top = Path(folder) == root
        folders[:] = sorted(
            name for name in folders if name not in SKIPPED_ANYWHERE and not (top and name in SKIPPED_AT_TOP)
        )
        for name in sorted(names):
            if name in SKIPPED_ANYWHERE:
                continue
            path = Path(folder) / name
            # In a second working copy `.git` is a file that says where the first one is.
            if not path.is_file() or (top and name == ".git"):
                continue
            data = path.read_bytes()
            if b"\0" not in data:
                yield Source(path.relative_to(root).as_posix(), data.decode("utf-8", errors="replace"))


def long_lines(source: Source) -> Iterator[str]:
    if not source.name.endswith(".md") and source.name not in LISTS:
        for number, line in source.lines:
            if len(line) > LINE_LENGTH:
                yield f"{source.name}:{number}: {len(line)} characters, the most is {LINE_LENGTH}"


def home_paths(source: Source) -> Iterator[str]:
    for number, line in source.lines:
        if found := HOME_PATH.search(line):
            yield f"{source.name}:{number}: {found[0]} is one person's folder"


def kiteos_mentions(source: Source) -> Iterator[str]:
    if source.name.split("/")[0] not in STANDALONE or source.name == KITEOS_FILE:
        return
    for number, line in [(0, source.name), *source.lines]:
        if "kiteos" in line.lower():
            yield f"{source.name}:{number}: only {KITEOS_FILE} may mention KiteOS"


def imported(text: str) -> Iterator[tuple[int, str]]:
    """Line and name of everything a Python file imports. A file that does not parse is ruff's to report."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            yield from ((node.lineno, f"{module}.{alias.name}".lstrip(".")) for alias in node.names)


def proof_imports(source: Source) -> Iterator[str]:
    if source.is_python:
        numbers = [number for number, name in imported(source.text) if name.split(".")[0] == "proof"]
    elif source.name.endswith((".java", ".c", ".h")) or source.is_shell:
        numbers = [number for number, line in source.lines if TAKES_IN.match(line)]
    else:
        return
    for number in numbers:
        yield f"{source.name}:{number}: nothing may be taken from proof/"


def tool(root: Path, *command: str) -> list[str]:
    try:
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return [f"{command[0]} is not installed here: run tools/kd test lint"]
    return [] if done.returncode == 0 else [(done.stdout + done.stderr).strip()]


def check(root: Path) -> Iterator[tuple[str, list[str]]]:
    """Each check's name and what it found wrong."""
    files = list(sources(root))
    yield "ruff check", tool(root, "ruff", "check", "--no-cache", ".")
    yield "ruff format", tool(root, "ruff", "format", "--no-cache", "--check", ".")
    scripts = [source.name for source in files if source.is_shell]
    yield f"shellcheck ({len(scripts)} files)", tool(root, "shellcheck", *scripts) if scripts else []
    yield "plan", tool(root, sys.executable, "tools/plan.py", "check")
    for name, rule in (
        ("line length", long_lines),
        ("home paths", home_paths),
        ("standalone", kiteos_mentions),
        ("proof imports", proof_imports),
    ):
        yield name, [complaint for source in files for complaint in rule(source)]


def main(root: Path = ROOT) -> int:
    failed = False
    for name, complaints in check(root):
        print(f"{'FAIL' if complaints else 'ok  '} {name}")
        for complaint in complaints:
            failed = True
            print("     " + complaint.replace("\n", "\n     "))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
