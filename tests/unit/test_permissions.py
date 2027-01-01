"""The person's yes and no to an app that asks for folders: what is kept, what is asked again, and that one
question at a time is on the screen."""

import json

import pytest
from kitedroid import permissions, settings

ALL = permissions.ASKED_FOR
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
        self.choosing = []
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
        self.permissions.request(kinds, self.answers.append)

    def say(self, word):
        self.shown[-1][1](word)


@pytest.mark.parametrize("asked", [None, ASKS])
def test_the_question_says_that_an_app_only_looks(asked):
    headline, below = permissions.question("Gallery", "Pictures", asked)
    assert headline == "Let Gallery see your Pictures folder?" and "not be able to change" in below


def test_the_question_says_when_an_app_may_change_the_folder():
    headline, below = permissions.question("Gallery", "Pictures", (*ASKS, permissions.media.ALL_FILES))
    assert "see and change" in headline and "change and delete" in below and "not be able" not in below


def test_yes_and_no_are_kept_and_not_asked_again(tmp_path):
    app = App(tmp_path)
    app.request("pictures", "music")
    assert [kind for kind, _ in app.shown] == ["pictures"] and app.answers == []
    app.say("no")
    app.say("yes")
    assert app.answers == [["Music"]] and app.given == ["music"]
    assert json.loads(app.file.read_text()) == {"pictures": False, "music": True}
    again = App(tmp_path)
    again.request("pictures", "music")
    assert again.shown == [] and again.answers == [["Music"]]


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
    for bad in (b"[]", b'["documents"]', b"[1]", b'"music"', b'["music","music","music","music"]'):
        with pytest.raises(messages.BadMessage):
            messages.parse(b'{"id":1,"do":"permit","what":' + bad + b"}", None)
