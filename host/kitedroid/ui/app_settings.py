"""One window for one app: what it may use, how much room it takes, and the ways to take it all back.

Every change goes through manage.py, as the command line's does. Counting and deleting run in a thread of
their own, and the window stays usable. Nothing here is markup: names come from packages and from apps."""

import threading
import traceback
from collections.abc import Callable
from typing import Protocol

from gi.repository import GLib, Gtk, Pango

from .. import life, manage, permissions, settings
from ..door import media
from ..library import Library
from ..paths import Problem

NEXT_START = "Counts from the app's next start."


class Host(Protocol):
    """What the window needs of the helper, which owns the running apps."""

    library: Library
    settings_file: object

    def running(self, app: str) -> bool: ...
    def end_app(self, app: str, now: bool, then: Callable[[], None]) -> None: ...
    def restart_app(self, app: str) -> None: ...
    def forget_files(self, app: str, keys: list[str] | None) -> None: ...
    def hold_app(self, app: str) -> bool: ...
    def release_app(self, app: str) -> None: ...
    def uninstall(self, app: str, keep_data: bool) -> None: ...
    def change_setting(self, app: str, name: str, word: str) -> None: ...
    def switch_channel(self, app: str, key: str, on: bool) -> None: ...
    def settings_closed(self, app: str) -> None: ...


def background(job: Callable[[], object], done: Callable[[object, str], None]) -> None:
    """Runs `job` in a thread; `done` hears on the main loop what it gave, or why it could not."""

    def run() -> None:
        result, problem = None, ""
        try:
            result = job()
        except (OSError, Problem) as error:
            problem = str(error)
        except Exception as error:  # noqa: BLE001 - the window must not wait for ever
            traceback.print_exc()
            problem = f"That failed: {error!r}. The helper's log says more."
        GLib.idle_add(lambda: done(result, problem) and False)

    threading.Thread(target=run, name="settings", daemon=True).start()


def _label(text: str, css: str = "", **more: object) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, **more)
    if css:
        label.add_css_class(css)
    return label


def _named(widget: Gtk.Widget, name: str) -> None:
    """The name that a screen reader says."""
    widget.update_property([Gtk.AccessibleProperty.LABEL], [name])


class AppSettings:
    def __init__(self, host: Host, app: str, app_id: str) -> None:
        """`app_id` is the name of the window for the desktop: the app's own."""
        self.host, self.app, self.app_id = host, app, app_id
        info = host.library.info(app)
        self.title = life.clean(str(info.get("label", "")), 1) or app
        self.asking: life.Notice | None = None
        self.busy = False
        self.closed = False
        # What the list of folders and files was last made from.
        self.listed: object = None
        self.removers: list[Gtk.Button] = []

        self.window = Gtk.Window(title=f"{self.title} settings", default_width=420, default_height=560)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(18)
        box.append(_label(self.title, "title-2"))
        self.status = _label("")
        self.status.set_visible(False)
        box.append(self.status)
        self.restart = Gtk.Button(label=f"Restart {self.title} now", halign=Gtk.Align.START, visible=False)
        self.restart.connect("clicked", lambda _: self._restart())
        box.append(self.restart)

        box.append(_label("What it may use", "heading"))
        self.grants = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(self.grants)

        self.switches: dict[str, Gtk.Switch] = {}
        if "android.permission.INTERNET" in info.get("permissions", ()):
            if settings.load(host.settings_file)["network"]:
                self._switch(box, "network", "Network", NEXT_START)
            else:
                box.append(_label("The network is off for all apps: kite-droid settings network on."))
        if manage.claims_links(info):
            self._switch(box, "links", "Offer it for links", "Such as mail addresses that you click.")
        self._switch(box, "background", "Keep running in the background", "And start when you log in.")
        # Android 14 asks the person for these; clocks and calendars, and older apps, have it anyway.
        if "android.permission.SCHEDULE_EXACT_ALARM" in info.get("permissions", ()) and not (
            permissions.exact_alarms(info, False)
        ):
            self._switch(box, "exact_alarms", "Alarms at their exact time", NEXT_START)
        if permissions.wanted("notifications", permissions.asked_by(info)):
            self._switch(box, "notifications", "Notifications", "What it shows beside the others.")
            for key, channel in settings.channels(self._file()).items():
                self._channel(box, key, channel)

        box.append(_label("Storage", "heading"))
        self.sizes = _label("Counting…")
        box.append(self.sizes)
        row = Gtk.Box(spacing=8, homogeneous=True)
        self.actions = []
        for words, then in (
            ("Clear cache", self._ask_cache),
            ("Clear data", self._ask_data),
            ("Uninstall", self._ask_uninstall),
        ):
            button = Gtk.Button(label=words)
            button.connect("clicked", lambda _, then=then: then())
            row.append(button)
            self.actions.append(button)
        box.append(row)

        self.page = box
        scrolled = Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.window.set_child(scrolled)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key)
        self.window.add_controller(keys)
        self.window.connect("close-request", lambda _: self.close() or True)
        self.window.connect("map", self._mapped)
        # A question of the app's may have been answered while the window was behind.
        self.window.connect("notify::is-active", lambda *_: self.refresh_grants())
        self.refresh_grants()
        self.count()

    def present(self, token: str = "") -> None:
        if token:
            self.window.set_startup_id(token)
        self.refresh_grants()
        self.window.present()

    def close(self) -> None:
        """A deletion that runs goes on."""
        if self.closed:
            return
        self.closed = True
        if self.asking:
            self.asking.window.destroy()
            self.asking = None
        self.window.destroy()
        self.host.settings_closed(self.app)

    def _mapped(self, window: Gtk.Window) -> None:
        window.get_surface().set_application_id(self.app_id)
        # Nothing has the keyboard at first, as an app can have this window appear: a Return that was meant
        # for something else takes nothing back. Tab goes to the first button.
        GLib.idle_add(lambda: window.set_focus(None) and False)

    def _key(self, _: object, value: int, *__: object) -> bool:
        if value == 0xFF1B:  # Escape
            self.close()
            return True
        return False

    # --- what it may use ---

    def _file(self) -> object:
        return self.host.library.folder(self.app) / "settings.json"

    def _granted(self) -> list[tuple[str, str, Callable[[], None]]]:
        """What the app may use now: the words, the name for a screen reader, and what takes it back."""
        allowed = settings.load(self._file())
        found = []
        for name in settings.DEVICES:
            # Notifications have a switch of their own above.
            if allowed[name] and name != "notifications":
                words = name.capitalize()
                found.append((words, words, lambda name=name: self._folder_off(name)))
        for name in settings.FOLDERS:
            if allowed[name]:
                chosen = settings.chosen_folder(self._file(), name)
                words = f"Your {media.KINDS[name].theirs} folder" + (f": {chosen}" if chosen else "")
                found.append(
                    (
                        words,
                        f"the {media.KINDS[name].theirs} folder",
                        lambda name=name: self._folder_off(name),
                    )
                )
        for key, entry in manage.picked(self.host.library, self.app).kept.items():
            what = "Folder" if entry.folder else "File"
            words = f"{what} {entry.path}" + (" (may change it)" if entry.write else "")
            found.append((words, entry.path, lambda key=key: self._forget([key])))
        return found

    def refresh_grants(self) -> None:
        if self.closed or self.busy:
            return
        try:
            self.host.library.info(self.app)
            found = self._granted()
        except Problem as problem:
            self.say(str(problem))
            return
        words = [one[0] for one in found]
        if words == self.listed:
            return
        self.listed = words
        while child := self.grants.get_first_child():
            self.grants.remove(child)
        self.removers.clear()
        for text, name, take in found:
            row = Gtk.Box(spacing=8)
            # A path can hold anything: cleared of control characters, and never read as markup.
            row.append(_label(life.clean(text, 1), hexpand=True))
            button = Gtk.Button(label="Remove", valign=Gtk.Align.CENTER)
            _named(button, f"Remove {life.clean(name, 1)}")
            button.connect("clicked", lambda _, take=take: take())
            row.append(button)
            self.grants.append(row)
            self.removers.append(button)
        if found:
            everything = Gtk.Button(label="Remove all", halign=Gtk.Align.END)
            everything.connect("clicked", lambda _: self._remove_all())
            self.grants.append(everything)
        else:
            self.grants.append(_label("Nothing of yours."))

    def _after_removal(self, ends: bool) -> None:
        self.refresh_grants()
        # The button that was pressed is gone: the keyboard goes on from the next one.
        first = self.removers[0] if self.removers else self.actions[0]
        first.grab_focus()
        if ends and self.host.running(self.app):
            self.say(f"Taken back. {self.title} is closed, so that it loses it now.")
        else:
            self.say("Taken back.")

    def _folder_off(self, name: str) -> None:
        if self._try(lambda: self.host.change_setting(self.app, name, "off")):
            self._after_removal(True)

    def _forget(self, keys: list[str] | None) -> None:
        if self._try(lambda: self.host.forget_files(self.app, keys)):
            self._after_removal(False)

    def _remove_all(self) -> None:
        allowed = settings.load(self._file())
        folders = [name for name in (*settings.DEVICES, *settings.FOLDERS) if allowed[name]]
        for name in folders:
            if not self._try(lambda name=name: self.host.change_setting(self.app, name, "off")):
                return
        if self._try(lambda: self.host.forget_files(self.app, None)):
            self._after_removal(bool(folders))

    # --- switches ---

    def _switch(self, box: Gtk.Box, name: str, words: str, below: str) -> None:
        row = Gtk.Box(spacing=12)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        text.append(_label(words))
        text.append(_label(below, "dim-label"))
        row.append(text)
        switch = Gtk.Switch(active=settings.load(self._file())[name], valign=Gtk.Align.CENTER)
        _named(switch, words)
        switch.connect("notify::active", lambda *_: self._switched(name, switch.get_active()))
        row.append(switch)
        box.append(row)
        self.switches[name] = switch

    def _channel(self, box: Gtk.Box, key: str, channel: dict) -> None:
        """One kind of notification, by the name the app gave it."""
        name = life.clean(channel["name"], 1) or life.clean(key, 1) or "Without a name"
        row = Gtk.Box(spacing=12, margin_start=18)
        row.append(_label(name, hexpand=True))
        switch = Gtk.Switch(active=not channel["off"], valign=Gtk.Align.CENTER)
        _named(switch, f"Notifications: {name}")
        switch.connect(
            "notify::active",
            lambda *_: self._try(lambda: self.host.switch_channel(self.app, key, switch.get_active())),
        )
        row.append(switch)
        box.append(row)

    def _switched(self, name: str, on: bool) -> None:
        if not self._try(lambda: self.host.change_setting(self.app, name, "on" if on else "off")):
            return
        if name == "network":
            self.say(f"The network is {'on' if on else 'off'} for {self.title}. {NEXT_START}")
            self.restart.set_visible(self.host.running(self.app))

    def _restart(self) -> None:
        self.restart.set_visible(False)
        self.say(f"{self.title} is starting again.")
        self._try(lambda: self.host.restart_app(self.app))

    # --- storage ---

    def count(self) -> None:
        def done(sizes: object, problem: str) -> None:
            if self.closed:
                return
            if problem:
                self.sizes.set_label(problem)
                return
            more = "" if sizes.whole else "At least: not everything could be counted.\n"
            self.sizes.set_label(
                f"{more}App: {GLib.format_size(sizes.app)}\nData: {GLib.format_size(sizes.data)}\n"
                f"Cache: {GLib.format_size(sizes.cache)}"
            )

        background(lambda: manage.sizes(self.host.library, self.app), done)

    def _ask(self, headline: str, said: str, choices: list[tuple[str, Callable[[], None]]]) -> None:
        """A question with Cancel focused: Return, Escape and closing it all leave everything as it is."""
        if self.asking or self.busy:
            return

        def answered(then: Callable[[], None] | None = None) -> None:
            if self.asking:
                self.asking.window.destroy()
                self.asking = None
                if then:
                    then()

        buttons = [("Cancel", answered)]
        buttons += [(words, lambda then=then: answered(then)) for words, then in choices]
        self.asking = life.Notice(self.app_id, headline, said, buttons, answered, focus="Cancel")
        self.asking.window.set_transient_for(self.window)
        self.asking.window.set_modal(True)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _, value, *__: value == 0xFF1B and (answered() or True))
        self.asking.window.add_controller(keys)

    def _ask_cache(self) -> None:
        self._ask(
            f"Clear the cache of {self.title}?",
            f"{self.title} is closed first. It loses only what it can make or fetch again.",
            [
                (
                    "Delete the cache",
                    lambda: self._delete("cache", manage.clear_cache, "The cache is cleared."),
                )
            ],
        )

    def _ask_data(self) -> None:
        self._ask(
            f"Delete all data of {self.title}?",
            f"{self.title} is closed first. Its settings, accounts, downloads and everything else that it "
            "keeps are deleted for good, and it starts as if new. It forgets the files that you opened with "
            "it. Your own folders and files stay.",
            [("Delete the data", lambda: self._delete("data", manage.clear_data, "The data is deleted."))],
        )

    def _ask_uninstall(self) -> None:
        self._ask(
            f"Uninstall {self.title}?",
            f"Without its data, everything that {self.title} keeps is deleted for good. Kept data takes room "
            "until you remove it, and only the same maker's app gets it again. What you allowed the app is "
            "forgotten either way. Your own folders and files stay.",
            [
                ("Uninstall, keep the data", lambda: self._uninstall(True)),
                ("Uninstall and delete", lambda: self._uninstall(False)),
            ],
        )

    def _delete(self, what: str, deed: Callable[[Library, str], None], said: str) -> None:
        # Data that is going away need not be saved first.
        self._end_and(what == "data", lambda: deed(self.host.library, self.app), lambda: self.say(said))

    def _uninstall(self, keep_data: bool) -> None:
        self._end_and(not keep_data, lambda: self.host.uninstall(self.app, keep_data), self.close)

    def _end_and(self, now: bool, job: Callable[[], object], then: Callable[[], None]) -> None:
        """Ends the app, waits until nothing of it is left, and then deletes in a thread."""
        if not self.host.hold_app(self.app):
            # A window that was closed while it worked has left this behind.
            self.say("Something of this app is being deleted. Try again in a moment.")
            return
        self.busy = True
        self._usable(False)
        self.restart.set_visible(False)
        self.say(f"Closing {self.title}…")

        def done(_: object, problem: str) -> None:
            self.busy = False
            self.host.release_app(self.app)
            if self.closed:
                return
            self._usable(True)
            if problem:
                self.say(problem)
            else:
                then()
            if not self.closed:
                self.listed = None
                self.refresh_grants()
                self.count()

        def ended() -> None:
            if not self.closed:
                self.say("Deleting…")
            background(job, done)

        self.host.end_app(self.app, now, ended)

    def _usable(self, usable: bool) -> None:
        for widget in (*self.actions, self.grants, *self.switches.values()):
            widget.set_sensitive(usable)

    # --- words ---

    def say(self, words: str) -> None:
        self.status.set_label(words)
        self.status.set_visible(bool(words))
        # GTK 4.14 has it: a screen reader says what has happened.
        if words and hasattr(self.status, "announce"):
            self.status.announce(words, Gtk.AccessibleAnnouncementPriority.MEDIUM)

    def _try(self, deed: Callable[[], object]) -> bool:
        try:
            deed()
        except (OSError, Problem) as problem:
            self.say(str(problem))
            return False
        return True
