"""`platform/fetch.py` against a small server of our own: parts of files, broken downloads, wrong pins."""

import contextlib
import hashlib
import http.server
import importlib.util
import io
import json
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Loaded by path: `platform` is also a module of Python's own (T49).
spec = importlib.util.spec_from_file_location("kd_fetch", ROOT / "platform/fetch.py")
fetch = importlib.util.module_from_spec(spec)
sys.modules["kd_fetch"] = fetch
spec.loader.exec_module(fetch)

CONTENT = bytes(range(256)) * 4000


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.files: dict[str, bytes] = {}
        self.asked: list[tuple[str, str | None]] = []
        self.ranges = True
        # Break the next download of at least this many bytes after half of it.
        self.break_above: int | None = None

    def address(self, path: str) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}{path}"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *words):
        pass

    def do_GET(self):
        server = self.server
        wanted = self.headers.get("Range")
        server.asked.append((self.path, wanted))
        if self.path not in server.files:
            self.send_error(404)
            return
        data = server.files[self.path]
        start, end = 0, len(data) - 1
        if wanted and server.ranges:
            first, _, last = wanted.removeprefix("bytes=").partition("-")
            start, end = int(first), min(int(last), end)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        else:
            self.send_response(200)
        body = data[start : end + 1]
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if server.break_above is not None and len(body) >= server.break_above:
            server.break_above = None
            body = body[: len(body) // 2]
            self.close_connection = True
        self.wfile.write(body)


def zipped(entries: dict[str, bytes], method: int = zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return out.getvalue()


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.server = Server()
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.server.files["/part"] = CONTENT

    def part(self, data: bytes = CONTENT, path: str = "/part", **other) -> "fetch.Part":
        fields = {
            "name": "some.part",
            "url": self.server.address(path),
            "file": "kept",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "licence": "MIT",
            "use": "dev",
        }
        return fetch.Part(**{**fields, **other})

    def fetch(self, part) -> bytes:
        with contextlib.redirect_stdout(io.StringIO()):
            fetch.fetch(part, self.folder, pause=0)
        return (self.folder / part.file).read_bytes()

    def left(self) -> list[str]:
        return sorted(path.name for path in self.folder.iterdir())


class DownloadTest(ServerTest):
    def test_a_file(self):
        self.assertEqual(self.fetch(self.part()), CONTENT)
        self.assertEqual(self.left(), ["kept"])

    def test_nothing_is_asked_for_twice(self):
        self.fetch(self.part())
        self.server.asked.clear()
        self.fetch(self.part())
        self.assertEqual(self.server.asked, [])

    def test_goes_on_from_what_is_there(self):
        (self.folder / "kept.part").write_bytes(CONTENT[:1000])
        self.assertEqual(self.fetch(self.part()), CONTENT)
        self.assertEqual(self.server.asked, [("/part", f"bytes=1000-{len(CONTENT) - 1}")])

    def test_a_broken_connection(self):
        self.server.break_above = 1000
        self.assertEqual(self.fetch(self.part()), CONTENT)
        self.assertEqual(self.server.asked[-1][1], f"bytes={len(CONTENT) // 2}-{len(CONTENT) - 1}")

    def test_a_server_that_sends_the_whole_file_again(self):
        self.server.ranges = False
        (self.folder / "kept.part").write_bytes(b"x" * 1000)
        self.assertEqual(self.fetch(self.part()), CONTENT)

    def test_another_file_than_pinned(self):
        part = self.part(sha256="0" * 64)
        with self.assertRaisesRegex(fetch.Problem, r"some\.part: what arrived is not what is pinned"):
            self.fetch(part)
        self.assertEqual(self.left(), [])

    def test_a_file_already_there_that_does_not_match_is_kept(self):
        (self.folder / "kept").write_bytes(b"an old build")
        with self.assertRaisesRegex(fetch.Problem, r"some\.part: .* is not the pinned file"):
            self.fetch(self.part())
        self.assertEqual((self.folder / "kept").read_bytes(), b"an old build")
        self.assertEqual(self.server.asked, [])

    def test_a_server_that_has_nothing(self):
        with self.assertRaisesRegex(fetch.Gone, r"some\.part: the server no longer has it \(404\)"):
            self.fetch(self.part(path="/gone"))
        self.assertEqual(len(self.server.asked), 1)


class MemberTest(ServerTest):
    def archive(self, method: int = zipfile.ZIP_DEFLATED) -> None:
        entries = {"first": b"a" * 5000, "IMAGES/x.img": CONTENT, "last": b"z"}
        self.server.files["/all.zip"] = zipped(entries, method)

    def test_one_file_out_of_an_archive(self):
        for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
            with self.subTest(method=method):
                self.archive(method)
                self.assertEqual(self.fetch(self.part(path="/all.zip", member="IMAGES/x.img")), CONTENT)
                self.assertEqual(self.left(), ["kept"])
                (self.folder / "kept").unlink()

    def test_goes_on_after_a_broken_connection(self):
        self.archive(zipfile.ZIP_STORED)
        self.server.break_above = len(CONTENT)
        self.assertEqual(self.fetch(self.part(path="/all.zip", member="IMAGES/x.img")), CONTENT)

    def test_the_address_comes_from_a_build_page(self):
        self.archive()
        real = json.dumps(self.server.address("/all.zip?key=1&other=2")).replace("&", "\\u0026")
        self.server.files["/all.zip?key=1&other=2"] = self.server.files.pop("/all.zip")
        self.server.files["/view"] = f'<script>{{"artifactUrl":{real},"x":1}}</script>'.encode()
        part = self.part(path="/view", member="IMAGES/x.img", via="build-page")
        self.assertEqual(self.fetch(part), CONTENT)

    def test_mistakes_name_the_part(self):
        self.archive()
        self.server.files["/view"] = b'{"artifactUrl":""}'
        cases = {
            "has no IMAGES/y.img": self.part(path="/all.zip", member="IMAGES/y.img"),
            "bytes, pinned are 3": self.part(path="/all.zip", member="IMAGES/x.img", size=3),
            "Google deletes old builds": self.part(path="/view", via="build-page"),
        }
        for expected, part in cases.items():
            with self.subTest(expected), self.assertRaisesRegex(fetch.Problem, rf"some\.part: .*{expected}"):
                self.fetch(part)


class PinsTest(ServerTest):
    def pins(self, sha256: str, extra: str = "") -> Path:
        path = self.folder / "pins.toml"
        path.write_text(
            f'[android-dev.system]\nurl = "{self.server.address("/part")}"\nfile = "system.img"\n'
            f'sha256 = "{sha256}"\nsize = {len(CONTENT)}\nlicence = "MIT"\nuse = "dev"\n{extra}'
        )
        return path

    def main(self, pins: Path) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fetch.main(["--pins", str(pins), "--into", str(self.folder / "downloads")])
        return code, out.getvalue() + err.getvalue()

    def test_one_changed_digit_stops_with_the_name_of_the_part(self):
        right = hashlib.sha256(CONTENT).hexdigest()
        wrong = ("1" if right[0] == "0" else "0") + right[1:]
        # Both before the file is there and after.
        code, said = self.main(self.pins(wrong))
        self.assertEqual(code, 1)
        self.assertIn("android-dev.system", said)
        self.assertEqual(self.main(self.pins(right))[0], 0)
        code, said = self.main(self.pins(wrong))
        self.assertEqual(code, 1)
        self.assertIn("android-dev.system", said)

    def test_mistakes_in_the_pins(self):
        good = "0" * 64
        cases = {
            "64 hexadecimal digits": ("abc", ""),
            "missing or unknown": (good, 'typo = "x"\n'),
            "only be 'build-page'": (good, 'via = "ftp"\n'),
        }
        for expected, (sha256, extra) in cases.items():
            with self.subTest(expected), self.assertRaisesRegex(fetch.Problem, expected):
                fetch.read_pins(self.pins(sha256, extra))

    def test_a_part_that_is_asked_for_is_left_alone(self):
        pins = self.pins("0" * 64, "asked = true")
        said: list[str] = []
        arguments = ["--pins", str(pins), "--into", str(pins.parent / "into")]
        self.assertEqual(fetch.main(arguments, said.append), 0)
        self.assertEqual(said, [])
        self.assertEqual(fetch.main([*arguments, "--with", "no.such"], said.append), 1)

    def test_the_real_pins(self):
        parts = {part.name: part for part in fetch.read_pins(ROOT / "platform/pins.toml")}
        self.assertEqual(
            sorted(parts),
            [
                "aapt2",
                "android-classes",
                "android-dev.manifest",
                "android-dev.product",
                "android-dev.sbom",
                "android-dev.sdk-image",
                "android-dev.system",
                "apksig",
                "dav1d",
                "ffmpeg",
                "opus",
                "r8",
            ],
        )
        for name, part in parts.items():
            self.assertTrue(part.licence, name)
            self.assertTrue(part.url.startswith("https://"), name)
            # Nothing of Google's ready-made build may go into a release; nor do the tools for our test apps.
            tool = name in ("aapt2", "apksig")
            self.assertEqual(part.use, "dev" if tool or name.startswith("android-dev") else "release", name)


if __name__ == "__main__":
    unittest.main()
