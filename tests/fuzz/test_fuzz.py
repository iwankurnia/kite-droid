"""A short run of each fuzz target. `KD_FUZZ_SECONDS` sets its length; docs/security.md has the long one."""

import os
import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / "host"), str(Path(__file__).resolve().parent)]

import fuzzing
import targets

SECONDS = float(os.environ.get("KD_FUZZ_SECONDS", "10"))


@pytest.mark.parametrize("name", targets.ALL)
def test_nothing_is_found(name):
    with targets.ALL[name]() as target:
        fuzzing.run(name, target, SECONDS)


def test_a_failure_names_the_case_that_brings_it_back(capsys):
    def case(source) -> None:
        if source.random() < 0.1:
            raise KeyError("found")

    with pytest.raises(AssertionError, match=r"--seed 7 --case (\d+)") as failed:
        fuzzing.run("made-up", fuzzing.Target(case), 5, seed=7)
    number = int(str(failed.value).rsplit(" ", 1)[1])
    with pytest.raises(AssertionError, match="KeyError"):
        fuzzing.run("made-up", fuzzing.Target(case), 5, seed=7, only=number)
    assert "seed 7" in capsys.readouterr().out


def test_files_that_stay_open_and_endless_cases_are_found(monkeypatch):
    left = []
    with pytest.raises(AssertionError, match="stayed open"):
        fuzzing.run("made-up", fuzzing.Target(lambda _: left.append(os.open("/dev/null", 0))), 5)
    for handle in left:
        os.close(handle)
    monkeypatch.setattr(fuzzing, "SLOWEST", 0.2)

    def endless(_) -> None:
        while True:
            pass

    with pytest.raises(AssertionError, match="took longer"):
        fuzzing.run("made-up", fuzzing.Target(endless), 5)
