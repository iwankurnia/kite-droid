"""What leaves an app and what comes to it (M4.5), without a desktop: addresses, names, copies, the person's
press and what a desktop entry offers. Each refusal beside the same thing with the protection taken away."""

import json
import os
import sys
from collections import deque
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

from kitedroid import desktop_entry, incoming, messages, outward
from kitedroid.door import opening
from kitedroid.door.files import Files
from kitedroid.door.store import Store
from kitedroid.door.trash import Wastebasket
from kitedroid.paths import Problem


@pytest.mark.parametrize(
    "uri",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "intent://x",
        "content://a/b",
        "vnd.unknown:1",
        "data:text/html,x",
        "https:example.org",
        "https:///nowhere",
        "http://a b",
        "http://a\nb",
        "example.org",
        "",
        "https://" + "a" * opening.URI_AT_MOST,
    ],
)
def test_only_listed_schemes_in_one_line_go_out(uri):
    assert opening.address(uri) is None


def test_without_the_list_of_schemes_such_an_address_would_go_out(monkeypatch):
    monkeypatch.setattr(opening, "SCHEMES", (*opening.SCHEMES, "file"))
    assert opening.address("file:///etc/passwd") == "file:///etc/passwd"


def test_what_goes_out_is_the_address_as_it_was():
    for uri in ("https://example.org/a?b=$(x)&c='", "mailto:a@example.org", "tel:+1", "geo:1,2"):
        assert opening.address(uri) == uri
    assert opening.address("HTTPS://Example.org/A") == "https://Example.org/A"


@pytest.mark.parametrize(
    "fields",
    ["attach=/etc/passwd", "ATTACH=x", "%61ttach=x", "attachment=x", "a", "?attach=x", ";attach=x"],
)
def test_a_mail_address_attaches_nothing(fields):
    assert opening.address(f"mailto:a@example.org?{fields}") == "mailto:a@example.org"
    asked = opening.address(f"mailto:a@example.org?subject=Hello%20you&{fields}&body=1")
    assert asked == "mailto:a@example.org?subject=Hello%20you&body=1"


def test_names_are_cleaned_and_what_a_desktop_runs_does_not_leave():
    assert opening.clean_name("../../.bashrc.txt", "") == "bashrc.txt"
    assert opening.clean_name("a\nb\x1b.PNG", "") == "ab.png"
    assert opening.clean_name("photo", "image/jpeg") == "photo.jpg"
    assert len(opening.clean_name("ü" * 400 + ".pdf", "").encode()) <= 110
    for name in ("x.desktop", "x.sh", "x.py", "x.AppImage", "x.html", "x.svg", "x.apk", "x.docm", "x", "x."):
        assert opening.clean_name(name, "application/x-desktop") is None, name


def handle(tmp_path: Path, content: bytes) -> int:
    file = tmp_path / "given"
    file.write_bytes(content)
    return os.open(file, os.O_RDONLY)


def test_a_copy_is_read_only_in_a_folder_of_its_own_and_goes_after_a_day(tmp_path):
    copies = opening.Copies(tmp_path / "out")
    first = copies.take(handle(tmp_path, b"one"), "note.txt", "text/plain")
    second = copies.take(handle(tmp_path, b"two"), "note.txt", "text/plain")
    assert (first.read_bytes(), second.read_bytes()) == (b"one", b"two")
    assert first.parent != second.parent and first.stat().st_mode & 0o777 == 0o400
    copies.sweep(first.stat().st_mtime + opening.KEEP_SECONDS - 60)
    assert first.exists()
    copies.sweep(second.stat().st_mtime + opening.KEEP_SECONDS + 60)
    assert list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize("content", [b"#!/bin/sh\n", b"\x7fELF...", b"[Desktop Entry]\n"])
def test_a_program_does_not_leave_under_any_name(tmp_path, monkeypatch, content):
    copies = opening.Copies(tmp_path / "out")
    with pytest.raises(opening.Refused):
        copies.take(handle(tmp_path, content), "harmless.txt", "text/plain")
    monkeypatch.setattr(opening, "PROGRAMS", ())
    assert copies.take(handle(tmp_path, content), "harmless.txt", "text/plain").read_bytes() == content


def test_a_pipe_a_huge_file_and_too_much_in_all_are_refused(tmp_path, monkeypatch):
    copies = opening.Copies(tmp_path / "out")
    end, other = os.pipe()
    with pytest.raises(opening.Refused):
        copies.take(end, "a.txt", "")
    os.close(other)
    monkeypatch.setattr(opening, "FILE_AT_MOST", 3)
    with pytest.raises(opening.Refused):
        copies.take(handle(tmp_path, b"four"), "a.txt", "")
    monkeypatch.setattr(opening, "FILE_AT_MOST", 100)
    monkeypatch.setattr(opening, "ALL_AT_MOST", 7)
    copies.take(handle(tmp_path, b"four"), "a.txt", "")
    with pytest.raises(opening.Refused):
        copies.take(handle(tmp_path, b"four"), "b.txt", "")
    monkeypatch.setattr(opening, "ALL_AT_MOST", 100)
    copies.take(handle(tmp_path, b"four"), "b.txt", "")


class Desktop:
    def __init__(self):
        self.opened = []

    def open_uri(self, uri):
        self.opened.append(uri)

    def open_file(self, path):
        self.opened.append(path.name)


def asker(tmp_path: Path, share=lambda shared: True):
    now = [100.0]
    desktop = Desktop()

    def run(job, done):
        done(job())
        return True

    it = outward.Outward(opening.Copies(tmp_path / "out"), run, desktop, share, lambda: now[0])

    def ask(do="open-uri", uri="https://example.org/", **more) -> dict:
        answers = []
        it.take(messages.OutwardRequest(1, do, uri, **more), answers.append)
        return answers[0]

    return it, desktop, now, ask


def test_one_recent_press_opens_one_thing(tmp_path):
    it, desktop, now, ask = asker(tmp_path)
    assert not ask()["ok"]
    it.pressed()
    now[0] += outward.PRESS_SECONDS + 0.1
    assert not ask()["ok"]
    it.pressed()
    assert ask()["ok"]
    assert not ask()["ok"]
    assert desktop.opened == ["https://example.org/"]


def test_without_the_rule_of_the_press_an_app_could_open_at_any_time(tmp_path, monkeypatch):
    monkeypatch.setattr(outward.Outward, "_spend", lambda self: True)
    _, desktop, _, ask = asker(tmp_path)
    assert ask()["ok"] and ask()["ok"]
    assert len(desktop.opened) == 2


def test_a_refused_request_closes_its_files_and_an_open_share_window_takes_no_second(tmp_path):
    it, _, _, _ = asker(tmp_path, share=lambda shared: False)
    for pressed in (False, True):
        if pressed:
            it.pressed()
        given = handle(tmp_path, b"x")
        request = messages.OutwardRequest(1, "share", named=(("a.txt", ""),))
        request.files = (given,)
        answers = []
        it.take(request, answers.append)
        assert not answers[0]["ok"]
        with pytest.raises(OSError):
            os.fstat(given)
    assert answers[0]["why"] == "something is being shared already"


def test_requests_are_read_strictly(tmp_path):
    def parse(waiting, **about):
        return messages.parse(json.dumps({"id": 1, **about}).encode(), deque(waiting))

    request = parse([7], do="share", text="hi", files=[{"name": "a.png", "mime": "image/png"}])
    assert (request.named, request.files) == ((("a.png", "image/png"),), (7,))
    for about in (
        {"do": "open-file", "name": "a"},
        {"do": "share", "files": [{}] * 17},
        {"do": "share", "text": "x" * (messages.SHARED_AT_MOST + 1)},
        {"do": "open-uri", "uri": 5},
    ):
        with pytest.raises(messages.BadMessage):
            parse([], **about)


def test_the_entry_takes_types_and_no_link_until_the_person_says_so():
    info = {
        "label": "X\nExec=rm",
        "opens": ["image/*", "text/plain", "*/*", "x-scheme-handler/http", "inode/directory", "a/b;c/d"],
        "links": ["mailto", "evil", "https"],
    }
    written = desktop_entry.render("org.a.b", info)
    assert "x-scheme-handler" not in written
    [types] = [line for line in written.splitlines() if line.startswith("MimeType=")]
    assert types == ("MimeType=image/jpeg;image/png;image/gif;image/webp;image/bmp;text/plain;")
    assert [line for line in written.splitlines() if line.startswith("Exec")] == [
        "Exec=kite-droid run org.a.b %U",
        "Exec=kite-droid settings org.a.b",
    ]
    asked = desktop_entry.render("org.a.b", info, links=True)
    assert "x-scheme-handler/https;x-scheme-handler/mailto;" in asked and "evil" not in asked
    assert "Exec=kite-droid run org.a.b\n" in desktop_entry.render("org.a.b", {"label": "x"})


def test_saving_writes_over_nothing(tmp_path):
    (tmp_path / "to").mkdir()
    (tmp_path / "to/a.txt").write_text("old")
    (tmp_path / "a.txt").write_text("new")
    opening.copy_into(str(tmp_path / "to"), [tmp_path / "a.txt"])
    assert (tmp_path / "to/a.txt").read_text() == "old"
    assert (tmp_path / "to/a (2).txt").read_text() == "new"


def test_the_command_line_takes_files_and_listed_links(tmp_path):
    file = tmp_path / "a b%.txt"
    file.write_text("x")
    assert incoming.words([str(file), file.as_uri(), "mailto:a@example.org"]) == [
        {"path": str(file)},
        {"path": str(file)},
        {"uri": "mailto:a@example.org"},
    ]
    for word in ("ftp://x/y", "file://far/etc/hostname", str(tmp_path), "https://a b"):
        with pytest.raises(Problem):
            incoming.words([word])


def test_a_file_in_a_hidden_place_is_not_handed_over_unless_it_is_our_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    files = Files(
        Store(tmp_path / "kept.json"),
        "x",
        str,
        Wastebasket(tmp_path / "data", []),
        reserved=(str(tmp_path / "own"),),
    )
    for name in ("note.txt", ".bashrc", ".config/a.txt", "bin/tool.txt", "own/a.txt"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    given = files.offer(str(tmp_path / "note.txt"), False)
    assert given and not given["write"]
    for name in (".bashrc", ".config/a.txt", "bin/tool.txt", "own/a.txt"):
        assert files.offer(str(tmp_path / name), True) is None, name
        assert files.offer(str(tmp_path / name), False, ours=True), name


def test_the_settings_window_opens_after_a_press_alone(tmp_path):
    it, _, _, ask = asker(tmp_path)
    opened = []
    it.settings = lambda: opened.append(True) or True
    assert not ask("open-settings", "")["ok"] and not opened
    it.pressed()
    assert ask("open-settings", "")["ok"] and opened == [True]
    assert not ask("open-settings", "")["ok"] and opened == [True]


def test_a_file_that_turns_into_a_program_while_it_is_looked_at_does_not_leave(tmp_path, monkeypatch):
    given = handle(tmp_path, b"only words")
    copies = opening.Copies(tmp_path / "out")
    # Called after the first look at the file and before the copy of it.
    monkeypatch.setattr(copies, "sweep", lambda: (tmp_path / "given").write_bytes(b"#!/bin/sh\n"))
    with pytest.raises(opening.Refused, match="does not leave"):
        copies.take(given, "note.txt", "text/plain")
    assert list((tmp_path / "out").iterdir()) == []
