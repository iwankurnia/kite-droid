"""The box's command line and its filter for system calls, without starting anything."""

import re
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "host"))

from kitedroid import box, seccomp
from kitedroid.paths import Problem

NUMBERS = Path("/usr/include/x86_64-linux-gnu/asm/unistd_64.h")
ALL = seccomp.ALLOWED | seccomp.REFUSED
PATHS = {"BOOTCLASSPATH": "/apex/a.jar", "DEX2OATBOOTCLASSPATH": "/apex/b.jar"}


def described(**more) -> box.Box:
    parts = {
        "app": "org.example.app",
        "system": Path("/parts/system"),
        "apex": Path("/parts/apex"),
        "prepared": Path("/prepared"),
        "jar": Path("/ours/kite-droid.jar"),
        "libraries": Path("/ours/native"),
        "package": {"base.apk": Path("/apps/base.apk")},
        "data": Path("/apps/data"),
    }
    return box.Box(**{**parts, **more})


def words(given: box.Box, **more) -> list[str]:
    return box.arguments(given, PATHS, Path("/run/box-1"), 5, 7, **more)


def test_the_whole_command_line():
    chip = box.Chip(Path("/dev/dri/renderD128"), "226:128", "pci", {"vendor": Path("/sys/chip/vendor")})
    given = described(
        chip=chip, link=Path("/run/app.sock"), desktop={"lib/libEGL.so.1": Path("/usr/lib/libEGL.so.1.1")}
    )
    cpu = "/sys/devices/system/cpu"
    expected = f"""
        --unshare-user --disable-userns --uid 10100 --gid 10100
        --unshare-pid --unshare-ipc --unshare-net --unshare-cgroup-try --unshare-uts --hostname localhost
        --cap-drop ALL --new-session --die-with-parent --seccomp 7
        --ro-bind /parts/system /system --ro-bind /parts/apex /apex
        --ro-bind /prepared/linkerconfig /linkerconfig
        --ro-bind /ours/kite-droid.jar /kite/kite-droid.jar
        --ro-bind /run/app.sock /kite/desktop
        --ro-bind /usr/lib/libEGL.so.1.1 /host/lib/libEGL.so.1
        --size 65536 --perms 0755 --tmpfs /dev
        --dev-bind /dev/null /dev/null --dev-bind /dev/zero /dev/zero
        --dev-bind /dev/random /dev/random --dev-bind /dev/urandom /dev/urandom
        --dev-bind /dev/dri/renderD128 /dev/dri/renderD128
        --ro-bind /prepared/properties /dev/__properties__ --ro-bind /run/box-1 /dev/socket
        --size 67108864 --perms 0755 --tmpfs /data --dir /data/dalvik-cache/x86_64
        --ro-bind /prepared/boot /data/boot --ro-bind /ours/native /data/kitedroid
        --ro-bind /apps/base.apk /data/app/org.example.app/base.apk
        --bind /apps/data/user /data/user/0/org.example.app
        --bind /apps/data/user_de /data/user_de/0/org.example.app
        --bind /apps/data/external /data/media/0/Android/data/org.example.app
        --bind /apps/data/obb /data/media/0/Android/obb/org.example.app
        --bind /apps/data/media /data/media/0/Android/media/org.example.app
        --bind /apps/data/shaders /data/mesa
        --symlink /data/media/0 /sdcard --symlink /data/media/0 /storage/emulated/0
        --ro-bind {cpu}/online {cpu}/online --ro-bind {cpu}/possible {cpu}/possible
        --ro-bind {cpu}/present {cpu}/present
        --ro-bind /sys/chip/vendor /sys/dev/char/226:128/device/vendor
        --symlink /sys/bus/pci /sys/dev/char/226:128/device/subsystem
        --dir /sys/dev/char/226:128/device/drm/renderD128
        --proc /proc --ro-bind /dev/null /proc/keys --tmpfs /proc/bus --remount-ro /proc/bus
        --perms 0444 --file 5 /dev/binder
        --remount-ro /dev --remount-ro / --clearenv
    """.split()
    line = words(given, hidden=["keys"], hidden_folders=["bus"])
    assert line[: len(expected)] == expected
    rest = line[len(expected) :]
    assert rest[-2:] == ["--chdir", "/"]
    assert rest[:-2:3] == ["--setenv"] * (len(rest) // 3)
    preloaded = ":".join(
        f"/data/kitedroid/libkd_{name}.so"
        for name in (
            "crash",
            "binder",
            "memory",
            "window",
            "sensors",
            "bridge",
            "graphics",
            "audio",
            "aaudio",
            "opensl",
            "codec",
            "media_jni",
            "extractor",
            "ndk_media",
            "encode",
        )
    )
    assert dict(zip(rest[1::3], rest[2::3], strict=False)) == {
        "ANDROID_ROOT": "/system",
        "ANDROID_DATA": "/data",
        "ANDROID_ART_ROOT": "/apex/com.android.art",
        "ANDROID_I18N_ROOT": "/apex/com.android.i18n",
        "ANDROID_TZDATA_ROOT": "/apex/com.android.tzdata",
        **PATHS,
        "CLASSPATH": "/kite/kite-droid.jar",
        "KD_NATIVE": "/data/kitedroid",
        "LD_PRELOAD": preloaded,
        "KD_SOCKET": "/kite/desktop",
    }


def test_what_is_not_given_is_not_there():
    line = words(described())
    assert not [word for word in line if word.startswith(("/host", "/dev/dri", "/sys/dev/", "/kite/desktop"))]
    writable = [line[at + 1 : at + 3] for at, word in enumerate(line) if word == "--bind"]
    assert [outside for outside, _ in writable] == [f"/apps/data/{name}" for name in box.DATA]


def test_an_app_cannot_name_a_way_out():
    with pytest.raises(Problem):
        described(app="../other")


def test_it_starts_android_as_the_start_script_does():
    """Both start the same Android: the script in kd's containers, this one everywhere else."""
    script = re.sub(r"\\\n\s*", "", (ROOT / "platform/start.sh").read_text())
    started = re.search(r"/system/bin/app_process64 .*", script)[0]
    for word in box.RUNTIME:
        assert word.replace(box.BOOT, "$boot") in started or word in started, word
    assert re.findall(r"libkd_(\w+)\.so", script) == list(box.PRELOADED)


def test_a_scope_takes_the_desktops_environment_away():
    line = box.scope("org.example.app", box.Limits(memory=1000, processes=20))
    assert line[:3] == ["systemd-run", "--user", "--scope"]
    limits = {"--property=MemoryMax=1000", "--property=MemorySwapMax=500", "--property=TasksMax=20"}
    assert limits <= set(line)
    assert line[-3:] == ["--", "env", "-i"]


def test_systemd_is_there_only_with_its_socket(tmp_path):
    assert not box.has_systemd({})
    assert not box.has_systemd({"XDG_RUNTIME_DIR": str(tmp_path)})


# The filter


def answer(number: int, *arguments: int, table: int = seccomp.ARCHITECTURE) -> int:
    """What the filter says of a call. This follows its steps as the kernel does."""
    data = struct.pack("=iIQ6Q", number, table, 0, *arguments, *[0] * (6 - len(arguments)))
    steps = list(struct.iter_unpack("=HBBI", seccomp.compiled()))
    at = held = 0
    while True:
        code, yes, no, value = steps[at]
        at += 1
        if code == seccomp.LOAD:
            held = struct.unpack_from("=I", data, value)[0]
        elif code == seccomp.RETURN:
            return value
        else:
            holds = {
                seccomp.EQUAL: held == value,
                seccomp.AT_LEAST: held >= value,
                seccomp.ABOVE: held > value,
                seccomp.ANY_BIT: bool(held & value),
            }[code]
            at += yes if holds else no


def test_each_call_gets_its_answer():
    named = {number: name for name, number in ALL.items()}
    for number in range(600):
        name = named.get(number)
        if name in seccomp.CLOSER:
            continue
        expected = seccomp.MISSING
        if name:
            expected = seccomp.ALLOW if name in seccomp.ALLOWED else seccomp.FORBIDDEN
        assert answer(number) == expected, name or number


def test_no_call_is_on_two_lists():
    lists = (seccomp.ANDROID, seccomp.OLDER, seccomp.REFUSED)
    assert len({n for one in lists for n in one.values()}) == sum(map(len, lists))


def test_the_other_ways_in_lead_nowhere():
    i386 = 0x40000003
    for number in ALL.values():
        assert answer(number, table=i386) == seccomp.MISSING
        assert answer(number | seccomp.X32) == seccomp.MISSING
    assert answer(-1) == seccomp.MISSING


@pytest.mark.parametrize(
    "name, arguments, allowed",
    [
        ("clone", (0x3D0F00,), True),  # a thread, as both C libraries make it
        ("clone", (17,), True),
        *[("clone", (17 | 1 << bit,), False) for bit in (17, 25, 26, 27, 28, 29, 30)],
        ("socket", (1, 1, 0), True),
        ("socket", (2, 1, 6), True),
        ("socket", (10, 2, 0), True),
        ("socket", (16, 3, 0), True),
        ("socket", (16, 3, 15), False),
        ("socket", (17, 3, 0), False),
        ("socket", (31, 1, 0), False),
        ("socket", (40, 1, 0), False),
        ("ioctl", (0, 0x5413), True),
        ("ioctl", (0, 0x5412), False),
        # The kernel reads only the lower half, so the upper one must not hide it.
        ("ioctl", (0, 0x1_0000_5412), False),
        ("ioctl", (0, 0x541C), False),
        ("personality", (0xFFFFFFFF,), True),
        ("personality", (0x0040000,), False),
        ("chmod", (0, 0o755), True),
        ("chmod", (0, 0o4755), False),
        ("fchmod", (0, 0o1777), True),
        ("fchmod", (0, 0o2755), False),
        ("fchmodat", (0, 0, 0o644), True),
        ("fchmodat", (0, 0, 0o4755), False),
        ("fchmodat2", (0, 0, 0o6755, 0), False),
    ],
)
def test_calls_that_are_looked_at_closely(name, arguments, allowed):
    assert (answer(ALL[name], *arguments) == seccomp.ALLOW) == allowed


@pytest.mark.skipif(not NUMBERS.exists(), reason="needs the kernel's headers: tools/kd test")
def test_the_numbers_are_the_kernels():
    kernels = {n: int(v) for n, v in re.findall(r"#define __NR_(\w+) (\d+)", NUMBERS.read_text())}
    # Newer than these headers.
    unknown = {name for name in ALL if name not in kernels}
    assert unknown <= {"setxattrat", "getxattrat", "listxattrat", "removexattrat", "mseal"}
    assert {name: ALL[name] for name in ALL if name in kernels} == {
        name: kernels[name] for name in ALL if name in kernels
    }
