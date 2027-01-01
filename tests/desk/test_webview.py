"""Web pages inside apps: the web view shows one, its drawing process has a box of its own with nothing in
it, and nothing but what the page asks for is asked of the network.

The whole file runs once more on a computer of its own (fake_computer.py), whose far side serves the page
and counts whatever leaves for anywhere else."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import test_launch
from desk import RENDER_NODE, Desk
from person import Person
from test_launch import ROOT

sys.path.append(str(ROOT / "tests/runtime"))
import fake_computer as there
from kitedroid import box

WEB = ROOT / "build/tests/web.apk"
APP = "org.kitedroid.web"
PORT = 8080
SITE = f"web.test:{PORT}"
INSIDE = os.environ.get("KD_FAKE_COMPUTER") == "1"

pytestmark = pytest.mark.skipif(
    not (test_launch.pytestmark.args[0] is False and WEB.exists() and Path("/product/app/webview").is_dir()),
    reason="needs the desktop's container with Android and its web view, and tools/kd build: tools/kd test",
)
inside = pytest.mark.skipif(not INSIDE, reason="runs on a computer of its own")

PAGE = """<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">
<body style="background:#fff;font:24px sans-serif">
<p>Hello page</p><img src="/red.svg" width="120" height="60">
<form action="/sent"><input name="q" value="abc"> <button style="font-size:24px">Send</button></form>
<p id="s">no script</p>
<script>document.getElementById('s').textContent = 'script ' + 6 * 7; fetch('/ran')</script>"""
RED = """<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60">
<rect width="120" height="60" fill="#f00"/></svg>"""
# Never gives up the processor again.
HANG = "<p>hang</p><script>fetch('/ran'); setTimeout(() => { for (;;); }, 500)</script>"
# Run on the far side. Writes down the name and path of every request.
SERVER = f"""
import http.server, sys
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        with open(sys.argv[1], "a") as asked:
            print(self.headers.get("Host"), self.path, file=asked)
        kind, body = "text/html", {PAGE!r}
        if self.path == "/red.svg":
            kind, body = "image/svg+xml", {RED!r}
        elif self.path == "/page" and len(sys.argv) > 2:
            body = {HANG!r}
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body.encode())))
        self.end_headers()
        self.wfile.write(body.encode())
    def log_message(self, *words):
        pass
server = http.server.ThreadingHTTPServer(("0.0.0.0", {PORT}), Handler)
print("ready", flush=True)
server.serve_forever()
"""

# Before the helper starts: every name an app asks for is written down, and the test may change the limit.
WATCHED = """
from kitedroid import children, names
def resolve(name, family, cancel, done, resolve=names.resolve):
    with open({asked!r}, "a") as out:
        print(name, file=out)
    resolve(name, family, cancel, done)
def refused(name, own, refused=names.refused):
    with open({asked!r} + ".refused", "a") as out:
        if refused(name, own):
            print(name, file=out)
    return refused(name, own)
names.refused = refused
def init(self, listening, unused=None, init=names.Server.__init__):
    init(self, listening, resolve)
names.Server.__init__ = init
if os.path.exists({none!r}):
    children.AT_MOST = 0
"""


@pytest.mark.skipif(INSIDE, reason="this is the computer of its own")
def test_on_a_computer_of_its_own():
    if not Path("/dev/net/tun").exists():
        pytest.skip("needs /dev/net/tun: tools/kd test")
    words = ["unshare", "-Urnm", sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", "-s"]
    done = subprocess.run(
        [*words, __file__],
        env={**os.environ, "KD_FAKE_COMPUTER": "1"},
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    print(done.stdout + done.stderr)
    assert done.returncode == 0, done.stdout[-20000:] + done.stderr[-5000:]


@pytest.fixture(scope="module")
def computer(tmp_path_factory):
    started = there.make(tmp_path_factory.mktemp("computer"))
    router = ["nsenter", "-t", str(started[0].pid), "-n"]
    # Counts what arrives there for anywhere but the site, whatever becomes of it.
    rules = f"""table inet seen {{ chain arriving {{ type filter hook prerouting priority 0;
        ip daddr != {there.THERE4} counter
        ip6 daddr != {there.THERE6} meta l4proto {{ tcp, udp }} counter
    }}
    }}"""
    subprocess.run([*router, "nft", "-f", "-"], input=rules, text=True, check=True)
    yield router
    for process in started:
        process.kill()
        process.wait()


class Site:
    def __init__(self, router: list[str], folder: Path) -> None:
        self.router, self.log = router, folder / "requests"
        self.log.write_text("")
        self.server: subprocess.Popen | None = None

    def serve(self, *words: str) -> None:
        command = [*self.router, sys.executable, "-c", SERVER, str(self.log), *words]
        self.server = subprocess.Popen(command, stdout=subprocess.PIPE)
        assert self.server.stdout.readline() == b"ready\n"

    def asked(self) -> list[str]:
        return self.log.read_text().splitlines()

    def wait(self, path: str, timeout: float = 60) -> None:
        waited(lambda: f"{SITE} {path}" in self.asked(), f"a request for {path}", timeout)

    def elsewhere(self) -> int:
        """Packets that left for anywhere else."""
        said = subprocess.run(
            [*self.router, "nft", "list", "table", "inet", "seen"], capture_output=True, text=True, check=True
        ).stdout
        return sum(int(words.split()[0]) for words in said.split("counter packets ")[1:])


@pytest.fixture
def site(computer, tmp_path):
    made = Site(computer, tmp_path)
    yield made
    made.server.kill()
    made.server.wait()


@pytest.fixture
def desk():
    with Desk(gpu=RENDER_NODE.exists()) as it:
        yield it


@pytest.fixture
def home(tmp_path, desk):
    home = test_launch.Home(tmp_path, desk)
    home.names, home.none = tmp_path / "names", tmp_path / "none"
    home.names.write_text("")
    watched = WATCHED.format(asked=str(home.names), none=str(home.none))
    text = home.helper.read_text().replace("sys.exit(daemon.serve", watched + "sys.exit(daemon.serve")
    home.helper.write_text(text)
    home.install(WEB)
    return home


def command(desk: Desk, *words: str) -> str:
    done = subprocess.run(
        ["kite-droid", *words],
        env=desk.programs.environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return done.stdout + done.stderr


def processes(word: str) -> list[int]:
    """The processes of Android in a box started with this word. Android renames them, so the word is looked
    for in the command of `bwrap`, their parent."""
    found = []
    for name in os.listdir("/proc"):
        try:
            if not name.isdigit() or not os.readlink(f"/proc/{name}/exe").endswith("app_process64"):
                continue
            parent = Path(f"/proc/{name}/stat").read_text().rsplit(")", 1)[1].split()[1]
            if word.encode() in Path(f"/proc/{parent}/cmdline").read_bytes().split(b"\0"):
                found.append(int(name))
        except OSError:
            continue
    return found


def drawing() -> list[int]:
    return processes("--child")


def running() -> list[int]:
    return processes("--app")


def waited(condition, what: str, timeout: float) -> None:
    """As `wait_for`, with a time of its own: a page takes longer than a window."""
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, f"waited {timeout} s for {what}"
        time.sleep(0.05)


def interfaces(pid: int) -> list[str]:
    lines = Path(f"/proc/{pid}/net/dev").read_text().splitlines()[2:]
    return [line.split(":")[0].strip() for line in lines]


def mounted(pid: int) -> list[str]:
    return [line.split()[4] for line in Path(f"/proc/{pid}/mountinfo").read_text().splitlines()]


def files(pid: int) -> list[str]:
    found = []
    for name in os.listdir(f"/proc/{pid}/fd"):
        try:
            found.append(os.readlink(f"/proc/{pid}/fd/{name}"))
        except OSError:
            pass
    return found


def ticks(pids: list[int]) -> int:
    """Processor time used so far, in hundredths of a second."""
    said = [Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split() for pid in pids]
    return sum(int(words[11]) + int(words[12]) for words in said)


def memory(pid: int) -> int:
    lines = Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()
    return next(int(line.split()[1]) // 1024 for line in lines if line.startswith("Pss:"))


def opened(home, desk, site) -> Person:
    home.start_helper()
    home.open_entry(APP)
    person = Person(desk)
    site.wait("/ran")
    person.find_text("script 42", 30)
    return person


@inside
def test_a_page_works_and_nothing_else_is_asked_for(home, desk, site):
    site.serve()
    begun = time.monotonic()
    person = opened(home, desk, site)
    print(f"the page was there after {time.monotonic() - begun:.1f} s")
    person.find_text("Send")
    screen = person.wait_still()
    reds = sum(screen.pixels[at : at + 3] == b"\xff\x00\x00" for at in range(0, len(screen.pixels), 3))
    assert reds > 120 * 60 // 2, reds
    person.press("Send")
    site.wait("/sent?q=abc")
    time.sleep(10)
    app, [child] = running(), drawing()
    before = ticks([*app, child])
    time.sleep(5)
    idle = ticks([*app, child]) - before
    print(f"idle for 5 s: {idle * 10} ms of processor time")
    print(f"PSS: app {memory(app[0])} MB, drawing {memory(child)} MB")
    # A hidden desktop without a chip draws on the processor; nothing at all is the aim.
    assert idle < 25, "a still page is being drawn again and again"
    assert {line.split()[0] for line in site.asked()} == {SITE}, site.asked()
    assert set(home.names.read_text().split()) == {"web.test"}, home.names.read_text()
    assert site.elsewhere() == 0
    # The web view did try: without the refusal the question would have gone out.
    turned_away = home.names.with_name("names.refused").read_text().split()
    assert "content-autofill.googleapis.com" in turned_away


@inside
def test_the_drawing_process_has_nothing_of_the_apps(home, desk, site):
    site.serve()
    opened(home, desk, site)
    [app], [child] = running(), drawing()
    # Each of these shows on the app, so that its absence means something.
    assert len(interfaces(app)) > 1 and interfaces(child) == ["lo"]
    data = f"/data/user/0/{APP}"
    assert data in mounted(app) and not [place for place in mounted(child) if place.startswith("/data/user")]
    assert not [place for place in mounted(child) if "base.apk" in place or place.startswith("/host/")]
    for socket in (box.LINK, f"/dev/socket/{box.NAMES}"):
        assert Path(f"/proc/{app}/root{socket}").is_socket(), socket
        assert not Path(f"/proc/{child}/root{socket}").exists(), socket
    held = files(child)
    assert not [one for one in held if "kite-droid/apps" in one or "/dev/dri" in one]
    # What it holds of the app's folder, the app handed over: memory the two share, in a file that has no
    # name any more.
    for one in [one for one in held if "/data/user" in one]:
        assert one.startswith(f"{data}/cache/WebView/.org.chromium.") and one.endswith(" (deleted)"), one


@inside
@pytest.mark.parametrize("end", ["stop", "now", "crash", "helper"])
def test_the_drawing_process_ends_with_its_app(home, desk, site, end):
    site.serve()
    opened(home, desk, site)
    assert drawing()
    if end == "crash":
        os.kill(running()[0], signal.SIGKILL)
    elif end == "helper":
        os.kill(desk.pid_of("helper"), signal.SIGKILL)
    else:
        command(desk, "stop", *(["--now"] if end == "now" else []), APP)
    waited(lambda: not drawing() and not running(), "both processes to end", 20)


@inside
def test_its_crash_does_not_end_the_app(home, desk, site):
    site.serve()
    opened(home, desk, site)
    [app], [child] = running(), drawing()
    os.kill(child, signal.SIGKILL)
    waited(lambda: "drawing process gone" in command(desk, "logs", APP), "the web view to be told", 20)
    time.sleep(2)
    assert running() == [app] and not drawing()


@inside
def test_a_page_that_hangs_holds_up_nothing_but_itself(home, desk, site):
    site.serve("hang")
    home.start_helper()
    home.open_entry(APP)
    site.wait("/ran")
    time.sleep(2)
    [child] = drawing()
    # An idle page uses nothing. On a busy computer a hanging one gets less than a whole processor.
    before = ticks([child])
    waited(lambda: ticks([child]) - before > 50, "the page to hang", 10)
    # The app and the helper still answer.
    command(desk, "stop", APP)
    waited(lambda: not drawing() and not running(), "the app to close", 20)


@inside
def test_without_a_drawing_process_no_page_is_drawn(home, desk, site):
    home.none.touch()
    site.serve()
    home.start_helper()
    home.open_entry(APP)
    waited(lambda: "no second process" in command(desk, "logs", APP), "the refusal", 60)
    time.sleep(5)
    assert f"{SITE} /ran" not in site.asked() and not drawing()
    with pytest.raises(LookupError):
        Person(desk).find_text("Send", 3)
