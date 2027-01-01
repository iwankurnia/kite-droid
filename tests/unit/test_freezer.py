"""Freezing a box: the right scope or the right processes, and nothing else."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
from kitedroid import freezer


def scope(tmp_path, line):
    (tmp_path / "proc/7").mkdir(parents=True)
    (tmp_path / "proc/7/cgroup").write_text(line)
    group = tmp_path / "cg/user.slice/kd-1.scope"
    group.mkdir(parents=True)
    (group / "cgroup.freeze").write_text("0")
    return group


@pytest.mark.parametrize(
    "line, unit, right",
    [
        ("0::/user.slice/kd-1.scope\n", "kd-1", True),
        ("0::/user.slice/kd-1.scope\n", "kd-2", False),
        ("0::/user.slice/kd-1.scope\n", "", False),
        ("0::/user.slice/app.service\n", "kd-1", False),
    ],
)
def test_only_the_scope_made_for_the_box_is_frozen(tmp_path, line, unit, right):
    group = scope(tmp_path, line)
    found = freezer.cgroup_of(7, unit, tmp_path / "cg", tmp_path / "proc")
    assert found == (group if right else None)


def test_our_own_process_space_is_never_a_boxs():
    assert freezer.process_space(os.getpid()) == 0


def words(file):
    return Path(file).read_text().split()


def state(pid):
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]


def wait_for(done):
    end = time.monotonic() + 5
    while not done():
        assert time.monotonic() < end
        time.sleep(0.01)


@pytest.mark.skipif(not shutil.which("unshare"), reason="needs unshare")
def test_signals_stop_all_of_a_process_space_and_nothing_else():
    command = ["unshare", "--user", "--map-root-user", "--pid", "--fork", "--kill-child"]
    box = subprocess.Popen([*command, "sh", "-c", "sleep 60 & sleep 60 & wait"], stderr=subprocess.PIPE)
    other = subprocess.Popen(["sleep", "60"])
    try:
        children = f"/proc/{box.pid}/task/{box.pid}/children"

        def inside():
            found = words(children)
            return found and len(words(f"/proc/{found[0]}/task/{found[0]}/children")) == 2

        wait_for(lambda: box.poll() is not None or inside())
        if box.poll() is not None:
            pytest.skip(f"no process space here: {box.stderr.read().decode()[:100]}")
        first = int(words(children)[0])
        all_of_it = [first, *map(int, words(f"/proc/{first}/task/{first}/children"))]
        frozen = freezer.Freezer(first, "", freezer.process_space(first))
        frozen.freeze()
        wait_for(lambda: all(state(pid) == "T" for pid in all_of_it))
        assert state(box.pid) != "T" and state(other.pid) != "T"
        frozen.thaw()
        wait_for(lambda: all(state(pid) != "T" for pid in all_of_it))
        frozen.thaw()
        # Stopped or not, it can be ended.
        frozen.freeze()
        box.send_signal(signal.SIGKILL)
        box.wait(5)
        wait_for(lambda: not any(os.path.exists(f"/proc/{pid}") and state(pid) != "Z" for pid in all_of_it))
        frozen.thaw()
    finally:
        for one in (box, other):
            one.kill()
            one.wait()
