"""What `doctor` says about a computer. Looking at a real one is tried by `kd test distros`."""

import dataclasses
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "host"))

from kitedroid import cli, doctor, images


def judged(**changes) -> dict[str, doctor.Check]:
    facts = dataclasses.replace(doctor.Facts(), **changes)
    return {check.name: check for check in doctor.judge(facts)}


def test_a_computer_with_everything():
    checks = judged()
    assert {check.state for check in checks.values()} == {"ok"}
    assert doctor.report(list(checks.values())).endswith("This computer has everything.")


@pytest.mark.parametrize(
    ("changes", "name", "state", "words"),
    [
        ({"kernel": "5.8.0-1-amd64"}, "Kernel", "missing", "5.8"),
        ({"kernel": "5.9"}, "Kernel", "ok", "5.9"),
        ({"machine": "aarch64"}, "Processor", "missing", "aarch64"),
        ({"fsgsbase": False}, "FSGSBASE", "limited", "not offered"),
        ({"bwrap": False}, "bubblewrap", "missing", "not found"),
        ({"pasta": False}, "pasta", "limited", "not found"),
        ({"pasta_closes": ("--no-map-gw",)}, "pasta", "ok", "older"),
        ({"pasta_problem": "this pasta has no option"}, "pasta", "limited", "no option"),
        ({"nftables": False}, "nftables", "limited", "not found"),
        ({"render_nodes": (), "render_nodes_usable": ()}, "Graphics chip", "limited", "no render node"),
        ({"render_nodes_usable": ()}, "Graphics chip", "limited", "no permission"),
        ({"library_problem": "This system has no glibc"}, "Mesa", "limited", "no glibc"),
        ({"egl_drivers": ()}, "Mesa", "limited", "no EGL driver"),
        ({"libraries_missing": ("libLLVM.so.19",)}, "Mesa", "limited", "libLLVM"),
        ({"mesa_drivers": False}, "Mesa", "limited", "drivers"),
        ({"egl_drivers": ("10_nvidia",), "mesa_drivers": False}, "Mesa", "ok", "nvidia"),
        ({"gtk": (4, 12)}, "GTK", "missing", "4.12"),
        ({"gtk": None, "gtk_problem": "No module named 'gi'"}, "GTK", "missing", "gi"),
        ({"portals": {"Settings": 2}}, "Portals", "limited", "not there: FileChooser"),
        ({"portals": {}}, "Portals", "limited", "offers none"),
        ({"portals": {}, "portal_service": False}, "Portals", "limited", "no portal service"),
        ({"pipewire_library": False}, "PipeWire", "limited", "library"),
        ({"pipewire_server": False}, "PipeWire", "limited", "no server"),
    ],
)
def test_what_is_taken_away_is_said(changes, name, state, words):
    check = judged(**changes)[name]
    assert (check.state, words in check.found) == (state, True), check
    if state != "ok":
        assert check.means and check.todo
        # What limits only has to say what is left.
        assert bool(check.without) == (state == "limited")


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"namespaces_switched_off": True}, "max_user_namespaces"),
        ({"apparmor_restricts": True}, "package for Ubuntu"),
        ({"apparmor_restricts": True, "own_bwrap": True}, "/etc/apparmor.d/kite-droid"),
        ({"apparmor_restricts": True, "own_bwrap": True, "own_profile": True}, "apparmor_parser -r"),
        ({}, "container"),
    ],
)
def test_why_namespaces_are_refused(changes, words):
    check = judged(namespaces_refused="Operation not permitted", **changes)["User namespaces"]
    assert (check.state, words in check.todo) == ("missing", True)


def test_how_the_command_ends(monkeypatch, capsys):
    for changes, code in (({}, 0), ({"pasta": False}, 0), ({"bwrap": False}, 1)):
        monkeypatch.setattr(doctor, "gather", lambda c=changes: dataclasses.replace(doctor.Facts(), **c))
        assert cli.main(["doctor", "--json"]) == code
        assert len(json.loads(capsys.readouterr().out)["checks"]) == 13


def test_what_android_cannot_be_fetched_without_is_named():
    checks = judged(unpackers_missing=("debugfs",), certificates=False)
    assert checks["Unpacking tools"].state == "limited" and "`e2fsprogs`" in checks["Unpacking tools"].todo
    assert "`ca-certificates`" in checks["Root certificates"].todo


def test_a_tool_in_sbin_is_found_without_it_in_the_path(monkeypatch):
    asked = []
    monkeypatch.setattr(images.shutil, "which", lambda name, path: asked.append(path))
    images.tool("debugfs", "/usr/bin")
    assert "/usr/sbin" in asked[0].split(":")


def test_an_older_android_is_one_line_with_the_command():
    check = judged(android_older=True)["Android"]
    assert "`kite-droid setup`" in doctor.report([check]).splitlines()[0]
    assert "Android" not in judged()
