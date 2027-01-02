"""What `pasta` is told, by what the system's version of it knows."""

from pathlib import Path

import pytest
from kitedroid import network

NEW = ("--map-host-loopback", "--map-guest-addr")


@pytest.mark.parametrize("known", [True, False])
def test_an_older_pasta_is_not_told_what_it_does_not_know(tmp_path, known):
    program = tmp_path / "pasta"
    refuse = "" if known else 'case "$1" in --map-*) exit 1 ;; esac\n'
    program.write_text(f"#!/bin/sh\n{refuse}exit 0\n")
    program.chmod(0o755)
    words = network.command(str(program), 1, "/proc/1/ns/user", Path("ready"))
    assert "--no-map-gw" in words
    for option in NEW:
        assert (option in words) == known
        assert not known or words[words.index(option) + 1] == "none"
