"""Two Android processes and the broker between them, inside the container that has Android in it (try.py)."""

import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MAIN = "org.kitedroid.experiment.Ends"
OWNER, CALLER = 10100, 10101


def load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def make(folder: Path, careful: bool) -> dict[str, str]:
    """The broker, our driver with the broker in it, and the two ends; gives the environment to run them."""
    build = load("kd_build", "runtime/java/build.py")
    gcc = ["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra"]
    gcc += ["-fsanitize=address,undefined"] if careful else []
    subprocess.run([*gcc, HERE / "broker.c", "-o", folder / "broker"], check=True)
    native = folder / "native"
    shutil.copytree(os.environ["KD_NATIVE"], native, ignore=shutil.ignore_patterns("libkd_binder.so"))
    bionic = ROOT / "cache/android/apex/com.android.runtime/lib64/bionic"
    include = subprocess.run(["gcc", "-print-file-name=include"], capture_output=True, text=True, check=True)
    source = ROOT / "runtime/native"
    # As runtime/native/Makefile does.
    subprocess.run(
        ["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{source}", f"-I{source}/include",
         "-ffreestanding", "-nostdinc", "-isystem", include.stdout.strip(), "-fno-builtin",
         "-fno-stack-protector", "-U_FORTIFY_SOURCE", "-mfsgsbase", "-fPIC", "-fvisibility=hidden", "-nostdlib",
         "-Wl,--hash-style=both,-z,max-page-size=16384,-z,defs", "-shared", "-Wl,-soname,libkd_binder.so",
         HERE / "driver.c", bionic / "libc.so", bionic / "libdl.so", "-o", native / "libkd_binder.so"],
        check=True,
    )  # fmt: skip
    for library in native.glob("*.so"):
        library.chmod(0o555)
    build.compile_java([HERE / "Ends.java"], folder / "classes", lint="none")
    build.dex(folder / "classes", folder / "ends.jar")
    # Apps do not share a folder; here each has its own, apart from what nobody writes.
    return {**os.environ, "CLASSPATH": str(folder / "ends.jar"), "KD_NATIVE": str(native)}


class Two:
    def __init__(self, folder: Path, settings: dict[str, str], caller: str):
        pairs = [socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET) for _ in range(2)]
        words = [f"{pair[1].fileno()}:{uid}:{uid}" for pair, uid in zip(pairs, (OWNER, CALLER), strict=True)]
        rules = [f"{CALLER}>{OWNER}:{part}" for part in (1, 3)]
        self.broker = subprocess.Popen(
            [folder / "broker", *words, "--", *rules], pass_fds=[pair[1].fileno() for pair in pairs]
        )
        for pair in pairs:
            pair[1].close()
        self.owner = self.start(settings, pairs[0][0], "owner", stdout=subprocess.PIPE, text=True)
        line = self.owner.stdout.readline()
        if "ready" not in line:
            raise SystemExit(f"the owner said {line!r}")
        self.caller = self.start(settings, pairs[1][0], caller, stdout=subprocess.PIPE, text=True)

    def start(self, settings: dict[str, str], line: socket.socket, word: str, **more) -> subprocess.Popen:
        settings = {**settings, "KD_BROKER_FD": str(line.fileno())}
        one = subprocess.Popen(
            [ROOT / "platform/start.sh", MAIN, word], env=settings, pass_fds=[line.fileno()], **more
        )
        line.close()
        return one

    def end(self) -> None:
        for one in (self.caller, self.owner, self.broker):
            one.kill()
            one.wait()


def checks(folder: Path, settings: dict[str, str]) -> int:
    two = Two(folder, settings, "caller")
    try:
        print(two.caller.communicate(timeout=60)[0], end="")
        print("owner", two.owner.poll(), "broker", two.broker.poll())
        two.owner.wait(5)
        print("broker ended with", two.broker.wait(5))
        return two.caller.returncode
    finally:
        two.end()


def spent(pid: int) -> tuple[float, int]:
    """Processor seconds and times woken, over all its threads."""
    ticks = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    woken = 0
    for status in Path(f"/proc/{pid}/task").glob("*/status"):
        woken += sum(int(line.split()[1]) for line in status.read_text().splitlines() if "ctxt" in line)
    return (int(ticks[11]) + int(ticks[12])) / os.sysconf("SC_CLK_TCK"), woken


def own_memory(pid: int) -> int:
    lines = Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()
    return sum(int(line.split()[1]) for line in lines if line.startswith("Private_Dirty"))


def numbers(folder: Path, settings: dict[str, str]) -> int:
    two = Two(folder, settings, "numbers")
    everyone = {"broker": two.broker.pid, "owner": two.owner.pid, "caller": two.caller.pid}
    print("broker before the first call:", own_memory(two.broker.pid), "KB of its own")
    try:
        for line in two.caller.stdout:
            print(line, end="", flush=True)
            if "idle" in line:
                break
        time.sleep(3)
        before = {name: spent(pid) for name, pid in everyone.items()}
        time.sleep(15)
        for name, pid in everyone.items():
            after = spent(pid)
            print(f"{name}: {after[0] - before[name][0]:.2f} s of processor and woken "
                  f"{after[1] - before[name][1]} times in 15 s without calls; {own_memory(pid)} KB of its own")
        return 0
    finally:
        two.end()


def main(words: list[str]) -> int:
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        settings = make(Path(folder), careful=words[0] == "android")
        return {"android": checks, "numbers": numbers}[words[0]](Path(folder), settings)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
