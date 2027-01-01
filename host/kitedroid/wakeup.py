"""Starting the helper when something is due and it does not run: a timer of the person's own systemd, there
only while something is planned. The files hold nothing that any app chose, only a time and our command.

It cannot wake a sleeping computer: `WakeSystem=` needs rights that a person's systemd does not have. What
was due in the meantime happens when the computer wakes."""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

TIMER = "kite-droid-wake.timer"
SERVICE = "kite-droid-wake.service"
TIMER_TEXT = """[Unit]
Description=kite-droid: the next alarm or planned work of an app
PartOf=graphical-session.target

[Timer]
OnCalendar={when}
AccuracySec=100ms
Persistent=true

[Install]
WantedBy=graphical-session.target
"""
SERVICE_TEXT = """[Unit]
Description=kite-droid: wakes the helper for what is due
After=graphical-session.target

[Service]
Type=oneshot
ExecStart=/usr/bin/env kite-droid wake
"""


def calendar(wall: int) -> str:
    """systemd's way of naming one moment, to the millisecond."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(wall // 1000)) + f".{wall % 1000:03} UTC"


def units(config: Path) -> Path:
    """`config` is our own configuration folder, beside which systemd's is."""
    return config.parent / "systemd" / "user"


class Wakeup:
    def __init__(self, folder: Path, command: str = "systemctl") -> None:
        self.folder, self.command = folder, command
        # Until it has failed, or it is not there.
        self.works = shutil.which(command) is not None

    def sync(self, wall: int | None) -> None:
        """The timer is at `wall`, or with None there is none. Nothing is done where nothing changes."""
        timer, service = self.folder / TIMER, self.folder / SERVICE
        if not self.works:
            return
        try:
            if wall is None:
                if timer.exists():
                    self._run("disable", "--now", TIMER)
                    timer.unlink(missing_ok=True)
                    service.unlink(missing_ok=True)
                    self._run("daemon-reload")
                return
            text = TIMER_TEXT.format(when=calendar(wall))
            if timer.exists() and timer.read_text(encoding="utf-8") == text:
                return
            self.folder.mkdir(parents=True, exist_ok=True)
            for file, said in ((service, SERVICE_TEXT), (timer, text)):
                new = file.with_name(f"{file.name}.new")
                new.write_text(said, encoding="utf-8")
                os.replace(new, file)
            self._run("daemon-reload")
            self._run("enable", TIMER)
            # Also where it has run before: the new time takes effect.
            self._run("restart", TIMER)
        except (OSError, subprocess.SubprocessError) as problem:
            # Without it the helper stays while something is planned.
            self.works = False
            print(f"kite-droidd: no timer of systemd's here: {problem}", file=sys.stderr)

    def _run(self, *words: str) -> None:
        subprocess.run([self.command, "--user", *words], check=True, capture_output=True, timeout=10)
