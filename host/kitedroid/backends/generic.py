"""Every Linux desktop: by what the desktop portals offer."""

from collections.abc import Callable

from gi.repository import GLib

from ..door.files import Pick
from ..portal import Portal
from .base import Backend, Parent

# More than the person can have marked by hand is not taken.
PATHS_AT_MOST = 2000
# From this version on the file chooser can choose folders.
FOLDERS_SINCE = 3
ACTIONS = {"open": "open a file", "save": "save a file", "folder": "choose a folder"}


def _clean(text: str) -> str:
    """Without what cannot be shown, or would show a name as another: control signs, turned direction, and
    bytes that are no text."""
    return "".join(one for one in text if one.isprintable())


def title(label: str, question: Pick) -> str:
    """Says which app asks, and that it is an Android app: its name is its own to choose."""
    who = f"Android app “{_clean(label)}”"
    if question.headline:
        return f"{_clean(question.headline)} ({who})"
    if question.why:
        return f"{_clean(question.why)}. Choose another place ({who})"
    action = "choose files" if question.kind == "open" and question.many else ACTIONS[question.kind]
    return f"{who}: {action}"


def options(question: Pick) -> dict[str, GLib.Variant]:
    found = {"modal": GLib.Variant("b", True)}
    if question.start:
        found["current_folder"] = GLib.Variant(
            "ay", question.start.encode("utf-8", "surrogateescape") + b"\0"
        )
    if question.kind == "save":
        found["current_name"] = GLib.Variant("s", _clean(question.name) or "New file")
    else:
        found["directory"] = GLib.Variant("b", question.kind == "folder")
        found["multiple"] = GLib.Variant("b", question.many and question.kind == "open")
    if question.mimes and question.kind != "folder":
        fitting = ("What the app can open", [(1, one) for one in question.mimes])
        found["filters"] = GLib.Variant("a(sa(us))", [fitting, ("All files", [(0, "*")])])
        found["current_filter"] = GLib.Variant("(sa(us))", fitting)
    return found


def paths_of(results: dict, many: bool) -> list[tuple[str, bool]]:
    """What the portal answered, checked like anything from outside. Whether each is a file or a folder and
    may be written is the door's to find out."""
    uris = results.get("uris")
    if not isinstance(uris, list):
        return []
    writable = results.get("writable") is not False
    found = []
    for uri in uris[: PATHS_AT_MOST if many else 1]:
        if isinstance(uri, str) and uri.startswith("file://"):
            try:
                path, host = GLib.filename_from_uri(uri)
            except GLib.Error:
                continue
            if path.startswith("/") and not host:
                found.append((path, writable))
    return found


class Generic(Backend):
    def __init__(self, portal: Portal, label: str, parent: Parent) -> None:
        self.portal, self.label, self.parent = portal, label, parent

    def choose_files(self, question: Pick, done: Callable[..., None]) -> Callable[[], None]:
        withdrawn: list[bool] = []
        open_now: list[Callable[[], None]] = []

        def named(handle: str, give_up: Callable[[], None]) -> None:
            if withdrawn:
                give_up()
                return

            def answered(code: int, results: dict, problem: str) -> None:
                give_up()
                if problem or code not in (0, 1):
                    done(None, problem or "the desktop could not show its file window")
                else:
                    done(paths_of(results, question.many) if code == 0 else [])

            method = "SaveFile" if question.kind == "save" else "OpenFile"
            needs = FOLDERS_SINCE if question.kind == "folder" else 1
            cancel = self.portal.file_chooser(
                method, handle, title(self.label, question), options(question), needs, answered
            )
            open_now.append(lambda: (cancel(), give_up()))

        def withdraw() -> None:
            withdrawn.append(True)
            for one in open_now:
                one()

        self.parent(named)
        return withdraw

    def close(self) -> None:
        self.portal.close()
