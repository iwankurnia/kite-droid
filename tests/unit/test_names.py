"""What an app's questions for names are answered with, and the bounds on them."""

import socket
import struct
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

pytest.importorskip("gi", reason="needs PyGObject: tools/kd test")
from gi.repository import GLib
from kitedroid import connectivity, names, network


def question(name: str, family: int = 0, service: str = "80") -> bytes:
    return f"getaddrinfo {name} {service} 0 {family} 1 0 0".encode() + b"\0"


class Asking:
    def __init__(self, tmp_path: Path, resolve) -> None:
        self.listening = socket.socket(socket.AF_UNIX)
        self.path = str(tmp_path / "names")
        self.listening.bind(self.path)
        self.listening.listen(64)
        self.server = names.Server(self.listening, resolve)

    def link(self, said: bytes) -> socket.socket:
        link = socket.socket(socket.AF_UNIX)
        link.connect(self.path)
        link.sendall(said)
        link.setblocking(False)
        return link

    def turn(self, seconds: float = 0.1) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)

    def answer(self, said: bytes) -> bytes:
        with self.link(said) as link:
            self.turn()
            return link.recv(4096)

    def dropped(self, said: bytes) -> bool:
        """Closed without an answer, which the kernel says in one of two ways."""
        try:
            return self.answer(said) == b""
        except ConnectionResetError:
            return True

    def close(self) -> None:
        self.server.close()
        self.listening.close()


@pytest.fixture
def asking(tmp_path):
    asked = []

    def resolve(name, family, cancel, done):
        asked.append(name)
        if name != "slow.example":
            done(["127.0.0.1", "fe80::1", "198.51.100.7"])

    one = Asking(tmp_path, resolve)
    one.asked = asked
    yield one
    one.close()


@pytest.mark.parametrize(
    "name",
    [
        "content-autofill.googleapis.com",
        "Content-Autofill.GoogleAPIs.com",
        "content-autofill.googleapis.com.",
    ],
)
def test_the_web_views_form_server_is_refused(name):
    assert names.refused(name, "mine")
    assert not names.refused("fonts.googleapis.com", "mine")


def failed(code: int) -> bytes:
    return b"401\0" + struct.pack(">II", 4, code)


def test_an_address_of_the_computers_own_is_never_told(asking):
    answer = asking.answer(question("web.example", 2))
    assert answer.startswith(b"222\0") and socket.inet_aton("198.51.100.7") in answer
    assert socket.inet_aton("127.0.0.1") not in answer and len(answer) == 4 + 24 + 16 + 4 + 4


@pytest.mark.parametrize(
    "name", ["single", "_gateway", "_outbound.example", "printer.local", "a" * 250 + ".example"]
)
def test_names_of_the_neighbourhood_are_not_asked(asking, name):
    assert asking.answer(question(name)) == failed(names.EAI_NODATA)
    assert asking.asked == []


def test_localhost_and_addresses_are_answered_without_asking(asking):
    assert socket.inet_aton("127.0.0.1") in asking.answer(question("localhost", 2))
    assert socket.inet_aton("10.1.2.3") in asking.answer(question("10.1.2.3"))
    assert asking.asked == []


@pytest.mark.parametrize(
    "said", [b"gethostbyaddr 1 2 3\0", b"nonsense\0", b"getaddrinfo web.example http 0 0 1 0 0\0"]
)
def test_other_questions_fail(asking, said):
    assert asking.answer(said).startswith(b"401\0")


def test_a_question_without_end_is_dropped_and_few_may_be_open(asking):
    assert asking.dropped(b"g" * (names.LONGEST + 10))
    waiting = [asking.link(question("slow.example")) for _ in range(names.OPEN_AT_MOST)]
    asking.turn()
    assert len(asking.server.open) == names.OPEN_AT_MOST
    assert asking.dropped(question("web.example"))
    for link in waiting:
        link.close()


def test_a_slow_resolver_is_given_up(asking, monkeypatch):
    monkeypatch.setattr(names, "SECONDS", 1)
    with asking.link(question("slow.example")) as link:
        asking.turn(2.2)
        assert link.recv(100) == failed(names.EAI_AGAIN)
    assert not asking.server.open


@pytest.mark.parametrize(
    "routes, manager, networkd, expected",
    [
        ([], {"Connectivity": 4}, "online", connectivity.State()),
        (["x0"], {}, None, connectivity.State(connected=True)),
        (["x0"], {}, "online", connectivity.State(connected=True, validated=True)),
        (["x0"], {"Connectivity": 2}, "online", connectivity.State(connected=True)),
        (
            ["x0"],
            {"Connectivity": 4, "Metered": 3, "PrimaryConnectionType": "802-11-wireless"},
            None,
            connectivity.State(True, True, True, False, True),
        ),
        (["x0"], {"PrimaryConnectionType": "wireguard"}, None, connectivity.State(True, vpn=True)),
    ],
)
def test_the_connection_is_judged_by_what_the_desktop_says(routes, manager, networkd, expected):
    assert connectivity.judge(routes, manager, networkd) == expected


def test_rules_close_each_of_the_computers_addresses():
    addresses = [(socket.AF_INET, socket.inet_aton("192.0.2.2")), (17, b"other")]
    text = network.rules(addresses)
    assert "ip daddr { 192.0.2.2 } reject" in text
    # `nft` takes no empty list, as a computer without IPv6 would give.
    assert "{  }" not in text
    assert "127.0.0.0/8, 0.0.0.0/8 } reject" in text and "::1, ::, ::ffff:0:0/96 } reject" in text
    assert "224.0.0.0/4" in text and "ff00::/8" in text
    assert "169.254.0.0/16" in text and "fe80::/10" in text and 'oif "lo" accept' in text
