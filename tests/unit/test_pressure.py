"""What the computer says about its memory and its battery."""

import pytest

pytest.importorskip("gi", reason="needs PyGObject: tools/kd test")

from kitedroid import pressure
from kitedroid.life_rules import Power


def test_power_saving_says_more_than_the_battery():
    assert pressure.power_of(False, False) is Power.MAINS
    assert pressure.power_of(True, False) is Power.BATTERY
    assert pressure.power_of(False, True) is Power.SAVING


def test_without_a_notice_of_short_memory_it_says_so_once_and_goes_on(tmp_path, capsys):
    watch = pressure.Pressure(lambda: None, str(tmp_path / "none"))
    assert watch.fd == -1 and "no notice of short memory" in capsys.readouterr().err
    watch.close()
