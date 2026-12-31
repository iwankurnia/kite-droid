"""The `kite-droid` command."""

import argparse
import dataclasses
import json
import sys

from . import doctor, paths, settings
from .paths import Problem, check_app_id

# Commands that are named already and do nothing yet: what each takes, and what it is for.
NOT_YET = {
    "install": ("FILE", "install an app from a package file"),
    "remove": ("ID", "remove an app and its data"),
    "list": (None, "list the installed apps"),
    "run": ("ID", "start an app"),
    "stop": ("ID", "stop an app"),
    "info": ("ID", "show what is known about an app"),
    "logs": ("ID", "show an app's messages"),
}


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise Problem(f"{message}. `{self.prog} --help` shows what can be typed.")


def parser() -> Parser:
    # On every command, so that `--json` may stand before its name or after it.
    common = Parser(add_help=False)
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="answer as JSON")
    top = Parser(prog="kite-droid", description="Android apps on this desktop.", parents=[common])
    commands = top.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def add(name: str, text: str) -> argparse.ArgumentParser:
        return commands.add_parser(name, help=text, description=text.capitalize() + ".", parents=[common])

    for name, (takes, text) in NOT_YET.items():
        command = add(name, text)
        if takes:
            command.add_argument("app" if takes == "ID" else "file", metavar=takes)
    add("doctor", "check what this computer has of what kite-droid needs")
    command = add("settings", "show or change settings")
    command.add_argument("name", nargs="?", help="the setting to change")
    command.add_argument("value", nargs="?", help="on or off")
    return top


def run_doctor(as_json: bool) -> int:
    checks = doctor.judge(doctor.gather())
    if as_json:
        print(json.dumps({"checks": [dataclasses.asdict(check) for check in checks]}))
    else:
        print(doctor.report(checks))
    return 1 if any(check.state == "missing" for check in checks) else 0


def run_settings(name: str | None, value: str | None, as_json: bool) -> int:
    file = paths.find().settings
    if name is not None:
        if value is None:
            raise Problem(f"Say what {name} shall be: `kite-droid settings {name} on` or `off`.")
        settings.change(file, name, value)
    values = settings.load(file)
    if as_json:
        print(json.dumps({"settings": values}))
    else:
        for key, on in values.items():
            print(f"{key}: {'on' if on else 'off'}  ({settings.KNOWN[key].means})")
    return 0


def main(words: list[str]) -> int:
    # Known before the words are read, so that a fault in them is answered as asked.
    as_json = "--json" in words
    try:
        arguments = parser().parse_args(words)
        if arguments.command == "doctor":
            return run_doctor(as_json)
        if arguments.command == "settings":
            return run_settings(arguments.name, arguments.value, as_json)
        if "app" in arguments:
            check_app_id(arguments.app)
        raise Problem(f"`kite-droid {arguments.command}` is not made yet.")
    except Problem as problem:
        if as_json:
            print(json.dumps({"error": str(problem)}))
        else:
            print(f"kite-droid: {problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
