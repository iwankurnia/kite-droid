"""What `pasta` is told, by what the system's version of it knows."""

from pathlib import Path

import pytest
from kitedroid import doctor, network
from kitedroid.paths import Problem

OLD, NEW = ["--no-map-gw"], ["--map-host-loopback", "none", "--map-guest-addr", "none"]


def pasta(folder: Path, refused: str = "-none-") -> str:
    """One that ends with a failure at the words `refused` matches, and counts how often it is asked."""
    program = folder / "pasta"
    program.write_text(
        f'#!/bin/sh\necho >>"{folder}/asked"\ncase "$1" in {refused}) exit 1 ;; esac\nexit 0\n'
    )
    program.chmod(0o755)
    return str(program)


@pytest.mark.parametrize(("refused", "told"), [("-none-", OLD + NEW), ("--map-*", OLD), ("--no-map-gw", NEW)])
def test_it_is_told_only_what_it_knows(tmp_path, refused, told):
    words = network.command(pasta(tmp_path, refused), 1, "/proc/1/ns/user", Path("ready"))
    assert [word for word in words if word in OLD + NEW[::2]] == [word for word in told if word != "none"]
    for option in set(told) & set(NEW[::2]):
        assert words[words.index(option) + 1] == "none"


def test_one_that_cannot_be_made_safe_gives_no_network(tmp_path, monkeypatch):
    program = pasta(tmp_path, "--*map-*")
    with pytest.raises(Problem, match="newer"):
        network.command(program, 1, "/proc/1/ns/user", Path("ready"))
    monkeypatch.setattr(network, "tool", lambda _: program)
    monkeypatch.setattr(network, "has_rules", lambda: True)
    assert "newer" in network.missing() and not network.available()
    assert doctor.gather({"HOME": str(tmp_path)}).pasta_problem == network.missing()


def test_one_that_does_not_answer_gives_no_network(tmp_path, monkeypatch):
    program = pasta(tmp_path)
    Path(program).write_text("#!/bin/sh\nexec sleep 20\n")
    monkeypatch.setattr(network, "READY_SECONDS", 0.2)
    with pytest.raises(Problem, match="did not say"):
        network.closed_ways(program)


def test_it_is_asked_once_and_again_after_an_update(tmp_path):
    program = pasta(tmp_path)
    for _ in range(3):
        assert network.closed_ways(program) == OLD + NEW
    asked = tmp_path / "asked"
    assert len(asked.read_text()) == 3
    Path(program).write_text("#!/bin/sh\nexit 1\n")
    with pytest.raises(Problem):
        network.closed_ways(program)
