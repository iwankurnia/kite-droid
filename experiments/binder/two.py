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


def library(out: Path, source: Path, *beside: Path) -> None:
    """As runtime/native/Makefile does it, but what Android's libraries need themselves is not looked for."""
    include = subprocess.run(["gcc", "-print-file-name=include"], capture_output=True, text=True, check=True)
    native = ROOT / "runtime/native"
    gcc = ["gcc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", f"-I{native}", f"-I{native}/include"]
    gcc += ["-ffreestanding", "-nostdinc", "-isystem", include.stdout.strip(), "-fno-builtin"]
    gcc += ["-fno-stack-protector", "-U_FORTIFY_SOURCE", "-mfsgsbase", "-fPIC", "-fvisibility=hidden"]
    gcc += ["-nostdlib", "-shared", "-Wl,--hash-style=both,-z,max-page-size=16384,-z,defs"]
    gcc += ["-Wl,--allow-shlib-undefined", f"-Wl,-soname,{out.name}"]
    subprocess.run([*gcc, source, *beside, "-o", out], check=True)


def make(folder: Path, careful: bool) -> dict[str, str]:
    """The broker, our driver with the broker in it, and the two ends; gives the environment to run them."""
    build = load("kd_build", "runtime/java/build.py")
    gcc = ["gcc", "-std=gnu11", "-O2", "-Wall", "-Wextra"]
    gcc += ["-fsanitize=address,undefined"] if careful else []
    subprocess.run([*gcc, HERE / "broker.c", "-o", folder / "broker"], check=True)
    native = folder / "native"
    shutil.copytree(os.environ["KD_NATIVE"], native, ignore=shutil.ignore_patterns("libkd_binder.so"))
    bionic = ROOT / "cache/android/apex/com.android.runtime/lib64/bionic"
    library(native / "libkd_binder.so", HERE / "driver.c", bionic / "libc.so", bionic / "libdl.so")
    system = [Path(f"/system/lib64/lib{name}.so") for name in ("binder", "android_runtime")]
    library(native / "libkd_rpc.so", HERE / "rpc.c", *system, bionic / "libc.so")
    for one in native.glob("*.so"):
        one.chmod(0o555)
    build.compile_java([HERE / "Ends.java", HERE / "Rpc.java"], folder / "classes", lint="none")
    build.dex(folder / "classes", folder / "ends.jar")
    # Android's own libraries are open only to what is loaded before the app's: so is libkd_rpc.
    start = (ROOT / "platform/start.sh").read_text()
    assert start.count("libkd_encode.so;") == 1
    (folder / "start.sh").write_text(start.replace("libkd_encode.so;", "libkd_encode.so libkd_rpc.so;"))
    (folder / "start.sh").chmod(0o755)
    # Apps do not share a folder; here each has its own, apart from what nobody writes.
    return {
        **os.environ,
        "CLASSPATH": str(folder / "ends.jar"),
        "KD_NATIVE": str(native),
        "KD_START": str(folder / "start.sh"),
    }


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

    @staticmethod
    def start(settings: dict[str, str], line: socket.socket, word: str, **more) -> subprocess.Popen:
        settings = {**settings, "KD_BROKER_FD": str(line.fileno())}
        one = subprocess.Popen(
            [ROOT / "platform/start.sh", MAIN, word], env=settings, pass_fds=[line.fileno()], **more
        )
        line.close()
        return one

    def end(self) -> None:
        for one in filter(None, (self.caller, self.owner, self.broker)):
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


class TwoByRpc(Two):
    """The same ends with AOSP's RPC binder between them, and nobody in the middle."""

    def __init__(self, settings: dict[str, str], caller: str):
        one, other = socket.socketpair()
        self.broker = None
        self.owner = self.start(settings, one, "owner", stdout=subprocess.PIPE, text=True)
        print(self.owner.stdout.readline(), end="", flush=True)
        self.caller = self.start(settings, other, caller, stdout=subprocess.PIPE, text=True)

    @staticmethod
    def start(settings: dict[str, str], line: socket.socket, word: str, **more) -> subprocess.Popen:
        settings = {**settings, "KD_BROKER_FD_RPC": str(line.fileno())}
        one = subprocess.Popen(
            [settings["KD_START"], f"{MAIN.removesuffix('Ends')}Rpc", word],
            env=settings, pass_fds=[line.fileno()], **more,
        )  # fmt: skip
        line.close()
        return one


def rpc(_folder: Path, settings: dict[str, str]) -> int:
    two = TwoByRpc(settings, "caller")
    try:
        print(two.caller.communicate(timeout=60)[0], end="")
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
    return sum(int(line.split()[1]) for line in lines if line.startswith(("Private_Dirty", "Swap:")))


def numbers(folder: Path, settings: dict[str, str]) -> int:
    return measure(Two(folder, settings, "numbers"))


def rpc_numbers(_folder: Path, settings: dict[str, str]) -> int:
    return measure(TwoByRpc(settings, "numbers"))


def measure(two: Two) -> int:
    everyone = {"owner": two.owner.pid, "caller": two.caller.pid}
    if two.broker:
        everyone["broker"] = two.broker.pid
        print("broker as it starts:", own_memory(two.broker.pid), "KB of its own")
    print("owner before the first call:", own_memory(two.owner.pid), "KB of its own")
    try:
        for line in two.caller.stdout:
            print(line, end="", flush=True)
            if "idle" in line:
                break
        time.sleep(3)
        before = {name: spent(pid) for name, pid in everyone.items()}
        time.sleep(10)
        for name, pid in everyone.items():
            after = spent(pid)
            print(
                f"{name}: {after[0] - before[name][0]:.2f} s of processor and woken "
                f"{after[1] - before[name][1]} times in 10 s without calls; {own_memory(pid)} KB of its own"
            )
        return 0
    finally:
        two.end()


def light(folder: Path, settings: dict[str, str]) -> int:
    """A real app that calls no other one, at rest after its first screen: with the product's driver, with
    ours and no broker, and with a broker's line that it does not use."""
    for turn in range(3):
        for way in ("product", "ours", "broker"):
            run_light(folder, settings, way, turn)
    return 0


def run_light(folder: Path, settings: dict[str, str], way: str, turn: int) -> None:
    given = {**settings, "CLASSPATH": os.environ["CLASSPATH"]}
    if way == "product":
        given["KD_NATIVE"] = os.environ["KD_NATIVE"]
    broker, lines = None, ()
    if way == "broker":
        one, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        broker = subprocess.Popen([folder / "broker", f"{other.fileno()}:10101:1"], pass_fds=[other.fileno()])
        given["KD_BROKER_FD"] = str(one.fileno())
        lines = (one.fileno(),)
    app = subprocess.Popen(
        [ROOT / "platform/start.sh", "org.kitedroid.Main", "--app", ROOT / "build/tests/hello.apk"],
        env=given,
        pass_fds=lines,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        for line in app.stdout:
            if "screen" in line:
                break
        else:
            raise SystemExit("the app ended before its first screen")
        time.sleep(3)
        before = spent(app.pid)
        time.sleep(10)
        after = spent(app.pid)
        said = f"{after[0] - before[0]:.2f} s, woken {after[1] - before[1]} times, {own_memory(app.pid)} KB"
        beside = f"; broker {own_memory(broker.pid)} KB, {spent(broker.pid)}" if broker else ""
        print(f"{turn} {way}: {said}, start took {before[0]:.2f} s of processor{beside}", flush=True)
    finally:
        for one in filter(None, (app, broker)):
            one.kill()
            one.wait()


def main(words: list[str]) -> int:
    with tempfile.TemporaryDirectory(dir="/data") as folder:
        settings = make(Path(folder), careful=words[0] == "android")
        ways = {"android": checks, "numbers": numbers, "rpc": rpc, "rpc-numbers": rpc_numbers, "light": light}
        return ways[words[0]](Path(folder), settings)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
