"""Reading Android.bp files: the small language in which Android's build describes its libraries.

Only what these files use is understood. Anything else stops the build with the place, because a property that
was skipped in silence becomes a library that is wrong in a way nobody sees.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Map = dict[str, Any]

_TOKEN = re.compile(
    r"""(?P<skip>\s+|//[^\n]*|/\*.*?\*/)
      |(?P<string>"(?:[^"\\\n]|\\.)*"|`[^`]*`)
      |(?P<number>-?\d+)
      |(?P<name>[A-Za-z_][A-Za-z0-9_.]*)
      |(?P<sign>\+=|[-+=:,@{}()\[\]])""",
    re.VERBOSE | re.DOTALL,
)
_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "'": "'"}


class BlueprintError(Exception):
    """A file that could not be understood, with the place where it happened."""


@dataclass
class Module:
    """One module as it is written down: nothing merged, nothing chosen yet."""

    kind: str
    properties: Map
    folder: str
    """The folder of its Android.bp, relative to the root of the sources."""

    @property
    def name(self) -> str:
        return str(self.properties.get("name", ""))


@dataclass
class Settings:
    """What `select()` may ask about. An unknown question is answered with "default"."""

    flags: dict[str, Any] = field(default_factory=dict)

    def answer(self, question: str, arguments: list[Any]) -> Any:
        return self.flags.get(f"{question}({', '.join(map(str, arguments))})")


class _Parser:
    def __init__(self, text: str, path: str, folder: str, scope: Map, settings: Settings) -> None:
        self.path = path
        self.folder = folder
        self.scope = scope
        self.settings = settings
        self.tokens: list[tuple[str, str, int]] = []
        at = 0
        while at < len(text):
            found = _TOKEN.match(text, at)
            if not found:
                line = text.count("\n", 0, at) + 1
                raise BlueprintError(f"{path}:{line}: cannot read {text[at : at + 20]!r}")
            kind = str(found.lastgroup)
            if kind != "skip":
                self.tokens.append((kind, found.group(), at))
            at = found.end()
        self.text = text
        self.at = 0

    def fail(self, message: str) -> BlueprintError:
        place = self.tokens[min(self.at, len(self.tokens) - 1)][2] if self.tokens else 0
        return BlueprintError(f"{self.path}:{self.text.count(chr(10), 0, place) + 1}: {message}")

    def peek(self) -> str:
        return self.tokens[self.at][1] if self.at < len(self.tokens) else ""

    def take(self, wanted: str | None = None) -> tuple[str, str]:
        if self.at >= len(self.tokens):
            raise self.fail("the file ends too early")
        kind, text, _ = self.tokens[self.at]
        if wanted is not None and text != wanted:
            raise self.fail(f"expected {wanted!r}, found {text!r}")
        self.at += 1
        return kind, text

    def file(self) -> list[Module]:
        modules = []
        while self.at < len(self.tokens):
            kind, name = self.take()
            if kind != "name":
                raise self.fail(f"expected a name, found {name!r}")
            sign = self.peek()
            if sign in ("=", "+="):
                self.take()
                value = self.expression()
                self.scope[name] = add(self.scope[name], value) if sign == "+=" else value
            elif sign in ("{", "("):
                self.take()
                modules.append(Module(name, self.entries("}" if sign == "{" else ")"), self.folder))
            else:
                raise self.fail(f"expected a module or a value after {name!r}")
        return modules

    def entries(self, end: str) -> Map:
        result: Map = {}
        while self.peek() != end:
            kind, name = self.take()
            if kind == "string":
                name = _string(name)
            if self.take()[1] not in (":", "="):
                raise self.fail(f"expected ':' after {name!r}")
            # "arch.arm64.srcs: [...]" is short for the nested form.
            *outer, last = name.split(".") if kind == "name" else [name]
            inner = result
            for part in outer:
                inner = inner.setdefault(part, {})
            inner[last] = self.expression()
            if self.peek() == ",":
                self.take()
        self.take(end)
        return result

    def expression(self) -> Any:
        value = self.operand()
        while self.peek() == "+":
            self.take()
            value = add(value, self.operand())
        return value

    def operand(self) -> Any:
        kind, text = self.take()
        if kind == "string":
            return _string(text)
        if kind == "number":
            return int(text)
        if text == "{":
            return self.entries("}")
        if text == "(":
            value = self.expression()
            self.take(")")
            return value
        if text == "[":
            items = []
            while self.peek() != "]":
                items.append(self.expression())
                if self.peek() == ",":
                    self.take()
            self.take("]")
            return items
        if kind != "name":
            raise self.fail(f"expected a value, found {text!r}")
        if text in ("true", "false"):
            return text == "true"
        if text == "unset":
            return None
        if text == "select":
            return self.select()
        if text not in self.scope:
            raise self.fail(f"{text} has no value")
        return self.scope[text]

    def select(self) -> Any:
        self.take("(")
        several = self.peek() == "("
        if several:
            self.take()
        answers = [self.question()]
        while several and self.peek() != ")":
            self.take(",")
            if self.peek() != ")":
                answers.append(self.question())
        if several:
            self.take(")")
        self.take(",")
        self.take("{")
        chosen: Any = None
        found = False
        while self.peek() != "}":
            fits = True
            if several:
                self.take("(")
            bound = []
            for index, answer in enumerate(answers):
                if index:
                    self.take(",")
                fits &= self.pattern(answer, bound)
            if several:
                if self.peek() == ",":
                    self.take()
                self.take(")")
            self.take(":")
            before = {name: self.scope.get(name) for name, _ in bound}
            self.scope.update(bound)
            value = self.expression()
            for name, old in before.items():
                self.scope[name] = old
            if fits and not found:
                chosen, found = value, True
            if self.peek() == ",":
                self.take()
        self.take("}")
        if self.peek() == ",":
            self.take()
        self.take(")")
        return chosen

    def question(self) -> Any:
        _, name = self.take()
        self.take("(")
        arguments = []
        while self.peek() != ")":
            arguments.append(self.expression())
            if self.peek() == ",":
                self.take()
        self.take(")")
        return self.settings.answer(name, arguments)

    def pattern(self, answer: Any, bound: list[tuple[str, Any]]) -> bool:
        kind, text = self.take()
        if text == "default":
            return True
        if text == "any":
            if self.peek() == "@":
                self.take()
                bound.append((self.take()[1], answer if answer is not None else ""))
            return answer is not None
        wanted = _string(text) if kind == "string" else {"true": True, "false": False}.get(text, text)
        return bool(answer == wanted) and answer is not None


def _string(text: str) -> str:
    if text.startswith("`"):
        return text[1:-1]
    return re.sub(r"\\(.)", lambda found: _ESCAPES.get(found[1], "\\" + found[1]), text[1:-1])


def add(left: Any, right: Any) -> Any:
    """The language's `+`: joins texts and lists, and merges maps."""
    if left is None:
        return right
    if right is None:
        return left
    if isinstance(left, dict) and isinstance(right, dict):
        return merge(left, right)
    if type(left) is not type(right):
        raise BlueprintError(f"cannot add {left!r} and {right!r}")
    return left + right


def merge(below: Map, above: Map) -> Map:
    """Both maps as one: lists are joined, and of two single values the one from above stays."""
    result = dict(below)
    for name, value in above.items():
        old = result.get(name)
        if isinstance(old, dict) and isinstance(value, dict):
            result[name] = merge(old, value)
        elif isinstance(old, list) and isinstance(value, list):
            result[name] = old + value
        elif value is not None:
            result[name] = value
    return result


def read_tree(root: Path, settings: Settings, skip: Callable[[str], bool]) -> dict[str, Module]:
    """Every named module below `root`. A file also sees the values of the files in the folders above it."""
    modules: dict[str, Module] = {}
    scopes: dict[Path, Map] = {}
    files = sorted(root.rglob("Android.bp"), key=lambda path: (len(path.parts), path))
    for path in files:
        folder = path.parent.relative_to(root)
        if skip(str(folder)):
            continue
        above = next((scopes[parent] for parent in path.parent.parents if parent in scopes), {})
        scope = scopes[path.parent] = dict(above)
        text = path.read_text(encoding="utf-8")
        for module in _Parser(text, str(folder / path.name), str(folder), scope, settings).file():
            # Two projects may use one name in their own namespaces; the full form always finds the right one.
            if module.name:
                modules.setdefault(module.name, module)
                # Within a folder, a second one only describes the first to apps' developers (ndk_library).
                modules.setdefault(f"//{folder}:{module.name}", module)
    return modules
