"""Services, broadcasts and pending intents, as Android's documentation has them: our own app does each and
says what it was called with."""

import pytest
from test_app import builder, start

pytestmark = pytest.mark.in_android

# https://developer.android.com/develop/background-work/services, .../background-work/broadcasts and the
# pages of `Service`, `BroadcastReceiver` and `PendingIntent`.
EXPECTED = """
started create
started start 1
started start 2
started destroy
bound create
bound bind
connected one
connected two
bound unbind
bound destroy
bound create
bound start 1
bound bind
connected one
bound unbind
connected one
bound rebind
bound unbind
bound destroy
cached create
cached start 1
cached bind
connected one
cached unbind
connected one
disconnected one
cached destroy
other create
other start 1
other destroy
fore create
fore in front as 1073741824
fore destroy
heard got all
heard got to us
declared got to us
declared got by name
first got begun
at the end changed
sticky kept
battery 100
boot completed refused
asked again is the same true
another number is another true
a mutable one is another true
none is made on asking true
sent immutable
heard got fixed
declared got fixed
sent mutable
heard got filled
declared got filled
sent first
refused second
heard got once
declared got once
refused cancelled
heard got heard of
declared got heard of
finished
sent service
started create
started start 1
started destroy
done
keep create
keep in front
keep destroy
""".strip().splitlines()


def test_each_part_is_called_as_android_calls_it(android_environment, tmp_path):
    apk = builder().build("parts", tmp_path)
    done = start(android_environment, tmp_path, apk, "")
    said = [line.split(" parts ", 1)[1] for line in done.log if " parts " in line]
    assert said == EXPECTED, "\n".join(done.log[-30:])
    assert done.code == 0, done.complaints
