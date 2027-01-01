"""Which of the person's folders an app gets, the index of what is in them, and what a file says of itself."""

import os
import struct
import threading
from pathlib import Path

import pytest

pytest.importorskip("gi")

from kitedroid import box, settings
from kitedroid.door import media, mediainfo, readonly
from kitedroid.paths import Problem

IMAGES = "android.permission.READ_MEDIA_IMAGES"


@pytest.fixture
def home(tmp_path):
    for name in ("Pictures", "Videos", "Music", "Documents", "Downloads"):
        (tmp_path / name).mkdir()
    return tmp_path


def shared(home, allowed, asked, off_limits=lambda path, folder: False):
    return media.shared(dict.fromkeys(allowed, True), asked, lambda kind: str(home / kind), off_limits)


# --- which folders ---


def test_nothing_is_shared_unless_the_person_said_yes_and_the_app_asks(home):
    assert shared(home, [], (IMAGES, media.ALL_FILES)) == []
    assert shared(home, ["pictures", "music"], ()) == []
    assert shared(home, ["music", "documents"], (IMAGES,)) == []
    (one,) = shared(home, ["pictures", "music"], (IMAGES,))
    assert (one.path, one.place, one.write) == (str(home / "Pictures"), "Pictures", False)
    every = shared(home, ["videos", "documents", "downloads"], (media.STORAGE,))
    assert [(one.place, one.write) for one in every] == [
        ("Movies", False),
        ("Documents", False),
        ("Download", False),
    ]
    assert all(one.write for one in shared(home, ["documents"], (media.ALL_FILES,)))


def test_a_folder_that_must_not_be_given_is_not_shared(home):
    refused = lambda path, folder: path.endswith("Pictures")
    assert shared(home, ["pictures"], None)
    assert shared(home, ["pictures"], None, refused) == []


def test_the_folders_are_switched_for_one_app_and_are_off(tmp_path):
    loaded = settings.load(tmp_path / "settings.json")
    assert not any(loaded[name] for name in settings.ONLY_FOR_AN_APP)
    assert set(settings.ONLY_FOR_AN_APP) == set(media.KINDS)


def test_the_box_has_the_shared_folders_and_no_way_to_write_into_one_for_reading(home):
    described = box.Box(
        "org.example.app",
        system=home,
        apex=home,
        prepared=home,
        jar=home,
        libraries=home,
        package={},
        data=None,
        shared={"Pictures": (home / "Pictures", False), "Documents": (home / "Documents", True)},
    )
    words = box._data(described)
    at = words.index(str(home / "Pictures"))
    assert words[at - 1 : at + 2] == ["--ro-bind-try", str(home / "Pictures"), "/data/media/0/Pictures"]
    assert words[words.index(str(home / "Documents")) - 1] == "--bind-try"


# --- a descriptor that names nothing ---


@pytest.mark.parametrize("flags", [os.O_RDWR, os.O_WRONLY | os.O_APPEND, os.O_RDONLY])
def test_a_handed_over_file_names_no_folder_of_the_persons(home, flags):
    file = home / "Documents/mine.txt"
    file.write_text("one")
    held = os.open(file, os.O_RDONLY)
    handle = readonly.reopen(held, flags)
    try:
        # Handed over as it is, it would.
        assert os.readlink(f"/proc/self/fd/{held}") == str(file)
        assert str(home) not in os.readlink(f"/proc/self/fd/{handle}")
        if flags != os.O_RDONLY:
            os.write(handle, b"two")
            assert file.read_text() == ("onetwo" if flags & os.O_APPEND else "two")
    finally:
        os.close(held)
        os.close(handle)


# --- the index ---


def png(width=4, height=3):
    return b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II", width, height) + bytes(9)


class Watched:
    def __init__(self, roots):
        self.changes = threading.Semaphore(0)
        self.index = media.Index(roots, self.changes.release)
        ready = threading.Event()
        if not self.index.start(ready.set):
            assert ready.wait(20)

    def names(self):
        return sorted(row["at"] for row in self.index.all())

    def change(self):
        assert self.changes.acquire(timeout=5)


def test_the_index_holds_media_and_follows_no_link_out(home, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "private.png").write_bytes(png())
    pictures = home / "Pictures"
    for folder in (".hidden", "no", "trip"):
        (pictures / folder).mkdir()
    for name in ("a.png", "notes.txt", ".hidden/b.png", "no/c.png", "no/.nomedia", "trip/d.png"):
        (pictures / name).write_bytes(png())
    (pictures / "way.png").symlink_to(outside / "private.png")
    (pictures / "way").symlink_to(outside)
    (home / "Downloads/notes.txt").write_text("a download of any kind")
    it = Watched({"Pictures": str(pictures), "Download": str(home / "Downloads")})
    try:
        assert it.names() == ["Download/notes.txt", "Pictures/a.png", "Pictures/trip/d.png"]
        row = next(row for row in it.index.all() if row["name"] == "a.png")
        assert (row["w"], row["h"], row["mime"]) == (4, 3, "image/png")
        assert row["id"] == media.number("Pictures", "a.png")
        assert str(home) not in str(it.index.all())

        (pictures / "new").mkdir()
        (pictures / "new/e.png").write_bytes(png())
        it.change()
        assert "Pictures/new/e.png" in it.names()
        (pictures / "trip/d.png").unlink()
        it.change()
        os.rename(pictures / "new", home / "moved away")
        it.change()
        assert it.names() == ["Download/notes.txt", "Pictures/a.png"]
    finally:
        it.index.end()


def test_the_apps_own_folder_is_not_counted_twice_and_may_come_late(home):
    own = home / "Pictures/Gallery (2)"
    own.mkdir()
    (own / "a.png").write_bytes(png())
    it = Watched({"Pictures": str(home / "Pictures")})
    try:
        assert it.names() == ["Pictures/Gallery (2)/a.png"]
        it.index.add("own.Pictures", str(own))
        it.change()
        assert [(row["root"], row["rel"]) for row in it.index.all()] == [("own.Pictures", "a.png")]
        assert it.names() == ["Pictures/Gallery (2)/a.png"]
    finally:
        it.index.end()


def test_an_early_answer_is_followed_by_word_of_the_rest_and_nothing_stays_open(home):
    (home / "Pictures/a.png").write_bytes(png())
    changes = threading.Semaphore(0)
    index = media.Index({"Pictures": str(home / "Pictures")}, changes.release)
    assert index.all() == []
    index.start(lambda: None)
    wake = index.wake
    assert changes.acquire(timeout=20)
    assert [row["name"] for row in index.all()] == ["a.png"]
    index.end()
    index.thread.join(10)
    for handle in wake:
        with pytest.raises(OSError):
            os.fstat(handle)
    index.add("own.Music", str(home / "Music"))
    index.end()


def test_the_home_folder_and_what_holds_it_are_never_shared(tmp_path, monkeypatch):
    from kitedroid.door.files import Files

    (tmp_path / "me/.config").mkdir(parents=True)
    (tmp_path / "me/Music").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "me"))
    off = Files(None, "App", str, None).off_limits
    assert all(off(str(tmp_path / one), True) for one in ("me", "me/.config", "."))
    assert not off(str(tmp_path / "me/Music"), True)


# --- what files say of themselves ---


def told(tmp_path: Path, content: bytes, mime: str) -> dict:
    file = tmp_path / "file"
    file.write_bytes(content)
    handle = os.open(file, os.O_RDONLY)
    try:
        return mediainfo.of(handle, mime)
    finally:
        os.close(handle)


def atom(kind: bytes, *inside: bytes) -> bytes:
    body = b"".join(inside)
    return struct.pack(">I", 8 + len(body)) + kind + body


def comments(*entries: str) -> bytes:
    raw = struct.pack("<I", 0) + struct.pack("<I", len(entries))
    return raw + b"".join(struct.pack("<I", len(one.encode())) + one.encode() for one in entries)


def jpeg(turn: int) -> bytes:
    exif = b"Exif\0\0MM\0*" + struct.pack(">IHHHIHHI", 8, 1, 0x0112, 3, 1, turn, 0, 0)
    frame = b"\xff\xc0\0\x0b\x08" + struct.pack(">HH", 30, 40) + b"\x01\x01\x11\0"
    return b"\xff\xd8\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + frame


def test_sizes_of_pictures(tmp_path):
    assert told(tmp_path, png(), "image/png") == {"w": 4, "h": 3}
    assert told(tmp_path, jpeg(1), "image/jpeg") == {"w": 40, "h": 30}
    assert told(tmp_path, jpeg(6), "image/jpeg") == {"w": 30, "h": 40}
    assert told(tmp_path, b"GIF89a" + struct.pack("<HH", 7, 5), "image/gif") == {"w": 7, "h": 5}


def test_tags_and_lengths(tmp_path):
    info = struct.pack(">Q", 8000 << 44 | 16000).rjust(18, b"\0") + bytes(16)
    said = comments("TITLE=Song", "artist=Who", "DATE=1999-01-02", "TRACKNUMBER=3/9")
    flac = b"fLaC\0\0\0\x22" + info + b"\x84" + len(said).to_bytes(3, "big") + said
    expected = {"title": "Song", "artist": "Who", "year": 1999, "track": 3}
    assert told(tmp_path, flac, "audio/flac") == {"duration": 2000, **expected}

    wave = b"RIFF\0\0\0\0WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 8000, 1, 8)
    assert told(tmp_path, wave + b"data" + struct.pack("<I", 4000), "audio/x-wav") == {"duration": 500}

    movie = atom(b"mvhd", bytes(12), struct.pack(">II", 1000, 2500), bytes(80))
    square = struct.pack(">9i", 65536, 0, 0, 0, 65536, 0, 0, 0, 1 << 30)
    track = atom(b"trak", atom(b"tkhd", bytes(40), square, struct.pack(">II", 64 << 16, 48 << 16)))
    name = atom(b"\xa9nam", atom(b"data", bytes(8), b"Film"))
    tags = atom(b"udta", atom(b"meta", bytes(4), atom(b"ilst", name)))
    mp4 = atom(b"ftyp", b"isom") + atom(b"moov", movie, track, tags)
    assert told(tmp_path, mp4, "video/mp4") == {"duration": 2500, "w": 64, "h": 48, "title": "Film"}

    head = b"OggS" + bytes(22) + b"OpusHead\x01\x02" + struct.pack("<H", 0) + bytes(7)
    tags = b"OpusTags" + comments("album=Then")
    last = b"OggS\0\x04" + struct.pack("<Q", 96000) + bytes(20)
    assert told(tmp_path, head + tags + last, "audio/ogg") == {"album": "Then", "duration": 2000}


@pytest.mark.parametrize("mime", ["image/png", "image/jpeg", "audio/mpeg", "video/mp4", "audio/ogg"])
def test_a_broken_file_says_nothing_and_harms_nothing(tmp_path, mime):
    for head in (
        b"",
        b"\x89PNG",
        b"\xff\xd8\xff\xe1\xff\xff",
        b"ID3\x04\0\0\x7f\x7f\x7f\x7f",
        b"OggSOpusHead",
    ):
        told(tmp_path, head, mime)
    assert told(tmp_path, atom(b"ftyp") + b"\0\0\0\x01moov" + bytes(8), "video/mp4") == {}


@pytest.mark.parametrize("name", ["deep.mp4", "odd.mp3"])
def test_one_odd_file_does_not_end_the_index(home, name):
    deep = b""
    for _ in range(1100):
        deep = atom(b"moov", deep)
    content = {"deep.mp4": atom(b"ftyp", bytes(8)) + deep, "odd.mp3": b"\xff\xeb\x90\x00" + bytes(200)}[name]
    (home / "Music" / name).write_bytes(content)
    (home / "Music/z.mp3").write_bytes(b"")
    watched = Watched({"Music": str(home / "Music")})
    try:
        assert {f"Music/{name}", "Music/z.mp3"} <= set(watched.names())
        # It goes on following the folder too.
        (home / "Music/new.mp3").write_bytes(b"")
        watched.change()
        assert "Music/new.mp3" in watched.names()
    finally:
        watched.index.end()


def test_a_chosen_folder_that_became_a_link_is_not_given(home, tmp_path_factory):
    theirs = home / "Pictures/chosen"
    theirs.mkdir()
    private = tmp_path_factory.mktemp("private")
    asked = (media.STORAGE,)

    def given():
        place = media.unmoved(str(theirs))
        return media.shared({"pictures": True}, asked, lambda kind: place, lambda path, folder: path == "/")

    assert [one.path for one in given()] == [str(theirs)]
    theirs.rmdir()
    theirs.symlink_to(private)
    assert given() == []


def test_settings_of_one_app_cannot_be_set_for_all(tmp_path, monkeypatch):
    from kitedroid import cli

    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name))
    with pytest.raises(Problem, match="one app"):
        cli.run_settings("pictures", "on", None, False)
