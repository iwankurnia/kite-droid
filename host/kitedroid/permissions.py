"""Which of Android's permissions an app gets, what the person is asked, and what is remembered of the answer.

TABLE is the whole of it: a permission of Android's that is not in it is refused. What an app declares itself
follows Android's own rule (services/Grants.java), as such a name opens nothing outside the app.

A question is a window of the helper's own: no request of the app's can answer it. One is on the screen at a
time, whatever the number of apps. A yes is kept in the app's settings, and so is a no: the first lets the app
ask once more, the second is the last (Android's "don't ask again"). A window closed without either is not
asked again until the app is started anew. Only what is kept on this side counts: what the app's process
believes opens nothing.
"""

import os
import sys
from collections import deque
from collections.abc import Callable
from pathlib import Path

from . import settings
from .door import media
from .paths import Problem

ASKED, INSTALL, REFUSED = "asked", "install", "refused"
_P = "android.permission."
# Verdict, why, and the permissions without their common start.
_ROWS = (
    (ASKED, "sees and hears the person", "CAMERA RECORD_AUDIO"),
    (ASKED, "interrupts the person", "POST_NOTIFICATIONS"),
    (
        ASKED,
        "the person's own files, by folder",
        (
            "READ_MEDIA_IMAGES READ_MEDIA_VIDEO READ_MEDIA_AUDIO READ_EXTERNAL_STORAGE "
            "WRITE_EXTERNAL_STORAGE MANAGE_EXTERNAL_STORAGE ACCESS_MEDIA_LOCATION"
        ),
    ),
    (
        INSTALL,
        "the network, which the box opens or not whatever is said here",
        (
            "INTERNET ACCESS_NETWORK_STATE ACCESS_WIFI_STATE CHANGE_NETWORK_STATE CHANGE_WIFI_STATE "
            "CHANGE_WIFI_MULTICAST_STATE"
        ),
    ),
    (
        INSTALL,
        "harmless on a desktop: nothing of the person's is reached",
        (
            "VIBRATE FLASHLIGHT WAKE_LOCK MODIFY_AUDIO_SETTINGS SET_WALLPAPER SET_WALLPAPER_HINTS "
            "REORDER_TASKS EXPAND_STATUS_BAR DISABLE_KEYGUARD HIDE_OVERLAY_WINDOWS BROADCAST_STICKY "
            "DETECT_SCREEN_CAPTURE DETECT_SCREEN_RECORDING ACCESS_LOCAL_NETWORK GET_PACKAGE_SIZE "
            "QUERY_ALL_PACKAGES TURN_SCREEN_ON"
        ),
    ),
    (
        INSTALL,
        "asks for a way of running; what is done is the desktop's side's to say",
        (
            "RECEIVE_BOOT_COMPLETED FOREGROUND_SERVICE FOREGROUND_SERVICE_CAMERA "
            "FOREGROUND_SERVICE_CONNECTED_DEVICE FOREGROUND_SERVICE_DATA_SYNC FOREGROUND_SERVICE_HEALTH "
            "FOREGROUND_SERVICE_LOCATION FOREGROUND_SERVICE_MEDIA_PLAYBACK "
            "FOREGROUND_SERVICE_MEDIA_PROCESSING FOREGROUND_SERVICE_MEDIA_PROJECTION "
            "FOREGROUND_SERVICE_MICROPHONE FOREGROUND_SERVICE_PHONE_CALL FOREGROUND_SERVICE_REMOTE_MESSAGING "
            "FOREGROUND_SERVICE_SPECIAL_USE FOREGROUND_SERVICE_SYSTEM_EXEMPTED KILL_BACKGROUND_PROCESSES "
            "REQUEST_IGNORE_BATTERY_OPTIMIZATIONS RUN_USER_INITIATED_JOBS POST_PROMOTED_NOTIFICATIONS "
            "REQUEST_DELETE_PACKAGES UPDATE_PACKAGES_WITHOUT_USER_ACTION ENFORCE_UPDATE_OWNERSHIP "
            "READ_SYNC_SETTINGS WRITE_SYNC_SETTINGS READ_SYNC_STATS USE_EXACT_ALARM USE_FULL_SCREEN_INTENT"
        ),
    ),
    (
        INSTALL,
        "hardware that is not offered, so there is nothing to use",
        (
            "BLUETOOTH BLUETOOTH_ADMIN NFC NFC_PREFERRED_PAYMENT_INFO NFC_TRANSACTION_EVENT TRANSMIT_IR "
            "USE_BIOMETRIC USE_FINGERPRINT HIGH_SAMPLING_RATE_SENSORS"
        ),
    ),
    (
        REFUSED,
        "there is no telephone, and no messages",
        (
            "CALL_PHONE READ_PHONE_STATE READ_PHONE_NUMBERS ANSWER_PHONE_CALLS READ_CALL_LOG WRITE_CALL_LOG "
            "SEND_SMS READ_SMS RECEIVE_SMS RECEIVE_MMS RECEIVE_WAP_PUSH"
        ),
    ),
    (REFUSED, "the desktop's address books are not reached", "READ_CONTACTS WRITE_CONTACTS GET_ACCOUNTS"),
    (REFUSED, "the desktop's calendars are not reached", "READ_CALENDAR WRITE_CALENDAR"),
    (
        REFUSED,
        "there is no location: nothing would follow a yes",
        "ACCESS_FINE_LOCATION ACCESS_COARSE_LOCATION ACCESS_BACKGROUND_LOCATION",
    ),
    (REFUSED, "would reach beyond the app", "SYSTEM_ALERT_WINDOW WRITE_SETTINGS REQUEST_INSTALL_PACKAGES"),
)
# The permission's whole name to its verdict and why.
TABLE: dict[str, tuple[str, str]] = {
    _P + name: (verdict, why) for verdict, why, names in _ROWS for name in names.split()
} | {
    "com.android.alarm.permission.SET_ALARM": (INSTALL, "sets an alarm in the app's own clock"),
    "com.android.launcher.permission.INSTALL_SHORTCUT": (INSTALL, "there is no launcher to add to"),
    "com.android.launcher.permission.UNINSTALL_SHORTCUT": (INSTALL, "there is no launcher to take from"),
}
INSTALLED = tuple(name for name, (verdict, _) in TABLE.items() if verdict == INSTALL)

# What there is a question for: the name of the setting, and the permission that stands for it.
DEVICES = {
    "camera": _P + "CAMERA",
    "microphone": _P + "RECORD_AUDIO",
    "notifications": _P + "POST_NOTIFICATIONS",
}
# The folders with a question; documents and downloads are switched by `kite-droid settings` alone.
FOLDERS_ASKED = tuple(name for name, kind in media.KINDS.items() if kind.permission)
ASKED_FOR = (*FOLDERS_ASKED, *DEVICES)
YES, NO, OTHER, UNANSWERED = "yes", "no", "other", ""

# `ask(kind, done)` shows the question, and `done(word)` gets one of the four. `choose(kind, done)` shows the
# desktop's folder window, and `done(path)` gets the folder, or None. Each gives back what takes it away.
Ask = Callable[[str, Callable[[str], None]], Callable[[], None]]
Choose = Callable[[str, Callable[[str | None], None]], Callable[[], None]]

# The apps with a question, the first of which has its own on the screen.
_queue: deque["Permissions"] = deque()
# How many requests of one app may wait; further ones are answered "no" at once, so that they cost nothing.
WAITING_AT_MOST = 8


_DEVICE_QUESTIONS = {
    "camera": ("use your camera", "take pictures and video with it whenever the app is running"),
    "microphone": ("use your microphone", "hear and record through it whenever the app is running"),
    "notifications": ("send you notifications", "show them also while you are doing something else"),
}


def asked_by(info: dict) -> tuple[str, ...]:
    """What an installed app asks for. One made for before Android 13 does not ask to send notifications,
    and may."""
    asked = tuple(info.get("permissions", ()))
    if (info.get("target_sdk") or 0) < 33:
        asked += (DEVICES["notifications"],)
    return asked


def exact_alarms(info: dict, said: bool | None) -> bool:
    """May the app have alarms at their very time? As Android 14: clocks and calendars may, and apps made
    for before Android 13 that say they need it; for the rest it is the person's yes (`said`)."""
    asked, target = info.get("permissions", ()), info.get("target_sdk") or 0
    if "android.permission.USE_EXACT_ALARM" in asked or target < 31:
        return True
    if said is not None:
        return said
    return target < 33 and "android.permission.SCHEDULE_EXACT_ALARM" in asked


def wanted(name: str, asked: tuple[str, ...] | None) -> bool:
    """Does the app's manifest give it a reason for this? `asked` None: a test's own app, which asks for
    everything."""
    if asked is None:
        return True
    if name in DEVICES:
        return DEVICES[name] in asked
    needed = {media.STORAGE, media.ALL_FILES, media.KINDS[name].permission}
    return bool(needed & set(asked))


def allows(file: Path, asked: tuple[str, ...] | None, name: str) -> bool:
    """The answer that counts, for whoever opens a door."""
    return wanted(name, asked) and settings.decided(file, name) is True


def held(file: Path, asked: tuple[str, ...] | None) -> dict[str, str]:
    """What the app is allowed now: name to the folder chosen instead of the usual one, or ""."""
    return {
        name: settings.chosen_folder(file, name)
        for name in (*settings.FOLDERS, *DEVICES)
        if allows(file, asked, name)
    }


def _answer_word(name: str) -> str:
    """How the app's side is told of it."""
    return name if name in DEVICES else media.KINDS[name].androids


def question(label: str, name: str, asked: tuple[str, ...] | None) -> tuple[str, str]:
    """The question's headline and what stands below it. An app that asks for all files gets a folder for
    writing too (media.shared), and then the question says so."""
    if name in DEVICES:
        may, more = _DEVICE_QUESTIONS[name]
        below = f"{label} is an Android app. It will be able to {more}, until you take this back."
        return f"Allow {label} to {may}?", below
    folder = media.KINDS[name].theirs
    writes = media.ALL_FILES in (asked or ())
    may = "see and change" if writes else "see"
    more = "be able to change and delete what is in it" if writes else "not be able to change anything in it"
    below = (
        f"{label} is an Android app. It will see everything in the folder, also where pictures were taken, "
        f"and will {more}, until you take this back."
    )
    return f"Let {label} {may} your {folder} folder?", below


def asking() -> bool:
    """Is a question of any app's open?"""
    return bool(_queue)


class Permissions:
    """One app's questions. `asked` is its manifest; `given` is told of each thing the person has just said
    yes to."""

    def __init__(
        self,
        file: Path,
        asked: tuple[str, ...] | None,
        ask: Ask,
        choose: Choose,
        off_limits: Callable[[str, bool], bool],
        given: Callable[[str], None],
    ) -> None:
        self.file, self.asked = file, asked
        self.ask, self.choose, self.off_limits, self.given = ask, choose, off_limits, given
        self.requests: deque[tuple[tuple[str, ...], Callable[[list[str], list[str]], None]]] = deque()
        # What the person was asked about for the request at the head of the queue.
        self.seen: set[str] = set()
        self.dismissed: set[str] = set()
        self.withdraw: Callable[[], None] | None = None

    def request(self, kinds: tuple[str, ...], done: Callable[[list[str], list[str]], None]) -> None:
        """`done` later gets those of `kinds` that the person allows, by the words of the app's side, and
        those refused once, which the app may explain and ask for again."""
        if len(self.requests) >= WAITING_AT_MOST:
            done([], [])
            return
        self.requests.append((kinds, done))
        if self not in _queue:
            _queue.append(self)
            if _queue[0] is self:
                self._next()

    def close(self) -> None:
        """Takes the question away; nothing is kept of it."""
        self.requests.clear()
        self.seen.clear()
        withdraw, self.withdraw = self.withdraw, None
        if withdraw:
            withdraw()
        if self in _queue:
            first = _queue[0] is self
            _queue.remove(self)
            if first and _queue:
                _queue[0]._next()

    def dismiss(self) -> None:
        """Takes the question away and answers whoever waits with what the app holds now."""
        waiting = list(self.requests)
        self.close()
        for kinds, done in waiting:
            done(*self.holds(kinds))

    def holds(self, kinds: tuple[str, ...]) -> tuple[list[str], list[str]]:
        """What of `kinds` is allowed, and what was refused once, by the words of the app's side."""
        mine = [name for name in kinds if wanted(name, self.asked)]
        return (
            [_answer_word(name) for name in mine if settings.decided(self.file, name)],
            [_answer_word(name) for name in mine if settings.refused_once(self.file, name)],
        )

    def _next(self) -> None:
        while self.requests:
            kinds, done = self.requests[0]
            for name in kinds:
                undecided = settings.decided(self.file, name) is None
                if undecided and name not in self.dismissed | self.seen and wanted(name, self.asked):
                    self.seen.add(name)
                    self._show(name)
                    return
            self.requests.popleft()
            self.seen.clear()
            done(*self.holds(kinds))
        _queue.popleft()
        if _queue:
            _queue[0]._next()

    def _keep(self, name: str, write: Callable[[], None], then: Callable[[str], None] | None = None) -> None:
        """An answer that cannot be written down counts as none. The other apps' questions wait behind this
        one, so it must not stop here."""
        try:
            write()
        except (OSError, Problem) as problem:
            print(f"kite-droidd: an answer could not be kept: {problem}", file=sys.stderr, flush=True)
            self.dismissed.add(name)
            return
        if then:
            then(name)

    def _show(self, name: str) -> None:
        def answered(word: str) -> None:
            self.withdraw = None
            if word == OTHER:
                self.withdraw = self.choose(name, chosen)
                return
            if word == UNANSWERED:
                self.dismissed.add(name)
            elif word == YES:
                self._keep(name, lambda: settings.decide(self.file, name, True), self.given)
            else:
                self._keep(name, lambda: settings.refuse(self.file, name))
            self._next()

        def chosen(path: str | None) -> None:
            self.withdraw = None
            if path is not None:
                path = os.path.realpath(path)
            # Nothing chosen, or a folder that no app gets: the question again.
            if path is None or not os.path.isdir(path) or self.off_limits(path, True):
                self._show(name)
                return
            self._keep(name, lambda: settings.decide(self.file, name, True, path), self.given)
            self._next()

        self.withdraw = self.ask(name, answered)
