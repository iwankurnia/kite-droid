"""The `kite-droid` command."""

import argparse
import dataclasses
import json
import os
import sys
from pathlib import Path

from . import doctor, install, paths, settings
from .library import Library
from .paths import Problem, check_app_id
from .toolbox import Parts, Toolbox

# Commands that are named already and do nothing yet: what each takes, and what it is for.
NOT_YET = {
    "run": ("ID", "start an app"),
    "stop": ("ID", "stop an app"),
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
            command.add_argument("app", metavar=takes)
    command = add("install", "install an app from a package file")
    command.add_argument("file", metavar="FILE", type=Path)
    command.add_argument("--yes", action="store_true", help="do not ask before installing")
    add("remove", "remove an app and its data").add_argument("app", metavar="ID")
    add("list", "list the installed apps")
    add("info", "show what is known about an app").add_argument("app", metavar="ID")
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


def language() -> str:
    """The desktop's language as Android writes it, such as `de-DE`."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if value := os.environ.get(name, "").split(".")[0].split("@")[0]:
            return "en" if value in ("C", "POSIX") else value.replace("_", "-")
    return "en"


def describe(summary: install.Summary) -> str:
    lines = [f"{summary.label}  ({summary.app})", f"Version: {summary.version_name or summary.version_code}"]
    if summary.old_version_name is not None:
        lines.append(f"Installed now: {summary.old_version_name}")
    lines.append(f"Signed by: {summary.signer} ({summary.fingerprint[:16]}…)")
    if summary.debug_key:
        lines.append("Warning: signed with a developer's test key; anybody can make one of those.")
    lines.append("May ask for:" if summary.permissions else "Asks for no permissions.")
    lines += [f"  {name.removeprefix('android.permission.')}" for name in summary.permissions]
    return "\n".join(lines)


def run_install(file: Path, yes: bool, as_json: bool) -> int:
    where = paths.find()
    if not yes and (as_json or not sys.stdin.isatty()):
        raise Problem("Nobody can be asked here: add `--yes` to install without a question")
    shown = []

    def confirm(summary: install.Summary) -> bool:
        shown.append(summary)
        if as_json:
            return True
        print(describe(summary))
        return yes or input("Install it? [y/N] ").strip().lower() in ("y", "yes")

    toolbox = Toolbox(Parts.find(where.android), language())
    app = install.install(file, Library(where.apps), toolbox, confirm)
    if as_json:
        print(json.dumps({"installed": app, "summary": dataclasses.asdict(shown[0])}))
    else:
        print(f"Installed {app}." if app else "Nothing was installed.")
    return 0 if app else 1


def run_list(as_json: bool) -> int:
    library = Library(paths.find().apps)
    apps = [library.info(app) for app in library.installed()]
    if as_json:
        print(json.dumps({"apps": apps}))
    else:
        for app in apps:
            print(f"{app['id']}  {app['version_name']}  {app['label']}")
    return 0


def run_info(app: str, as_json: bool) -> int:
    info = Library(paths.find().apps).info(check_app_id(app))
    if as_json:
        print(json.dumps(info))
    else:
        for key, value in info.items():
            print(f"{key}: {', '.join(value) if isinstance(value, list) else value}")
    return 0


def run_remove(app: str, as_json: bool) -> int:
    Library(paths.find().apps).remove(check_app_id(app))
    print(json.dumps({"removed": app}) if as_json else f"Removed {app} and its data.")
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
        if arguments.command == "install":
            return run_install(arguments.file, arguments.yes, as_json)
        if arguments.command == "list":
            return run_list(as_json)
        if arguments.command == "info":
            return run_info(arguments.app, as_json)
        if arguments.command == "remove":
            return run_remove(arguments.app, as_json)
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
