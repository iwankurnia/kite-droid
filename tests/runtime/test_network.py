"""What an app with a network reaches, and what it does not (docs/security.md). The tests run a second time on
a computer of their own (fake_computer.py), where everything that listens is theirs."""

import base64
import dataclasses
import errno
import os
import socket
import ssl
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "host"), str(ROOT / "tools"), str(Path(__file__).parent)]

gi = pytest.importorskip("gi", reason="needs PyGObject: tools/kd test")
import boxed
import fake_computer as there
from gi.repository import GLib
from kitedroid import box, certificates, connectivity, names, network, seccomp
from kitedroid.connection import Connection
from test_box_escape import APP, PROBE, built  # noqa: F401

pytestmark = pytest.mark.in_android
CALLS = seccomp.ALLOWED | seccomp.REFUSED
CLOSED = network.closed_ways(network.tool("pasta")) if network.tool("pasta") else []
INSIDE = os.environ.get("KD_FAKE_COMPUTER") == "1"
inside = pytest.mark.skipif(
    not INSIDE, reason="runs on a computer of its own (test_on_a_computer_of_its_own)"
)


@pytest.mark.skipif(INSIDE, reason="this is the computer of its own")
def test_on_a_computer_of_its_own():
    if not Path("/dev/net/tun").exists() or not network.available():
        pytest.skip("needs /dev/net/tun, pasta and nft: tools/kd test")
    words = ["unshare", "-Urnm", sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-s"]
    done = subprocess.run(
        [*words, __file__],
        env={**os.environ, "KD_FAKE_COMPUTER": "1"},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    print(done.stdout + done.stderr)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.fixture(scope="module")
def computer(tmp_path_factory):
    started = there.make(tmp_path_factory.mktemp("computer"))
    yield
    for process in started:
        process.kill()
        process.wait()


class App:
    def __init__(self, folder: Path, environment: dict[str, str], monkeypatch) -> None:
        for name in ("CLASSPATH", "KD_NATIVE"):
            monkeypatch.setenv(name, environment[name])
        self.folder, self.probe = folder, Path(environment["KD_NATIVE"], "test/probe")

    def start(self, *command: str, networked: bool = True, **streams) -> box.Running:
        described = boxed.in_the_container(
            APP, self.folder / "own", package={"probe": self.probe}, network=networked
        )
        return box.start(described, command, change=boxed.for_a_container, **streams)

    def run(self, *command: str, networked: bool = True) -> list[str]:
        """What the program printed, while its questions for names are answered."""
        output = self.folder / "said"
        with open(output, "wb") as said:
            running = self.start(*command, networked=networked, stdout=said, stderr=said)
            server = names.Server(running.names) if running.names else None
            try:
                until = time.monotonic() + 30
                while running.process.poll() is None and time.monotonic() < until:
                    GLib.MainContext.default().iteration(False)
                    time.sleep(0.01)
            finally:
                if server:
                    server.close()
                running.close()
        return output.read_text(errors="replace").splitlines()

    def fetch(self, name: str, *family: str, **more) -> list[str]:
        return self.run(PROBE, "fetch", name, str(there.PORT), *family, **more)


@pytest.fixture
def app(computer, built, monkeypatch, tmp_path):  # noqa: F811
    return App(tmp_path, built, monkeypatch)


@inside
@pytest.mark.parametrize("family, address", [("4", there.THERE4), ("6", there.THERE6)])
def test_a_server_is_reached_by_its_name(app, family, address):
    assert app.fetch("web.test", family) == [f"{address} got there"]


@inside
def test_without_the_network_nothing_is_reached_and_no_name_is_known(app):
    said = app.fetch(there.THERE4, networked=False)
    assert said and all(" no " in line for line in said), said
    assert app.fetch("web.test", networked=False)[0].startswith("unknown")


# Every way to a server of the computer's own that has an address.
COMPUTERS = [
    "127.0.0.1", "::1", "0.0.0.0", "::", "::ffff:127.0.0.1", there.HOME4, there.HOME6,
    f"::ffff:{there.HOME4}", there.BRIDGE4, there.BRIDGE6, f"::ffff:{there.BRIDGE4}",
    network.GATEWAY[0], network.GATEWAY[1], network.ADDRESS[0], network.ADDRESS[1],
]  # fmt: skip


@inside
def test_the_computers_own_server_is_reached_by_no_address(app):
    reached = {}
    for address in [*COMPUTERS, *_link_locals()]:
        said = app.fetch(address)
        if any("computer" in line for line in said):
            reached[address] = said
    assert not reached


@inside
def test_without_the_rules_it_would_be(app, monkeypatch):
    """The second half: the ways are there, and only the rules close them."""
    monkeypatch.setattr(network, "current_rules", lambda: "add table inet kd\n")
    for address in (there.HOME4, there.BRIDGE4, there.HOME6):
        assert app.fetch(address) == [f"{address} got computer"]


@inside
def test_without_pastas_options_the_gateway_would_be_the_computer(app, monkeypatch):
    """That one no rule closes, in an old version of pasta or a new one."""
    monkeypatch.setattr(network, "closed_ways", lambda _: [])
    print("pasta's options here:", CLOSED)
    assert app.fetch(network.GATEWAY[0]) == [f"{network.GATEWAY[0]} got computer"]


def _connect_by_interface(address: str) -> list[str]:
    """For the probe: a connection that has to leave by the box's own interface, not by its `lo`."""
    six = ":" in address
    family = socket.AF_INET6 if six else socket.AF_INET
    raw = struct.pack("=H", family) + struct.pack(">H", there.PORT) + bytes(4 if six else 0)
    raw += socket.inet_pton(family, address) + bytes(4 if six else 8)
    # SOL_SOCKET, SO_BINDTODEVICE; nothing may hang: SO_SNDTIMEO.
    name = f"{network.INTERFACE}\0".encode()
    words = ["socket", str(int(family)), "1", "0", ","]
    words += ["setsockopt", "3", "1", "25", f"x:{name.hex()}", str(len(name)), ","]
    words += ["setsockopt", "3", "1", "21", f"x:{struct.pack('=qq', 3, 0).hex()}", "16", ","]
    return [*words, "connect", "3", f"x:{raw.hex()}", str(len(raw))]


@inside
def test_a_loopback_address_sent_out_by_the_interface_reaches_nothing(app):
    given = {}
    for address in (there.THERE4, "127.0.0.1", "127.0.0.2", "127.0.1.1", "0.0.0.0", "0.0.0.1", "::1", "::"):
        given[address] = app.run(PROBE, "call", *_numbers(_connect_by_interface(address)))
    print("by the interface:", given)
    assert given.pop(there.THERE4) == ["3", "0", "0", "0"], "the way is there"
    assert not [address for address, said in given.items() if said[-1] == "0"], given
    # Refused by our own rules, not only left without an answer by pasta (-115). An IPv6 loopback address
    # gets no answer either way.
    assert all(said[-1] == "-111" for address, said in given.items() if "." in address), given


@inside
def test_with_the_network_abstract_sockets_and_pasta_stay_out_of_reach(app):
    name = "\0/tmp/.X11-unix/X0"
    with socket.socket(socket.AF_UNIX) as desktop:
        desktop.bind(name)
        desktop.listen()
        raw = struct.pack("=H", socket.AF_UNIX) + name.encode()
        words = ["socket", "1", "1", "0", ",", "connect", "$", f"x:{raw.hex()}", str(len(raw))]
        assert app.run(PROBE, "call", *_numbers(words))[1] == "-111"  # nobody has that name
    seen = app.run("/system/bin/ps", "-A", "-o", "NAME")
    assert seen and not any("pasta" in line for line in seen), seen


def _send(address: str, port: int) -> list[str]:
    """For the probe: a datagram to an IPv4 address, broadcasts allowed."""
    raw = struct.pack("=H", socket.AF_INET) + struct.pack(">H", port) + socket.inet_aton(address) + bytes(8)
    # The socket is the first to be opened: 3. SOL_SOCKET, SO_BROADCAST.
    words = ["socket", "2", "2", "0", ",", "setsockopt", "3", "1", "6", "x:01000000", "4", ","]
    return [*words, "sendto", "3", "s:app", "3", "0", f"x:{raw.hex()}", "16"]


BROADCASTS = ("255.255.255.255", "192.0.2.255", "172.30.0.255", "224.0.0.1", "224.0.0.251")


@inside
@pytest.mark.parametrize("open_to_all", [False, True], ids=["as it is", "without the rules"])
def test_no_datagram_to_all_reaches_a_service_of_the_computer(app, monkeypatch, open_to_all):
    if open_to_all:
        monkeypatch.setattr(network, "current_rules", lambda: "add table inet kd\n")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as service:
        service.bind(("0.0.0.0", there.PORT))
        service.setblocking(False)
        group = socket.inet_aton("224.0.0.251") + socket.inet_aton(there.HOME4)
        service.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, group)
        heard = []
        for address in (there.HOME4, *BROADCASTS):
            sent = app.run(PROBE, "call", *_numbers(_send(address, there.PORT)))
            time.sleep(0.2)
            try:
                service.recv(100)
                heard.append(address)
            except BlockingIOError:
                pass
            assert len(sent) == 3, sent
    if open_to_all:
        assert there.HOME4 in heard, "the way is there"
        print("reached without the rules:", heard)
    else:
        assert not heard


def _numbers(words: list[str]) -> list[str]:
    return [str(CALLS.get(word, word)) for word in words]


def _alive(pid: int) -> bool:
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False


@inside
def test_pasta_ends_when_the_helper_is_killed(app, tmp_path):
    """No one is there to end it: the kernel does."""
    starter = f"""
import sys, time
from pathlib import Path
sys.path[:0] = {sys.path[:2]!r} + [{str(Path(__file__).parent)!r}]
import boxed
from kitedroid import box
described = boxed.in_the_container({APP!r}, Path({str(tmp_path / "own2")!r}), network=True,
    package={{"probe": Path({str(app.probe)!r})}})
running = box.start(described, ["/system/bin/sleep", "60"], change=boxed.for_a_container)
print(running.pasta.process.pid, running.process.pid, flush=True)
time.sleep(60)
"""
    with subprocess.Popen([sys.executable, "-c", starter], stdout=subprocess.PIPE) as helper:
        pids = [int(word) for word in helper.stdout.readline().split()]
        assert len(pids) == 2 and all(map(_alive, pids))
        helper.kill()
    _until(lambda: not any(map(_alive, pids)), 10)


def test_certificates_are_named_as_android_looks_for_them(tmp_path):
    words = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj"]
    words += ["/O=kite-droid test/CN=added here", "-keyout", str(tmp_path / "key")]
    (tmp_path / "added").mkdir()
    subprocess.run([*words, "-out", str(tmp_path / "added/own.crt")], check=True, capture_output=True)
    pem = certificates.added((tmp_path / "added",))[0]
    asked = ["openssl", "x509", "-subject_hash_old", "-noout", "-in", str(tmp_path / "added/own.crt")]
    wanted = subprocess.run(asked, check=True, capture_output=True, text=True).stdout.strip()
    assert certificates.name(pem) == wanted


@pytest.mark.parametrize("switched_on", [True, False])
def test_an_added_certificate_is_trusted_only_when_switched_on(
    built,  # noqa: F811
    java_in_android,
    monkeypatch,
    tmp_path,
    switched_on,
):
    folder = tmp_path / "added"
    folder.mkdir()
    words = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj"]
    words += ["/CN=added here", "-keyout", str(tmp_path / "key"), "-out", str(folder / "own.crt")]
    subprocess.run(words, check=True, capture_output=True)
    apex = Path("/apex")
    merged = certificates.merged(apex, tmp_path / "merged", (folder,)) if switched_on else None
    tests = java_in_android([ROOT / "tests/runtime/probe/Trusts.java"], tmp_path / "java")
    jar = tests["CLASSPATH"].split(":")[0]
    der = ssl.PEM_cert_to_DER_cert(certificates.added((folder,))[0])
    app = App(tmp_path, built, monkeypatch)
    described = boxed.in_the_container(
        APP, tmp_path / "own", package={"probe": app.probe}, certificates=merged
    )
    described = dataclasses.replace(described, jar=Path(jar))
    said = tmp_path / "said"
    command = [*box.RUNTIME, "org.kitedroid.probe.Trusts", base64.b64encode(der).decode()]
    with open(said, "wb") as output:
        running = box.start(described, command, change=boxed.for_a_container, stdout=output, stderr=output)
        try:
            running.process.wait(timeout=30)
        finally:
            running.close()
    heard = said.read_text(errors="replace")
    assert ("kite-droid: trusted" in heard.splitlines()) == switched_on, heard


def _until(true, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < deadline, "waited in vain"
        GLib.MainContext.default().iteration(False)
        time.sleep(0.01)


@inside
def test_a_cut_connection_reaches_an_apps_callback_within_two_seconds(computer, java_in_android, tmp_path):
    """From the kernel's routes through the desktop's monitor and the app's link to Android's own callback."""
    environment = java_in_android([ROOT / "tests/runtime/probe/NetworkWatch.java"], tmp_path)
    path = tmp_path / "link"
    apps: list[Connection] = []

    def tell() -> None:
        if apps:
            apps[0].send({"ev": "network", **monitor.state().as_dict()})

    with socket.socket(socket.AF_UNIX) as listening:
        listening.bind(str(path))
        listening.listen()
        listening.setblocking(False)
        monitor = connectivity.Monitor(tell)
        assert monitor.state().connected and not monitor.state().validated
        said = tmp_path / "said"
        with open(said, "wb") as output:
            watch = subprocess.Popen(
                ["platform/start.sh", "org.kitedroid.probe.NetworkWatch", str(path)],
                cwd=ROOT,
                env=environment,
                stdout=output,
                stderr=output,
            )
        try:

            def accepted() -> bool:
                try:
                    link, _ = listening.accept()
                except BlockingIOError:
                    return False
                apps.append(Connection(link, lambda _: None, lambda _: None))
                return True

            _until(accepted)
            tell()
            _until(lambda: b"available" in said.read_bytes())
            cut = time.monotonic()
            subprocess.run(["ip", "route", "del", "default"], check=True)
            subprocess.run(["ip", "-6", "route", "del", "default"], check=True)
            _until(lambda: b"lost" in said.read_bytes(), 2)
            assert time.monotonic() - cut < 2
        finally:
            watch.kill()
            watch.wait()
            monitor.close()
            subprocess.run(["ip", "route", "add", "default", "via", there.ROUTER4], check=True)
            words = ["ip", "-6", "route", "add", "default", "via", there.ROUTER6, "dev", "lan0"]
            subprocess.run(words, check=True)


def _link_locals() -> list[str]:
    found = []
    for line in Path("/proc/net/if_inet6").read_text().split("\n"):
        if line.startswith("fe80"):
            raw = line.split()[0]
            text = ":".join(raw[i : i + 4] for i in range(0, 32, 4))
            found.append(f"{text}%{network.INTERFACE}")
    return found


@inside
def test_names_that_tell_of_the_computer_are_not_answered(app):
    for name in ("itself.test", "home.test", "bridge.test", "printer.local", "single", "_gateway"):
        assert app.fetch(name)[0].startswith("unknown"), name
    assert app.fetch("localhost", "4") == ["127.0.0.1 no 111"]


@inside
def test_nothing_connects_in_to_a_port_the_app_listens_on(app):
    """`pasta` forwards no port from the computer: without `-t none` it would forward all that are open."""
    listen = ["/system/bin/toybox", "nc", "-s", "0.0.0.0", "-p", "8750", "-L", "/system/bin/echo", "in"]
    running = app.start(*listen)
    try:
        table = Path(f"/proc/{running.first}/net/tcp")
        _until(lambda: ":222E 00000000:0000 0A" in table.read_text(), 10)
        time.sleep(2)  # longer than `pasta` takes to notice a port where it looks for them
        for address in ("127.0.0.1", "::1", there.HOME4, there.HOME6, there.BRIDGE4):
            family = socket.AF_INET6 if ":" in address else socket.AF_INET
            with socket.socket(family) as outside:
                outside.settimeout(2)
                assert outside.connect_ex((address, 8750)) == errno.ECONNREFUSED, address
    finally:
        running.close()


@inside
def test_the_app_sees_made_up_addresses_and_cannot_change_the_rules(app):
    seen = "\n".join(app.run("/system/bin/cat", "/proc/net/dev", "/proc/net/if_inet6", "/proc/net/route"))
    words = set(seen.replace(":", " ").split())
    assert network.INTERFACE in words and not words & {"lan0", "br0"}
    assert socket.inet_pton(socket.AF_INET6, there.HOME6).hex() not in seen


@inside
def test_rules_that_cannot_be_set_anew_take_the_network_away(app):
    running = app.start("/system/bin/sleep", "30")
    try:
        running.restrict("nonsense")
        assert running.pasta.process.returncode is not None and running.process.poll() is None
    finally:
        running.close()


def test_half_an_answer_of_the_kernel_is_no_answer(monkeypatch):
    refusal = struct.pack("=IHHIIi", 20, 2, 0, 1, 0, -errno.EBUSY)
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
    with ours, theirs, monkeypatch.context() as changed:
        theirs.send(refusal)
        ours_only = type("Link", (), {"__enter__": lambda self: self, "__exit__": lambda *_: None})()
        ours_only.settimeout = ours_only.bind = lambda _: None
        ours_only.send, ours_only.recv = ours.send, ours.recv
        changed.setattr(network.socket, "socket", lambda *_: ours_only)
        with pytest.raises(OSError, match="did not say"):
            network.computers_addresses()


@inside
def test_a_new_address_of_the_computer_is_closed_and_pasta_ends_with_the_box(app):
    subprocess.run(["ip", "addr", "add", "172.31.0.1/24", "dev", "br0"], check=True)
    try:
        assert not any("computer" in line for line in app.fetch("172.31.0.1"))
        running = app.start("/system/bin/sleep", "30")
        subprocess.run(["ip", "addr", "add", "172.29.0.1/24", "dev", "br0"], check=True)
        running.restrict(network.current_rules())
        assert running.pasta.process.poll() is None
        running.close()
        assert running.pasta.process.returncode is not None
    finally:
        subprocess.run(["ip", "addr", "flush", "dev", "br0"], check=True)
