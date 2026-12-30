"""`platform/logd.py`: Android's log messages, from the socket to text."""

import contextlib
import importlib.util
import io
import signal
import socket
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("kd_logd", ROOT / "platform/logd.py")
logd = importlib.util.module_from_spec(spec)
sys.modules["kd_logd"] = logd
spec.loader.exec_module(logd)

VERBOSE, WARNING, ERROR = 2, 5, 6


def message(priority: int, tag: str, text: str, buffer: int = 0) -> bytes:
    """A datagram as liblog sends it: buffer, thread, seconds, nanoseconds, then priority, tag and text."""
    header = struct.pack("<BHII", buffer, 1234, 1, 2)
    return header + bytes([priority]) + tag.encode() + b"\0" + text.encode() + b"\0"


def sender(path: Path, messages: list[bytes], code: str = "") -> list[str]:
    """A command that sends these and then runs `code`."""
    program = (
        "import os, signal, socket, sys\n"
        "s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)\n"
        f"for one in {messages!r}:\n"
        f"    s.sendto(one, {str(path)!r})\n"
        f"{code}\n"
    )
    return [sys.executable, "-c", program]


class ParseTest(unittest.TestCase):
    def test_a_message(self):
        entry = logd.parse(message(WARNING, "art", "slow\nvery slow\n"))
        self.assertEqual(entry, logd.Entry("W", "art", "slow\nvery slow"))
        self.assertEqual(entry.lines(), "W art: slow\nW art: very slow\n")

    def test_what_is_no_text(self):
        for data in (b"", message(WARNING, "t", "x")[:11], message(WARNING, "t", "x", buffer=2)):
            self.assertIsNone(logd.parse(data))

    def test_odd_messages(self):
        self.assertEqual(logd.parse(message(200, "t", "x")).level, "?")
        cut = message(ERROR, "t", "text")[:-1]
        self.assertEqual(logd.parse(cut).text, "text")
        self.assertEqual(logd.parse(message(ERROR, "t", "")).lines(), "E t: \n")

    def test_levels(self):
        shown = [level for level in "?VDIWEF" if logd.at_least(level, "W")]
        self.assertEqual(shown, ["W", "E", "F"])


class ListeningTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.path = self.folder / "logdw"

    def test_nothing_is_left_behind_at_the_end(self):
        got: list[logd.Entry] = []
        listener = logd.Listener(got.append, self.path)
        client = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(client.close)
        for number in range(200):
            client.sendto(message(WARNING, "t", str(number)), str(self.path))
        listener.close()
        self.assertEqual([entry.text for entry in got], [str(number) for number in range(200)])
        self.assertFalse(self.path.exists())

    def test_the_commands_code_comes_back(self):
        got: list[logd.Entry] = []
        before = signal.getsignal(signal.SIGINT)
        command = sender(self.path, [message(ERROR, "t", "why")], "sys.exit(7)")
        self.assertEqual(logd.run(command, got.append, self.path), 7)
        self.assertEqual(got, [logd.Entry("E", "t", "why")])
        self.assertIs(signal.getsignal(signal.SIGINT), before)

    def test_ended_by_a_signal(self):
        command = sender(self.path, [], "os.kill(os.getpid(), signal.SIGKILL)")
        self.assertEqual(logd.run(command, lambda entry: None, self.path), 128 + signal.SIGKILL)

    def test_the_file_gets_everything_and_the_screen_what_was_asked_for(self):
        every = self.folder / "all.log"
        command = sender(self.path, [message(VERBOSE, "t", "chatter"), message(ERROR, "t", "fault")])
        screen = io.StringIO()
        with contextlib.redirect_stderr(screen):
            words = ["--level", "W", "--file", str(every), "--socket", str(self.path), "--", *command]
            self.assertEqual(logd.main(words), 0)
        self.assertEqual(screen.getvalue(), "E t: fault\n")
        self.assertEqual(every.read_text(), "V t: chatter\nE t: fault\n")


if __name__ == "__main__":
    unittest.main()
