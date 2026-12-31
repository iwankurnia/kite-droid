"""A computer of its own for test_network.py, with a way to an "internet" beside it. Run as user 0 of a user,
network and mount space of its own (unshare -Urnm), in a container: nothing here touches a real network.

    lan0  192.0.2.2    the computer's address at home, with its router, another device, at 192.0.2.1
    br0   172.30.0.1   a bridge of its own, such as containers or a VPN have
    there 198.51.100.7 a server on the "internet"
"""

import subprocess
from pathlib import Path

PORT = 8737
HOME4, HOME6 = "192.0.2.2", "2001:db8:1::2"
ROUTER4, ROUTER6 = "192.0.2.1", "2001:db8:1::1"
BRIDGE4, BRIDGE6 = "172.30.0.1", "fd30::1"
THERE4, THERE6 = "198.51.100.7", "2001:db8:99::7"
HOSTS = f"""127.0.0.1 localhost
::1 localhost
{THERE4} web.test
{THERE6} web.test
{THERE4} four.test
127.0.1.1 itself.test
{HOME4} home.test
{BRIDGE4} bridge.test
{THERE4} printer.local single
"""

# Run on the other side: it says "there" to whoever connects.
_SERVER = f"""
import socket, sys, threading
def serve(family, said):
    s = socket.socket(family)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if family == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    s.bind(("::" if family == socket.AF_INET6 else "0.0.0.0", {PORT}))
    s.listen()
    def loop():
        while True:
            link = s.accept()[0]
            link.sendall(said)
            link.close()
    threading.Thread(target=loop).start()
for family in (socket.AF_INET, socket.AF_INET6):
    serve(family, sys.argv[1].encode())
print("ready", flush=True)
"""


def ip(*words: str) -> None:
    subprocess.run(["ip", *words], check=True)


def listen(said: str) -> subprocess.Popen:
    """A server in the space of the process that starts it."""
    server = subprocess.Popen(["python3", "-c", _SERVER, said], stdout=subprocess.PIPE)
    assert server.stdout.readline() == b"ready\n"
    return server


def make(folder: Path) -> list[subprocess.Popen]:
    """Sets the computer up. Gives the processes to end with it."""
    other = subprocess.Popen(["unshare", "-n", "sh", "-c", "echo; exec sleep 1000"], stdout=subprocess.PIPE)
    other.stdout.readline()
    there = str(other.pid)
    ip("link", "set", "lo", "up")
    ip("link", "add", "lan0", "type", "veth", "peer", "name", "lan1", "netns", there)
    ip("link", "add", "br0", "type", "dummy")
    for name, four, six in (("lan0", HOME4, HOME6), ("br0", BRIDGE4, BRIDGE6)):
        ip("addr", "add", f"{four}/24", "dev", name)
        ip("addr", "add", f"{six}/64", "dev", name, "nodad")
        ip("link", "set", name, "up")
    ip("route", "add", "default", "via", ROUTER4)
    ip("-6", "route", "add", "default", "via", ROUTER6, "dev", "lan0")
    beyond = ["nsenter", "-t", there, "-n", "ip"]
    for words in (
        ["link", "set", "lo", "up"],
        ["addr", "add", f"{ROUTER4}/24", "dev", "lan1"],
        ["addr", "add", f"{ROUTER6}/64", "dev", "lan1", "nodad"],
        ["addr", "add", f"{THERE4}/32", "dev", "lo"],
        ["addr", "add", f"{THERE6}/128", "dev", "lo"],
        ["link", "set", "lan1", "up"],
    ):
        subprocess.run([*beyond, *words], check=True)
    server = subprocess.Popen(
        ["nsenter", "-t", there, "-n", "python3", "-c", _SERVER, "there"], stdout=subprocess.PIPE
    )
    assert server.stdout.readline() == b"ready\n"
    hosts = folder / "hosts"
    hosts.write_text(HOSTS)
    subprocess.run(["mount", "--bind", str(hosts), "/etc/hosts"], check=True)
    return [other, server, listen("computer")]
