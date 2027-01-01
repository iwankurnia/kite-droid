"""The person's yes and no to an app that asks for folders: what is kept, what is asked again, and that one
question at a time is on the screen."""

import json

import pytest
from kitedroid import permissions, settings

ALL = permissions.ASKED_FOR
CAMERA = "android.permission.CAMERA"
ASKS = ("android.permission.READ_MEDIA_IMAGES", "android.permission.READ_MEDIA_AUDIO")


@pytest.fixture(autouse=True)
def no_question_left():
    permissions._queue.clear()
    yield
    permissions._queue.clear()


class App:
    """One app's questions, and a person who answers when told to."""

    def __init__(self, folder, name="app", asked=ASKS):
        self.file = folder / f"{name}.json"
        self.shown, self.withdrawn, self.given, self.answers = [], [], [], []
        self.choosing, self.again = [], []
        self.permissions = permissions.Permissions(
            self.file,
            asked,
            self.ask,
            self.choose,
            lambda path, folder: path.endswith("home"),
            self.given.append,
        )

    def ask(self, kind, done):
        self.shown.append((kind, done))
        return lambda: self.withdrawn.append(kind)

    def choose(self, kind, done):
        self.choosing.append(done)
        return lambda: self.withdrawn.append(f"chooser {kind}")

    def request(self, *kinds):
        def answered(allowed, again):
            self.answers.append(allowed)
            self.again.append(again)

        self.permissions.request(kinds, answered)

    def say(self, word):
        self.shown[-1][1](word)


@pytest.mark.parametrize("asked", [None, ASKS])
def test_the_question_says_that_an_app_only_looks(asked):
    headline, below = permissions.question("Gallery", "pictures", asked)
    assert headline == "Let Gallery see your Pictures folder?" and "not be able to change" in below


def test_the_question_says_when_an_app_may_change_the_folder():
    headline, below = permissions.question("Gallery", "pictures", (*ASKS, permissions.media.ALL_FILES))
    assert "see and change" in headline and "change and delete" in below and "not be able" not in below


def test_yes_is_kept_and_a_second_no_is_the_last(tmp_path):
    app = App(tmp_path)
    app.request("pictures", "music")
    assert [kind for kind, _ in app.shown] == ["pictures"] and app.answers == []
    app.say("no")
    app.say("yes")
    assert app.answers == [["Music"]] and app.again == [["Pictures"]] and app.given == ["music"]
    assert json.loads(app.file.read_text()) == {"pictures_refused": True, "music": True}
    # Asked once more, by an app started anew, and then never again.
    again = App(tmp_path)
    again.request("pictures")
    again.say("no")
    assert again.answers == [[]] and again.again == [[]]
    assert json.loads(again.file.read_text()) == {"pictures": False, "music": True}
    last = App(tmp_path)
    last.request("pictures", "music")
    assert last.shown == [] and last.answers == [["Music"]]


def test_two_refusals_are_the_end_of_the_windows(tmp_path):
    app = App(tmp_path, asked=(CAMERA,))
    for _ in range(100):
        app.request("camera")
    for _ in range(2):
        app.say("no")
    app.request("camera")
    assert len(app.shown) == 2 and len(app.answers) == 101


def test_without_the_record_of_refusals_the_windows_would_go_on(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "refuse", lambda file, name: None)
    app = App(tmp_path, asked=(CAMERA,))
    for _ in range(3):
        app.request("camera")
        app.say("no")
    assert len(app.shown) == 3


def test_what_an_app_says_of_itself_allows_nothing(tmp_path):
    from kitedroid import messages

    file = tmp_path / "settings.json"
    claim = b'{"id":1,"do":"permit","what":["camera"],"allowed":["camera"],"camera":true}'
    assert messages.parse(claim, None) == messages.PermitRequest(1, ("camera",))
    # Only the person's yes does, and only with the permission in the manifest.
    assert not permissions.allows(file, (CAMERA,), "camera")
    settings.decide(file, "camera", True)
    assert permissions.allows(file, (CAMERA,), "camera")
    assert not permissions.allows(file, (), "camera") and permissions.held(file, ()) == {}
    assert permissions.allows(file, None, "camera")


def test_a_device_has_a_question_of_its_own_and_no_other_folder(tmp_path):
    app = App(tmp_path, asked=(CAMERA, "android.permission.RECORD_AUDIO"))
    app.request("camera", "microphone", "notifications")
    app.say("yes")
    app.say("yes")
    assert [kind for kind, _ in app.shown] == ["camera", "microphone"]
    assert app.answers == [["camera", "microphone"]]
    for name in permissions.DEVICES:
        headline, below = permissions.question("Open Camera", name, None)
        assert headline.startswith("Allow Open Camera to ") and "until you take this back" in below


def test_each_permission_has_one_verdict_and_a_reason():
    names = [name for _, _, names in permissions._ROWS for name in names.split()]
    assert len(names) == len(set(names))
    assert all(why for _, why in permissions.TABLE.values())
    assert permissions.TABLE["android.permission.READ_CONTACTS"][0] == permissions.REFUSED
    assert permissions.TABLE["android.permission.VIBRATE"][0] == permissions.INSTALL
    for name in permissions.DEVICES.values():
        assert permissions.TABLE[name][0] == permissions.ASKED


def test_what_the_manifest_does_not_ask_for_is_neither_asked_nor_given(tmp_path):
    app = App(tmp_path)
    settings.decide(app.file, "videos", True)
    app.request("videos")
    assert app.shown == [] and app.answers == [[]]


def test_a_window_closed_unanswered_keeps_nothing_and_stays_away(tmp_path):
    app = App(tmp_path)
    app.request("pictures")
    app.say("")
    app.request("pictures")
    assert app.answers == [[], []] and len(app.shown) == 1 and not app.file.exists()
    anew = App(tmp_path)
    anew.request("pictures")
    assert len(anew.shown) == 1


def test_an_app_cannot_pile_up_requests(tmp_path):
    app = App(tmp_path)
    for _ in range(100):
        app.request("pictures")
    assert len(app.permissions.requests) == permissions.WAITING_AT_MOST
    assert len(app.answers) == 100 - permissions.WAITING_AT_MOST and len(app.shown) == 1


def test_one_question_at_a_time_over_all_apps(tmp_path):
    one, two = App(tmp_path, "one"), App(tmp_path, "two")
    one.request("pictures")
    two.request("music")
    one.request("music")
    assert len(one.shown) == 1 and two.shown == []
    one.say("yes")
    # Its second request comes before the other app's turn.
    assert [kind for kind, _ in one.shown] == ["pictures", "music"] and two.shown == []
    one.say("no")
    assert [kind for kind, _ in two.shown] == ["music"]


@pytest.mark.parametrize("word", ["yes", "no"])
def test_an_answer_that_cannot_be_kept_allows_nothing_and_holds_up_nobody(tmp_path, monkeypatch, word):
    def full(*_):
        raise OSError("No space left on device")

    monkeypatch.setattr(settings, "_write", full)
    one, two = App(tmp_path, "one"), App(tmp_path, "two")
    one.request("pictures")
    two.request("music")
    one.say(word)
    assert one.answers == [[]] and one.given == []
    assert [kind for kind, _ in two.shown] == ["music"]


def test_an_app_that_ends_takes_its_question_with_it(tmp_path):
    one, two = App(tmp_path, "one"), App(tmp_path, "two")
    one.request("pictures")
    two.request("music")
    one.permissions.close()
    assert one.withdrawn == ["pictures"] and one.answers == [] and not one.file.exists()
    assert [kind for kind, _ in two.shown] == ["music"]


def test_another_folder_is_kept_and_one_that_no_app_gets_is_asked_again(tmp_path):
    (tmp_path / "shots").mkdir()
    (tmp_path / "home").mkdir()
    app = App(tmp_path)
    app.request("pictures")
    for refused in (None, str(tmp_path / "home"), str(tmp_path / "nothing")):
        app.say("other")
        app.choosing[-1](refused)
        assert not app.file.exists()
    app.say("other")
    app.choosing[-1](str(tmp_path / "shots"))
    assert app.answers == [["Pictures"]]
    assert settings.chosen_folder(app.file, "pictures") == str(tmp_path / "shots")
    assert settings.load(app.file)["pictures"] is True
    # Switched on by hand, it is the usual folder again.
    settings.change(app.file, "pictures", "on")
    assert settings.chosen_folder(app.file, "pictures") == ""


def test_the_request_names_only_the_folders_there_is_a_question_for():
    from kitedroid import messages

    assert messages.PERMIT_KINDS == ALL
    good = messages.parse(b'{"id":1,"do":"permit","what":["music","music"]}', None)
    assert good.what == ("music",)
    seven = b"[" + b",".join([b'"music"'] * (len(ALL) + 1)) + b"]"
    for bad in (b"[]", b'["documents"]', b"[1]", b'"music"', seven):
        with pytest.raises(messages.BadMessage):
            messages.parse(b'{"id":1,"do":"permit","what":' + bad + b"}", None)
