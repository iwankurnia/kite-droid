"""The `kite-droid` command."""

import argparse
import contextlib
import dataclasses
import fcntl
import json
import os
import signal
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

from . import (
    autostart,
    client,
    doctor,
    fetch,
    icons,
    images,
    incoming,
    install,
    logs,
    manage,
    paths,
    progress,
    scheduler,
    settings,
    setup,
)
from .desktop_entry import Menu
from .library import Library, StillRunning
from .paths import Problem, check_app_id
from .toolbox import Cancelled, Toolbox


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

    command = add("run", "start an app, or bring it forward, and open files or links with it")
    command.add_argument("app", metavar="ID")
    command.add_argument("files", metavar="FILE", nargs="*", help="a file, or a link")
    add("login", "start the apps that you let run in the background (what the desktop runs at login)")
    add("wake", "carry out the alarms and jobs that are due (what systemd's timer runs)")
    command = add("stop", "end an app")
    command.add_argument("app", metavar="ID")
    command.add_argument("--now", action="store_true", help="do not wait for it to save")
    add("logs", "show an app's messages").add_argument("app", metavar="ID")
    command = add("install", "install an app from a package file")
    command.add_argument("file", metavar="FILE", type=Path)
    command.add_argument("--yes", action="store_true", help="do not ask before installing")
    command = add("remove", "remove an app and its data")
    command.add_argument("app", metavar="ID")
    command.add_argument("--keep-data", action="store_true", help="keep its data for a later install")
    add("list", "list the installed apps")
    add("info", "show what is known about an app").add_argument("app", metavar="ID")
    command = add("setup", "fetch Android from Google, check it and unpack it")
    command.add_argument("--yes", action="store_true", help="do not ask before fetching")
    command.add_argument("--metered-too", action="store_true", help="fetch on a metered connection as well")
    command.add_argument("--from", dest="given", metavar="PATH", type=Path, help="a copy you already have")
    add("remove-android", "delete Android to free the room; apps and their data stay")
    add("doctor", "check what this computer has of what kite-droid needs")
    command = add("settings", "show or change settings, or open an app's settings window")
    command.add_argument("name", metavar="NAME or ID", nargs="?", help="the setting to change, or an app")
    command.add_argument("value", nargs="?", help="on or off")
    command.add_argument("--app", metavar="ID", help="for this app alone")
    return top


def run_doctor(as_json: bool) -> int:
    checks = doctor.judge(doctor.gather())
    if as_json:
        print(json.dumps({"checks": [dataclasses.asdict(check) for check in checks]}))
    else:
        print(doctor.report(checks))
    return 1 if any(check.state == "missing" for check in checks) else 0


def run_settings(name: str | None, value: str | None, app: str | None, as_json: bool) -> int:
    where = paths.find()
    # A name that is no setting, alone, is an app's id: its window.
    if name is not None and name not in settings.KNOWN and value is None and app is None:
        return run_window(name, as_json)
    file = where.settings
    if app is not None:
        library = Library(where.apps)
        library.info(check_app_id(app))
        file = library.folder(app) / "settings.json"
    elif name in settings.ONLY_FOR_AN_APP:
        raise Problem(f"{name} is set for one app: `kite-droid settings {name} on --app ID`.")
    if name is not None:
        if value is None:
            raise Problem(f"Say what {name} shall be: `kite-droid settings {name} on` or `off`.")
        if app is not None:
            manage.set_for_app(library, menu_of(where), app, name, value, autostart.folder(where.config))
            # An app that has ended has nobody watching its settings, and may have notifications up.
            _review(where, app)
        else:
            settings.change(file, name, value)
    values = settings.load(file)
    if app is not None:
        values = {key: values[key] for key in settings.FOR_AN_APP}
    else:
        values = {key: on for key, on in values.items() if key not in settings.ONLY_FOR_AN_APP}
    if as_json:
        print(json.dumps({"settings": values}))
    else:
        for key, on in values.items():
            print(f"{key}: {'on' if on else 'off'}  ({settings.KNOWN[key].means})")
        if name in settings.FOLDERS and settings.WORDS[value.lower() if value else "off"]:
            print("It counts from the app's next start: close the app if it is open.")
        elif name in (*settings.FOLDERS, *settings.DEVICES):
            print("An app that is open and had it is closed now.")
    return 0


def run_window(app: str, as_json: bool) -> int:
    where = paths.find()
    Library(where.apps).info(check_app_id(app))
    token = os.environ.get("XDG_ACTIVATION_TOKEN") or os.environ.get("DESKTOP_STARTUP_ID", "")
    client.ask(where, {"do": "settings", "app": app, "token": token[: client.TOKEN_AT_MOST]})
    if as_json:
        print(json.dumps({"settings_window": app}))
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
    if summary.changes:
        lines.append(f"Can change the files you open with it: {', '.join(summary.changes)}")
    lines.append("May ask for:" if summary.permissions else "Asks for no permissions.")
    lines += [f"  {name.removeprefix('android.permission.')}" for name in summary.permissions]
    return "\n".join(lines)


def _asked(question: str) -> bool:
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def _metered() -> bool:
    """What NetworkManager says; False where nothing says."""
    try:
        from . import connectivity

        monitor = connectivity.Monitor(lambda: None)
    except (ImportError, ValueError, OSError):
        return False
    try:
        return monitor.state().metered
    finally:
        monitor.close()


def describe_android(about: fetch.Android) -> str:
    return "\n".join(
        [
            f"kite-droid needs Android to run apps: {about.name}.",
            f"It comes from Google ({about.server}), not from kite-droid, and is not part of it.",
            f"Google's terms: {about.terms} (open-source parts: their own licences).",
            f"Download: {about.download / 1e6:.0f} MB.",
            f"Room needed on the disk: {images.NEEDED / 1e9:.1f} GB, of which 1.2 GB stay.",
        ]
    )


def get_android(
    where: paths.Paths, yes: bool, as_json: bool, given: Path | None = None, metered_too: bool = False
) -> bool:
    """Asks, then fetches. False where the person said no or it was there already."""
    known = fetch.builds()
    about = known[0]
    can_ask = not as_json and sys.stdin.isatty()
    if images.present(where.data / "android", images.key(about.parts, images.listed())):
        return False
    if not given:
        if not can_ask and not yes:
            raise Problem("Android has to be fetched and nobody can be asked: `kite-droid setup --yes`")
        if not as_json:
            if images.older(where.android, where.data / "android"):
                print("The Android here is older: this takes its place. Your apps and their data stay.")
            print(describe_android(about), flush=True)
        if not yes and not _asked("Fetch it now?"):
            return False
        if not metered_too and _metered():
            # `--yes` was not a yes to this.
            if not can_ask:
                raise Problem("this connection is metered: add `--metered-too` to fetch all the same")
            if not _asked(f"This connection is metered. Fetch {about.download / 1e6:.0f} MB over it?"):
                return False

    def say(what: str) -> None:
        print(f"kite-droid: {what}", file=sys.stderr, flush=True)

    def ended(*_: object) -> None:
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGTERM, ended)
    try:
        # The downloader reports to the standard output, which with `--json` holds the answer alone.
        with contextlib.redirect_stdout(sys.stderr):
            return images.install_first(where.data / "android", known, say, given)
    finally:
        signal.signal(signal.SIGTERM, before)


def run_setup(yes: bool, as_json: bool, given: Path | None, metered_too: bool) -> int:
    where = paths.find()
    if (where.android / "system").is_dir():
        raise Problem(f"Android is already here, in {where.android}: nothing to fetch")
    new = get_android(where, yes, as_json, given, metered_too)
    there = any(
        images.present(where.data / "android", images.key(one.parts, images.listed()))
        for one in fetch.builds()
    )
    if as_json:
        print(json.dumps({"android": there, "new": new}))
    elif there:
        print("Android is ready." if new else "Android is here already.")
    else:
        print("Nothing was fetched.")
    return 0 if there else 1


def run_remove_android(as_json: bool) -> int:
    removed = images.remove(paths.find().data / "android")
    if as_json:
        print(json.dumps({"removed": removed}))
    else:
        print("Removed Android; your apps and their data stay." if removed else "Android was not there.")
    return 0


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

    def said(step: int, total: int, what: str) -> None:
        print(f"kite-droid: {what} ({step + 1} of {total})", file=sys.stderr, flush=True)

    if not (where.android_files / "system").is_dir():
        # `--yes` is a yes to installing the app, not to fetching Android.
        get_android(where, False, as_json)
    parts = setup.ensure(where, said)
    setup.hold(parts)
    toolbox = Toolbox(parts, language())
    app = install.install(file, Library(where.apps), toolbox, confirm, menu_of(where))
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
    where = paths.find()
    if images.older(where.android, where.data / "android"):
        # Beside the answer, which with --json a program reads.
        print(images.OLDER, file=sys.stderr)
    return 0


def run_info(app: str, as_json: bool) -> int:
    info = Library(paths.find().apps).info(check_app_id(app))
    if as_json:
        print(json.dumps(info))
    else:
        for key, value in info.items():
            print(f"{key}: {', '.join(value) if isinstance(value, list) else value}")
    return 0


def menu_of(where: paths.Paths) -> Menu:
    return Menu(where.data.parent)


@contextlib.contextmanager
def only_one(file: Path) -> Iterator[bool]:
    """Whether this is the one start of the app that may prepare for it; a second click is not."""
    with open(file, "a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def make_ready(
    where: paths.Paths, library: Library, app: str, change: Callable = lambda words: words
) -> bool:
    """Makes what the app needs before it can start: Android's parts, and its own prepared code after they
    have changed. False where the person cancelled.

    `change` is for the tests, which run in a container."""
    info = library.info(app)
    name = info["label"]
    stale = info.get("android") != setup.version(where)

    def job(tell, cancel) -> None:
        def said(step: int, total: int, what: str) -> None:
            tell(step, total + stale, what)

        parts = setup.ensure(where, said, cancel, change)
        # Kept until this command ends, whatever an update makes meanwhile.
        setup.hold(parts)
        if stale:
            tell(len(setup.STEPS), len(setup.STEPS) + 1, f"Preparing {name}")
            tools = Toolbox(parts, language(), change, cancel)
            try:
                install.prepare_again(app, library, tools)
            except Cancelled:
                raise
            except Problem as problem:
                raise Problem(
                    f"{name} could not be prepared for Android's new parts: {problem} Its data is as it was."
                ) from None

    try:
        progress.run(job, f"Getting {name} ready", icons.name_of(app))
    except Cancelled:
        print("kite-droid: cancelled; nothing was changed", file=sys.stderr)
        return False
    except Problem as problem:
        if not sys.stderr.isatty():
            progress.tell(f"{name} did not start", str(problem), icons.name_of(app))
        raise
    return True


def run_run(app: str, as_json: bool, files: tuple[str, ...] = ()) -> int:
    where = paths.find()
    library = Library(where.apps)
    info = library.info(check_app_id(app))
    opened = incoming.words(files)
    # Done before the helper is asked, which must not be held up.
    parts = setup.ready(where)
    if parts is None or info.get("android") != parts.version:
        with only_one(library.folder(app) / "starting") as mine:
            if not mine:
                return 0
            if not make_ready(where, library, app):
                return 1
    token = os.environ.get("XDG_ACTIVATION_TOKEN") or os.environ.get("DESKTOP_STARTUP_ID", "")
    for item in opened or [{}]:
        client.ask(where, {"do": "run", "app": app, "token": token[: client.TOKEN_AT_MOST], **item})
    if as_json:
        print(json.dumps({"running": app}))
    return 0


def run_login() -> int:
    """What the desktop runs at login (autostart.py)."""
    where = paths.find()
    library = Library(where.apps)

    def prepared(app: str) -> bool:
        parts = setup.ready(where)
        return parts is not None and library.info(app).get("android") == parts.version

    autostart.login(where, library, prepared, lambda request, start: client.ask(where, request, start=start))
    return 0


def run_stop(app: str, now: bool, as_json: bool) -> int:
    where = paths.find()
    Library(where.apps).info(check_app_id(app))
    if client.ask(where, {"do": "stop", "app": app, "now": now}, start=False) is None:
        # No helper to take it: its alarms are cancelled here.
        scheduler.forget(Library(where.apps), app)
    print(json.dumps({"stopped": app}) if as_json else f"{app} is not running now.")
    return 0


def run_logs(app: str, as_json: bool) -> int:
    where = paths.find()
    Library(where.apps).info(check_app_id(app))
    text = logs.read(where.logs, app)
    if as_json:
        print(json.dumps({"log": text}))
        return 0
    print(
        "These lines are private: they may hold anything that the app knows. Look before you pass them on.",
        file=sys.stderr,
    )
    if sys.stdout.isatty():
        # An app must not be able to write to the person's terminal.
        text = "".join(c for c in text if c.isprintable() or c in "\n\t")
    sys.stdout.write(text)
    return 0


def _review(where: paths.Paths, app: str) -> None:
    """Has a running helper take away the notifications that should not be there any more."""
    # Without a session, as over SSH, there is no helper to tell and nothing on a screen.
    if os.environ.get("XDG_RUNTIME_DIR"):
        client.ask(where, {"do": "review", "app": app}, start=False)


def run_remove(app: str, keep_data: bool, as_json: bool) -> int:
    where = paths.find()
    library, menu = Library(where.apps), menu_of(where)
    check_app_id(app)

    def go() -> None:
        manage.uninstall(library, menu, where.logs, app, keep_data, autostart.folder(where.config))

    try:
        go()
    except StillRunning:
        # With its data kept, it is given the time to save it.
        client.ask(where, {"do": "stop", "app": app, "now": not keep_data}, start=False)
        go()
    _review(where, app)
    said = f"Removed {app} and its data."
    if keep_data:
        said = f"Removed {app}; its data is kept. `kite-droid remove {app}` deletes it."
    print(json.dumps({"removed": app}) if as_json else said)
    return 0


def main(words: list[str]) -> int:
    # Known before the words are read, so that a fault in them is answered as asked.
    as_json = "--json" in words
    try:
        arguments = parser().parse_args(words)
        if arguments.command == "doctor":
            return run_doctor(as_json)
        if arguments.command == "settings":
            return run_settings(arguments.name, arguments.value, arguments.app, as_json)
        if arguments.command == "setup":
            return run_setup(arguments.yes, as_json, arguments.given, arguments.metered_too)
        if arguments.command == "remove-android":
            return run_remove_android(as_json)
        if arguments.command == "install":
            return run_install(arguments.file, arguments.yes, as_json)
        if arguments.command == "list":
            return run_list(as_json)
        if arguments.command == "info":
            return run_info(arguments.app, as_json)
        if arguments.command == "run":
            return run_run(arguments.app, as_json, tuple(arguments.files))
        if arguments.command == "login":
            return run_login()
        if arguments.command == "wake":
            client.ask(paths.find(), {"do": "wake"})
            return 0
        if arguments.command == "stop":
            return run_stop(arguments.app, arguments.now, as_json)
        if arguments.command == "logs":
            return run_logs(arguments.app, as_json)
        return run_remove(arguments.app, arguments.keep_data, as_json)
    except KeyboardInterrupt:
        return 130
    except Problem as problem:
        if as_json:
            print(json.dumps({"error": str(problem)}))
        else:
            print(f"kite-droid: {problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
