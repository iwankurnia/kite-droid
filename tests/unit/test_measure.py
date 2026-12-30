"""`tools/measure.py`: the groups on made-up text, and the counting on real little processes."""

import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("measure", ROOT / "tools/measure.py")
measure = importlib.util.module_from_spec(spec)
sys.modules["measure"] = measure
spec.loader.exec_module(measure)


def mapping(name: str, pss: int, clean: int, dirty: int) -> str:
    return (
        f"7f0000000000-7f0000001000 r--p 00000000 00:00 0    {name}\n"
        f"Size: 4096 kB\nRss: {pss * 2} kB\nPss: {pss} kB\n"
        f"Private_Clean: {clean} kB\nPrivate_Dirty: {dirty} kB\nSwap: 0 kB\nVmFlags: rd mr\n"
    )


class MemoryTest(unittest.TestCase):
    def test_names_fall_into_their_groups(self):
        for name, expected in (
            ("/system/framework/framework.jar", "app code files (jar/apk)"),
            ("/apex/com.android.art/lib64/libart.so", "native libraries"),
            ("/system/bin/linker64", "native libraries"),
            ("[anon:dalvik-/apex/x/boot.art]", "preloaded image"),
            ("/system/fonts/Roboto-Regular.ttf", "fonts"),
            ("[anon:dalvik-main space (region space)]", "Java heap"),
            ("/memfd:jit-cache (deleted)", "JIT"),
            ("[anon:scudo:primary]", "native heap"),
            ("[heap]", "native heap"),
            ("[anon:dalvik-CardTable]", "runtime bookkeeping"),
            ("", "unnamed"),
            ("/dev/shm/picture-1234", "other: /dev/shm/picture-#"),
        ):
            with self.subTest(name):
                self.assertEqual(measure.group(name), expected)

    def test_totals_and_groups_add_up(self):
        smaps = mapping("/lib/a.so", 1024, 512, 0) + mapping("[heap]", 3072, 0, 3072)
        total, groups = measure.memory(smaps + mapping("/lib/b.so", 1024, 0, 512))
        self.assertEqual(total, {"pss": 5.0, "own": 4.0, "own_dirty": 3.5, "rss": 10.0, "swap": 0.0})
        self.assertEqual(list(groups), ["native heap", "native libraries"])
        self.assertEqual(
            groups["native libraries"], {"pss": 2.0, "own": 1.0, "own_dirty": 0.5, "rss": 4.0, "swap": 0.0}
        )


class ProcessTest(unittest.TestCase):
    def measured(self, code: str) -> dict:
        """What one second of a little program costs, counted once it has said that it runs."""
        program = f"import sys, time\nprint('up', flush=True)\n{code}"
        child = subprocess.Popen([sys.executable, "-c", program], stdout=subprocess.PIPE)
        try:
            child.stdout.readline()
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(measure.main([str(child.pid), "--seconds", "1"]), 0)
            return json.loads(said.getvalue())
        finally:
            child.kill()
            child.wait()
            child.stdout.close()

    def test_a_sleeping_program_costs_next_to_nothing(self):
        result = self.measured("time.sleep(60)")
        self.assertLess(result["cpu_percent_of_one_core"], 5)
        self.assertLess(result["wakeups"], 5)
        self.assertGreater(result["memory_mb"]["own"], 0)
        self.assertGreaterEqual(result["memory_mb"]["pss"], result["memory_mb"]["own"])
        self.assertIn("native libraries", result["groups_mb"])

    def test_wake_ups_are_counted(self):
        result = self.measured("while True: time.sleep(0.02)")
        # About 50 in a second; far fewer on a very busy computer.
        self.assertGreater(result["wakeups"], 10)

    def test_processor_time_is_counted(self):
        result = self.measured("while True: pass")
        self.assertGreater(result["cpu_percent_of_one_core"], 30)

    def test_no_such_process(self):
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            self.assertEqual(measure.main(["999999999"]), 1)
        self.assertIn("there is no process", said.getvalue())


if __name__ == "__main__":
    unittest.main()
