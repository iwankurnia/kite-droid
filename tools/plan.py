#!/usr/bin/env python3
"""Reads the steps in docs/plan: which are open, which can be done next, and whether the plan is in order."""

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATES = ("open", "doing", "done", "dropped")
MODELS = ("Sonnet", "Sonnet, then review", "Opus")
FIELDS = ("Status", "Needs", "Model", "Proof")
PARTS = ("Goal", "Files", "Done when")
SOURCES = r"[\w./-]+\.(?:java|py|sh|c|h|txt)"


@dataclass
class Step:
    name: str
    title: str
    file: Path
    fields: dict[str, str] = field(default_factory=dict)
    body: str = ""

    @property
    def status(self) -> str:
        return self.fields.get("Status", "").split(" ")[0]

    @property
    def needs(self) -> list[str]:
        return re.findall(r"M\d+\.\d+[a-z]?", self.fields.get("Needs", ""))


def order(name: str) -> tuple[int, int, str]:
    milestone, step, part = re.fullmatch(r"M(\d+)\.(\d+)([a-z]?)", name).groups()
    return int(milestone), int(step), part


def read(root: Path = ROOT) -> dict[str, Step]:
    steps: dict[str, Step] = {}
    for file in (root / "docs/plan").glob("M*.md"):
        blocks = re.split(r"^## (?=M\d+\.\d+)", file.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]
        for block in blocks:
            head, _, body = block.partition("\n")
            name, _, title = head.partition(" ")
            if name in steps:
                raise SystemExit(f"{name} is there twice")
            step = steps[name] = Step(name, title, file, body=body)
            for line in body.splitlines():
                key, colon, value = line.partition(": ")
                if not colon or key not in FIELDS:
                    break
                step.fields[key] = value.strip()
    return dict(sorted(steps.items(), key=lambda item: order(item[0])))


def ready(steps: dict[str, Step]) -> list[Step]:
    """Open steps whose needs are all met. A dropped step no longer holds anything up."""
    met = {s.name for s in steps.values() if s.status in ("done", "dropped")}
    return [s for s in steps.values() if s.status == "open" and all(n in met for n in s.needs)]


def loops(steps: dict[str, Step]) -> list[str]:
    left = {s.name: set(s.needs) & set(steps) for s in steps.values()}
    while free := [name for name, needs in left.items() if not needs & left.keys()]:
        for name in free:
            del left[name]
    return sorted(left, key=order)


def check(steps: dict[str, Step], root: Path = ROOT) -> list[str]:
    wrong: list[str] = []
    traps = (root / "docs/TRAPS.md").read_text(encoding="utf-8")
    known_traps = set(re.findall(r"^- \*\*T(\d+) ", traps, flags=re.MULTILINE))
    overview = (root / "docs/PLAN.md").read_text(encoding="utf-8")
    for step in steps.values():
        say = lambda text, name=step.name: wrong.append(f"{name}: {text}")
        for key in FIELDS:
            if key not in step.fields:
                say(f"no '{key}:' line")
        if step.status not in STATES:
            say(f"unknown status '{step.status}'")
        if step.fields.get("Model") not in MODELS:
            say(f"unknown model '{step.fields.get('Model')}'")
        for need in step.needs:
            if need not in steps:
                say(f"needs {need}, which does not exist")
        for part in PARTS:
            if f"**{part}**" not in step.body:
                say(f"no '{part}' part")
        for first, last in re.findall(r"\bT(\d+)(?: to T(\d+))?", step.body):
            for number in range(int(first), int(last or first) + 1):
                if str(number) not in known_traps:
                    say(f"trap T{number} does not exist")
        for source in re.findall(SOURCES, step.fields.get("Proof", "")):
            places = (root / "proof" / source, root / "proof/src" / source)
            if not any(place.exists() for place in places):
                say(f"proof file {source} does not exist")
        for mention in re.findall(r"\bM\d+\.\d+\b", step.body):
            if mention not in steps:
                say(f"mentions {mention}, which does not exist")
        if step.file.name not in overview:
            say(f"{step.file.name} is not in PLAN.md")
    if stuck := loops(steps):
        wrong.append("these wait for each other: " + ", ".join(stuck))
    for file in [*root.glob("*.md"), *(root / "docs").rglob("*.md"), root / "proof/README.md"]:
        for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", file.read_text(encoding="utf-8")):
            if not (file.parent / target).exists():
                wrong.append(f"{file.relative_to(root)}: link to {target} leads nowhere")
    return wrong


def main(arguments: list[str]) -> int:
    command = arguments[0] if arguments else "next"
    steps = read()
    if command == "list":
        for step in steps.values():
            print(f"{step.status:8} {step.name:6} {step.title}  [{step.fields.get('Model', '?')}]")
    elif command == "next":
        doing = [s for s in steps.values() if s.status == "doing"]
        for step in doing:
            print(f"in progress: {step.name} {step.title}  {step.file.relative_to(ROOT)}")
        possible = ready(steps)
        if possible and not doing:
            step = possible[0]
            print(f"next: {step.name} {step.title}\n  {step.file.relative_to(ROOT)}")
            print(f"  for: {step.fields['Model']}")
            possible = possible[1:]
        for step in possible:
            print(f"also possible: {step.name} {step.title}  [{step.fields['Model']}]")
    elif command == "check":
        wrong = check(steps)
        print("\n".join(wrong) if wrong else f"{len(steps)} steps, all in order")
        return 1 if wrong else 0
    else:
        print("plan.py next | list | check", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
