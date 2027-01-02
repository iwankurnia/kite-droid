"""Fetching and unpacking Android (M9.2), with made-up images on a made-up server: broken and hostile ones
are refused and leave nothing behind, and each protection is seen to matter.

Runs where apps' boxes can be made, as the tools run in one of their own.
"""

import contextlib
import dataclasses
import fcntl
import hashlib
import http.server
import io
import os
import signal
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))
from kitedroid import cli, fetch, images, paths
from kitedroid.paths import Problem

pytestmark = pytest.mark.in_android

KEPT = {
    "system/build.prop",
    "system/lib64/libx.so",
    "apex/apex-info-list.xml",
    "apex/com.example.mod/etc/settings",
    "product/app/webview/webview.apk",
}


def run(*words: str) -> None:
    subprocess.run(words, check=True, capture_output=True)


def put(folder: Path, files: dict) -> Path:
    """`files`: a name to its bytes, or to where a link points."""
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.symlink_to(content)
    return folder


def erofs(folder: Path, out: Path) -> bytes:
    run("mkfs.erofs", str(out), str(folder))
    return out.read_bytes()


def ext4(folder: Path, out: Path, size: str = "2M") -> bytes:
    run("mke2fs", "-q", "-t", "ext4", "-O", "^metadata_csum,^has_journal", "-d", str(folder), str(out), size)
    return out.read_bytes()


def module(work: Path, files: dict) -> bytes:
    payload = ext4(put(work / "module", files), work / "payload.img")
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("apex_payload.img", payload)
    return packed.getvalue()


def made_up(
    work: Path, system: dict | None = None, inside: dict | None = None, view: bytes = b"view"
) -> dict:
    """The two images of a small Android."""
    work.mkdir()
    files = {
        "system/build.prop": b"ro.x=1\n",
        "system/lib64/libx.so": b"library",
        "system/lib64/unlisted.so": b"not ours",
        "system/bin/tool": "/system/lib64/libx.so",
        "system/apex/com.example.mod.apex": module(work, inside or {"etc/settings": b"s", "app/a.apk": b"a"}),
        "init": "/system/bin/init",
    }
    return {
        "system": erofs(put(work / "system", files | (system or {})), work / "system.img"),
        "product": erofs(put(work / "product", {"app/webview/webview.apk": view}), work / "product.img"),
    }


class Server(http.server.ThreadingHTTPServer):
    """Gives parts of one zip archive; may cut the first answer short, once."""

    daemon_threads = True

    def __init__(self, content: dict):
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in content.items():
                archive.writestr(f"IMAGES/{name}.img", data)
        self.data, self.cut, self.asked = packed.getvalue(), False, []
        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def about(self, content: dict) -> fetch.Android:
        """What android.toml would pin for `content`."""
        with zipfile.ZipFile(io.BytesIO(self.data)) as archive:
            packed = {name: archive.getinfo(f"IMAGES/{name}.img").compress_size for name in content}
        parts = {
            name: dataclasses.replace(
                fetch.pins().parts[name],
                url=f"http://127.0.0.1:{self.server_address[1]}/build.zip",
                via="",
                sha256=hashlib.sha256(data).hexdigest(),
                size=len(data),
                packed=packed[name],
            )
            for name, data in content.items()
        }
        return fetch.Android("made up", "127.0.0.1", "none", parts)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.lstrip("/").isdigit():
            self.send_error(int(self.path.lstrip("/")))
            return
        first, last = (int(one) for one in self.headers["Range"].removeprefix("bytes=").split("-"))
        data = self.server.data[first : last + 1]
        self.server.asked.append(len(data))
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {first}-{last}/{len(self.server.data)}")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        # The archive's list, at its end, is left whole: the break is in a file's own bytes.
        if self.server.cut and len(data) > 300 and last < len(self.server.data) - 1:
            self.server.cut = False
            data = data[: len(data) // 2]
        self.wfile.write(data)

    def log_message(self, *_):
        pass


@pytest.fixture
def serve():
    servers = []

    def start(content: dict) -> Server:
        servers.append(Server(content))
        return servers[-1]

    yield start
    for server in servers:
        server.shutdown()


def install(android: Path, about: fetch.Android, say=lambda _: None, **more) -> bool:
    return images.install(android, about, say, keep=KEPT, secure=False, needed=0, **more)


def left(android: Path) -> list[str]:
    """Everything under the folder but the lock."""
    found = (path.relative_to(android).as_posix() for path in android.rglob("*"))
    return sorted(name for name in found if name not in ("lock", "fetched"))


def files_of(android: Path) -> set[str]:
    tree = (android / "current").resolve()
    return {
        p.relative_to(tree).as_posix()
        for p in tree.rglob("*")
        if p.is_file() and not p.is_symlink() and p.name != "build"
    }


def test_only_the_listed_files_are_kept(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    android = tmp_path / "android"
    assert install(android, server.about(content))
    assert files_of(android) == KEPT
    assert os.readlink(android / "current/system/bin/tool") == "/system/lib64/libx.so"
    assert not (android / "download").exists()
    assert not list(android.rglob("*.img")) and not list(android.rglob("*.apex"))
    assert not install(android, server.about(content)), "there already"


def test_a_broken_connection_is_gone_on_from(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    server.cut = True
    assert install(tmp_path / "android", server.about(content))
    assert files_of(tmp_path / "android") == KEPT


def test_a_wrong_byte_is_removed_and_never_unpacked(tmp_path, serve, monkeypatch):
    content = made_up(tmp_path / "w")
    about = serve(content).about(content)
    about.parts["system"] = dataclasses.replace(about.parts["system"], sha256="0" * 64)
    unpacked = []
    monkeypatch.setattr(images, "extract", lambda *words: unpacked.append(words))
    with pytest.raises(Problem, match="not what is pinned"):
        install(tmp_path / "android", about)
    assert unpacked == []
    assert not list((tmp_path / "android").rglob("*.img*"))
    assert not (tmp_path / "android/current").exists()


def test_a_server_file_of_another_size_is_not_fetched(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    about = server.about(content)
    about.parts["system"] = dataclasses.replace(
        about.parts["system"], packed=about.parts["system"].packed - 1
    )
    with pytest.raises(Problem, match="not the size that is pinned"):
        install(tmp_path / "android", about)
    assert not list((tmp_path / "android").rglob("*.img*"))


def test_only_https_is_spoken_also_after_a_redirect(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    with pytest.raises(Problem, match="not an https address"):
        fetch.download(server.about(content).parts["system"], tmp_path / "d", secure=True)
    assert server.asked == []
    with pytest.raises(Problem, match="not an https address"):
        fetch._Redirects().redirect_request(None, None, 302, "", {}, "http://example.invalid/x")


@pytest.mark.parametrize(
    "system, inside, why",
    [
        ({"system/etc/out": "../../../../etc/passwd"}, None, "leads out"),
        ({"system/etc/out": "/etc/passwd"}, None, "leads out"),
        ({"system/etc/a": ".", "system/etc/out": "a/a/../../.."}, None, "leads out"),
        ({"system/etc/new\nline": "nowhere"}, None, "bad name"),
        ({}, {"etc/settings": b"s", "etc/out": "../../../.."}, "leads out"),
        ({"system/lib64": "/system/etc", "system/etc/libx.so": b"x"}, None, "lack|leads out"),
    ],
)
def test_a_hostile_image_is_refused(tmp_path, serve, system, inside, why):
    """Even with checksums that match it, as if the pins themselves were bad."""
    work = tmp_path / "w"
    if "system/lib64" in system:
        # A folder that is a link: the listed file behind it must not count.
        work.mkdir()
        inner = module(work, {"etc/settings": b""})
        files = {"system/build.prop": b"", "system/apex/com.example.mod.apex": inner}
        content = {
            "system": erofs(put(work / "system", files | system), work / "system.img"),
            "product": erofs(put(work / "product", {"app/webview/webview.apk": b"v"}), work / "product.img"),
        }
    else:
        content = made_up(work, system, inside)
    server = serve(content)
    with pytest.raises(Problem, match=why):
        install(tmp_path / "android", server.about(content))
    assert not (tmp_path / "android/current").exists()
    assert list((tmp_path / "android/fetched").iterdir()) == []


def escaping(work: Path) -> Path:
    """An ext4 image with a file whose name is `../escaped`."""
    image = work / "bad.img"
    data = ext4(put(work / "in", {"aa_escaped": b"out"}), image)
    assert data.count(b"aa_escaped") == 1
    image.write_bytes(data.replace(b"aa_escaped", b"../escaped"))
    return image


def test_the_sandbox_is_what_holds_a_name_that_leads_out(tmp_path):
    image = escaping(tmp_path)
    # Without it the tool writes beside the folder it was given.
    (tmp_path / "bare/out").mkdir(parents=True)
    run("debugfs", "-R", f'rdump / "{tmp_path / "bare/out"}"', str(image))
    assert (tmp_path / "bare/escaped").read_bytes() == b"out"
    (tmp_path / "boxed").mkdir()
    with pytest.raises(Problem):
        images.extract(image, tmp_path / "boxed/out")
    assert os.listdir(tmp_path / "boxed") == ["out"]


def test_the_one_in_use_stays_when_the_next_fails(tmp_path, serve):
    android = tmp_path / "android"
    first = made_up(tmp_path / "w1")
    assert install(android, serve(first).about(first))
    before = os.readlink(android / "current")
    second = made_up(tmp_path / "w2", {"system/etc/out": "/etc"}, view=b"newer")
    with pytest.raises(Problem):
        install(android, serve(second).about(second))
    assert os.readlink(android / "current") == before and files_of(android) == KEPT
    third = made_up(tmp_path / "w3", view=b"newer still")
    assert install(android, serve(third).about(third))
    assert (android / "current/product/app/webview/webview.apk").read_bytes() == b"newer still"
    assert len(os.listdir(android / "fetched")) == 1


def test_a_cancel_leaves_nothing(tmp_path, serve):
    content = made_up(tmp_path / "w")

    def say(what: str) -> None:
        if "modules" in what:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        install(tmp_path / "android", serve(content).about(content), say)
    assert left(tmp_path / "android") == []


def test_after_a_kill_the_next_start_is_clean(tmp_path, serve):
    content = made_up(tmp_path / "w")
    about = serve(content).about(content)
    android = tmp_path / "android"
    child = os.fork()
    if not child:
        with contextlib.suppress(BaseException):
            install(android, about, lambda what: "web view" in what and os.kill(os.getpid(), signal.SIGKILL))
        os._exit(1)
    assert os.waitpid(child, 0)[1] == signal.SIGKILL
    assert list((android / "fetched").iterdir()), "something was half made"
    assert install(android, about)
    assert files_of(android) == KEPT and len(os.listdir(android / "fetched")) == 1


def test_a_full_disk_leaves_nothing(serve, tmp_path):
    disk = Path("/tiny")
    if not disk.is_dir():
        pytest.skip("no small disk here")
    content = made_up(tmp_path / "w", view=os.urandom(16 * 1024 * 1024))
    about = serve(content).about(content)
    android = disk / "android"
    try:
        with pytest.raises(Problem, match="not enough room"):
            install(android, about)
        assert left(android) == []
        with pytest.raises(Problem, match="not enough room"):
            images.install(android, about, lambda _: None, keep=KEPT, secure=False)
    finally:
        images.remove(android)
        (android / "lock").unlink(missing_ok=True)


def test_a_copy_the_person_has(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    about = server.about(content)
    archive = tmp_path / "build.zip"
    archive.write_bytes(server.data)
    assert install(tmp_path / "a1", about, given=archive)
    assert install(tmp_path / "a2", about, given=tmp_path / "w")
    assert server.asked == [] and (tmp_path / "w/system.img").read_bytes() == content["system"]
    (tmp_path / "w/product.img").write_bytes(content["product"][:-1] + b"!")
    with pytest.raises(Problem, match="not the Android"):
        install(tmp_path / "a3", about, given=tmp_path / "w")
    assert not (tmp_path / "a3/current").exists()


def test_removing_waits_for_apps(tmp_path, serve):
    content = made_up(tmp_path / "w")
    android = tmp_path / "android"
    install(android, serve(content).about(content))
    (android / "made/x").mkdir(parents=True)
    with open(android / "made/x/hold", "w") as hold:
        fcntl.flock(hold, fcntl.LOCK_SH)
        with pytest.raises(Problem, match="app is running"):
            images.remove(android)
    assert images.remove(android)
    assert left(android) == []


def test_nothing_is_fetched_without_a_yes(tmp_path, monkeypatch):
    where = paths.find({"HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "data")})
    called = []
    monkeypatch.setattr(images, "install", lambda *words: called.append(words) or True)
    with pytest.raises(Problem, match="nobody can be asked"):
        cli.get_android(where, yes=False, as_json=True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "")
    assert not cli.get_android(where, yes=False, as_json=False)
    monkeypatch.setattr(cli, "_metered", lambda: True)
    # `--yes` is no yes to a metered connection.
    with pytest.raises(Problem, match="metered"):
        cli.get_android(where, yes=True, as_json=True)
    assert called == []
    monkeypatch.setattr("builtins.input", lambda _: "y")
    assert cli.get_android(where, yes=False, as_json=False) and len(called) == 1


def gone(about: fetch.Android, url_of: Server, how: str) -> fetch.Android:
    """`about`, but of a build that the server has no more: `how` is the address that it was at."""
    parts = {
        name: dataclasses.replace(part, url=f"http://127.0.0.1:{url_of.server_address[1]}/{how}")
        for name, part in about.parts.items()
    }
    return dataclasses.replace(about, name=f"gone {how}", parts=parts)


def first(android: Path, builds: list, said: list, **more) -> bool:
    return images.install_first(android, builds, said.append, keep=KEPT, secure=False, needed=0, **more)


@pytest.mark.parametrize("how", ["404", "410"])
def test_a_build_that_is_gone_gives_the_next(tmp_path, serve, how):
    content = made_up(tmp_path / "w")
    server = serve(content)
    about = server.about(content)
    said = []
    assert first(tmp_path / "android", [gone(about, server, how), about], said)
    assert files_of(tmp_path / "android") == KEPT
    assert any("no longer at Google" in one for one in said)


def test_when_all_builds_are_gone_it_says_so_and_keeps_what_is_here(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    about = server.about(content)
    android = tmp_path / "android"
    assert install(android, about)
    other = made_up(tmp_path / "v", view=b"another")
    newer = serve(other).about(other)
    with pytest.raises(Problem, match="none of the builds.*--from"):
        first(android, [gone(newer, server, "404"), gone(newer, server, "410")], [])
    assert files_of(android) == KEPT
    assert not (android / "download").exists()


def test_a_wrong_checksum_never_gives_the_next(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    about = server.about(content)
    wrong = dict(about.parts, system=dataclasses.replace(about.parts["system"], sha256="0" * 64))
    with pytest.raises(Problem, match="not what is pinned"):
        first(tmp_path / "android", [dataclasses.replace(about, parts=wrong), about], [])
    assert not (tmp_path / "android/current").exists()


def test_a_copy_of_an_older_build_is_taken_as_that(tmp_path, serve):
    content = made_up(tmp_path / "w")
    server = serve(content)
    about = server.about(content)
    newer = dict(about.parts, system=dataclasses.replace(about.parts["system"], size=1))
    copy = tmp_path / "copy"
    copy.mkdir()
    for name, data in content.items():
        (copy / f"{name}.img").write_bytes(data)
    builds = [dataclasses.replace(about, parts=newer), about]
    assert first(tmp_path / "android", builds, [], given=copy)


def test_an_older_android_is_noticed(tmp_path, serve, monkeypatch):
    content = made_up(tmp_path / "w")
    about = dataclasses.replace(serve(content).about(content), build="5")
    android = tmp_path / "android"
    assert not images.older(tmp_path / "ours", android)
    assert install(android, about)
    monkeypatch.setattr(images, "listed", lambda: KEPT)
    monkeypatch.setattr(fetch, "builds", lambda: [about])
    assert not images.older(tmp_path / "ours", android)
    for named, older in (("6", True), ("4", False)):
        parts = dict(about.parts, system=dataclasses.replace(about.parts["system"], sha256="1" * 64))
        monkeypatch.setattr(
            fetch, "builds", lambda p=parts, n=named: [dataclasses.replace(about, parts=p, build=n)]
        )
        assert images.older(tmp_path / "ours", android) == older
