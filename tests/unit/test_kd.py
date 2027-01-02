"""What `tools/kd` asks of the container engine. No engine is needed: its calls are replaced."""

import contextlib
import importlib.machinery
import importlib.util
import io
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
loader = importlib.machinery.SourceFileLoader("kd", str(ROOT / "tools/kd"))
kd = importlib.util.module_from_spec(importlib.util.spec_from_loader("kd", loader))
sys.modules["kd"] = kd
loader.exec_module(kd)

ROOTLESS = {"podman": "true\n", "docker": '["name=seccomp,profile=default","name=rootless"]\n'}
ROOTFUL = {"podman": "false\n", "docker": '["name=seccomp,profile=default"]\n'}


class EngineTest(unittest.TestCase):
    def find(self, installed: dict[str, str], environment: dict[str, str] | None = None, user: int = 1000):
        """`installed` maps an engine's name to what its `info` prints."""

        def info(command, **options):
            return subprocess.CompletedProcess(command, 0, installed[command[0]], "")

        with (
            mock.patch.object(kd.shutil, "which", lambda name: name if name in installed else None),
            mock.patch.object(kd.subprocess, "run", info),
            mock.patch.object(kd.os, "getuid", lambda: user),
            mock.patch.dict(os.environ, environment or {}, clear=True),
        ):
            return kd.find_engine()

    def test_podman_comes_first(self):
        self.assertEqual(self.find(ROOTLESS).name, "podman")

    def test_docker_when_it_is_the_only_one(self):
        self.assertEqual(self.find({"docker": ROOTLESS["docker"]}).name, "docker")

    def test_one_with_root_is_passed_over(self):
        self.assertEqual(self.find({**ROOTLESS, "podman": ROOTFUL["podman"]}).name, "docker")

    def test_override(self):
        self.assertEqual(self.find(ROOTLESS, {"KD_ENGINE": "docker"}).name, "docker")

    def test_empty_override_is_not_set(self):
        self.assertEqual(self.find(ROOTLESS, {"KD_ENGINE": ""}).name, "podman")

    def test_refusals(self):
        cases = {
            "without root": (ROOTFUL, {}, 1000),
            "tried: docker": ({"podman": ROOTLESS["podman"]}, {"KD_ENGINE": "docker"}, 1000),
            "KD_ENGINE is 'lxc'": (ROOTLESS, {"KD_ENGINE": "lxc"}, 1000),
            "without sudo": (ROOTLESS, {}, 0),
        }
        for expected, (installed, environment, user) in cases.items():
            with self.subTest(expected), self.assertRaisesRegex(kd.Problem, expected):
                self.find(installed, environment, user)


class RunCommandTest(unittest.TestCase):
    def command(self, engine: str) -> list[str]:
        return kd.Engine(engine).run_command("kite-droid-build:abc", ["true"], Path("/r"))

    def test_sealed(self):
        line = self.command("podman")
        self.assertIn("--rm", line)
        self.assertEqual(line[line.index("--network") + 1], "none")
        volumes = [line[i + 1] for i, word in enumerate(line) if word == "--volume"]
        self.assertEqual(volumes, ["/r:/src:ro", "/r/build:/src/build", "/r/cache:/src/cache"])
        self.assertEqual(line[-2:], ["kite-droid-build:abc", "true"])

    def test_the_graphics_chip_only_when_asked_for(self):
        self.assertNotIn("--device", self.command("podman"))
        for engine, groups in (("podman", True), ("docker", False)):
            with self.subTest(engine):
                line = kd.Engine(engine).run_command("image", ["true"], Path("/r"), gpu=True)
                self.assertEqual(line[line.index("--device") + 1], "/dev/dri/renderD128")
                self.assertEqual(line.count("--device"), 1)
                self.assertEqual("--group-add" in line, groups)

    def test_a_network_only_when_asked_for(self):
        line = kd.Engine("podman").run_command("image", ["true"], Path("/r"), online=True)
        self.assertNotIn("--network", line)

    def test_files_belong_to_the_caller(self):
        podman = self.command("podman")
        self.assertIn("--userns=keep-id", podman)
        self.assertIn(f"{os.getuid()}:{os.getgid()}", podman)
        docker = self.command("docker")
        self.assertNotIn("--userns=keep-id", docker)
        self.assertEqual(docker[docker.index("--user") + 1], "0:0")

    def test_a_shell_takes_input_with_or_without_a_terminal(self):
        for terminal in (True, False):
            with (
                self.subTest(terminal=terminal),
                mock.patch.object(kd.sys.stdin, "isatty", return_value=terminal),
            ):
                line = kd.Engine("podman").run_command("image", ["bash"], Path("/r"), typed=True)
                self.assertIn("--interactive", line)
                self.assertEqual("--tty" in line, terminal)


class CommandTest(unittest.TestCase):
    def quiet(self, function, *arguments) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = function(*arguments)
        return code, out.getvalue() + err.getvalue()

    def test_run_says_what_is_wrong_with_its_words(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a:b.apk").write_bytes(b"")
            cases = {
                "say what to start": [],
                "no-such.apk is not a file": ["no-such.apk"],
                f"{folder} is not a file": [folder],
                "has a colon in its name": [f"{folder}/a:b.apk"],
                "no APP.apk": ["--until", "application", "--class", "org.kitedroid.Main"],
                "give it no --until": [f"{folder}/a.apk", "--until", "screen", "--picture", "a.png"],
                "there is no folder": [f"{folder}/a.apk", "--picture", f"{folder}/none/a.png"],
            }
            (Path(folder) / "a.apk").write_bytes(b"")
            for expected, words in cases.items():
                with self.subTest(expected):
                    code, said = self.quiet(kd.main, ["run", *words])
                    self.assertEqual(code, 1)
                    self.assertIn(expected, said)

    def test_only_a_picture_of_a_likely_size_is_taken_from_the_app(self):
        with tempfile.TemporaryDirectory() as folder:
            written, wanted = Path(folder) / "written", Path(folder) / "wanted.png"
            for left, expected in ((b"", "no picture"), (b"#!/bin/sh\n", "no picture")):
                written.write_bytes(left)
                with self.assertRaisesRegex(kd.Problem, expected):
                    kd.keep_picture(written, wanted)
            with mock.patch.object(kd, "PICTURE_LIMIT", 8), self.assertRaisesRegex(kd.Problem, "too large"):
                written.write_bytes(b"\x89PNG\r\n\x1a\n and more")
                kd.keep_picture(written, wanted)
            self.assertFalse(wanted.exists())
            kd.keep_picture(written, wanted)
            self.assertEqual(wanted.read_bytes(), written.read_bytes())

    def fetched(self, code: int) -> tuple[int, list[str]]:
        """What `kd fetch` runs when every container ends with `code`."""
        asked: list[str] = []

        def in_container(command, online=False):
            asked.append(f"{Path(command[-1]).name} {'online' if online else 'offline'}")
            return code

        with mock.patch.object(kd, "in_container", in_container):
            return kd.main(["fetch"]), asked

    def test_only_the_download_has_a_network(self):
        self.assertEqual(self.fetched(0), (0, ["fetch.py online", "unpack.py offline"]))

    def test_nothing_is_unpacked_after_a_failed_download(self):
        self.assertEqual(self.fetched(1), (1, ["fetch.py online"]))

    def built(self, **codes: int) -> tuple[int, list[str], dict[str, str]]:
        """The exit code of `kd build`, the images in the order they ended, and what each was given to run."""
        ended: list[str] = []
        given: dict[str, str] = {}

        def in_container(command, kind):
            kind = "check" if "glibc_check.py" in command[-1] else kind
            given[kind] = command[-1]
            ended.append(kind)
            return codes.get(kind, 0)

        with mock.patch.object(kd, "in_container", in_container):
            return kd.main(["build"]), ended, given

    def test_the_parts_are_built_each_in_its_image_then_checked(self):
        code, ended, given = self.built()
        self.assertEqual(code, 0)
        self.assertEqual((sorted(ended[:3]), ended[3:]), (["bridge", "build", "media"], ["check"]))
        self.assertIn("-C runtime/native", given["build"])
        # On the oldest glibc we support.
        self.assertIn("-C bridge", given["bridge"])
        self.assertIn("build-media.sh", given["media"])

    def test_after_a_failed_part_nothing_is_checked(self):
        for kind in ("build", "bridge", "media"):
            with self.subTest(kind):
                code, ended, _ = self.built(**{kind: 2})
                self.assertEqual((code, len(ended)), (2, 3))
        self.assertEqual(self.built(check=1)[0], 1)

    def test_every_image_has_its_file(self):
        for kind, path in kd.DOCKERFILES.items():
            with self.subTest(kind):
                self.assertRegex((ROOT / path).read_text(), r"\nFROM \S+@sha256:[0-9a-f]{64}\n")

    def test_tag_follows_the_dockerfile(self):
        with tempfile.TemporaryDirectory() as folder:
            dockerfile = Path(folder) / "Dockerfile"
            dockerfile.write_text("FROM a\n")
            first = kd.image_name("build", dockerfile)
            self.assertEqual(kd.image_name("build", dockerfile), first)
            dockerfile.write_text("FROM b\n")
            self.assertNotEqual(kd.image_name("build", dockerfile), first)
            self.assertRegex(first, r"^kite-droid-build:[0-9a-f]{12}$")


class TestCommandTest(unittest.TestCase):
    def ran(
        self,
        name: str | None,
        codes: tuple[int, ...] = (0,) * 19,
        chip: bool = True,
        fetched: bool = True,
    ):
        """The exit code of `kd test NAME`; for each container its image, the chip and what it runs."""
        asked: list[tuple[str, bool, str]] = []

        def in_container(command, kind="build", gpu=False):
            asked.append((kind, gpu, " ".join(command)))
            return codes[len(asked) - 1]

        def at_once(parts):
            return [in_container(part.command, part.kind, part.gpu) for part in parts]

        def take_app_pictures():
            self.pictures_taken = True
            return 0

        def build_bridge():
            self.bridge_built = True
            return 0

        self.pictures_taken = self.bridge_built = False
        node = mock.Mock(exists=lambda: chip)
        android = mock.Mock(is_dir=lambda: fetched)
        with (
            mock.patch.object(kd, "in_container", in_container),
            mock.patch.object(kd, "at_once", at_once),
            mock.patch.object(kd, "RENDER_NODE", node),
            mock.patch.object(kd, "ANDROID_SYSTEM", android),
            mock.patch.object(kd, "take_app_pictures", take_app_pictures),
            mock.patch.object(kd, "build_bridge", build_bridge),
        ):
            return kd.test(kd.argparse.Namespace(name=name)), asked

    def test_lint_alone(self):
        self.assertEqual(self.ran("lint")[1], [("build", False, "python3 tools/lint.py")])

    def test_the_java_tests_alone(self):
        self.assertEqual(self.ran("java")[1], [("build", False, "python3 tools/java_test.py")])

    def test_no_name_runs_everything_and_only_what_asks_for_the_chip_has_it(self):
        code, asked = self.ran(None)
        self.assertEqual(code, 0)
        self.assertEqual(
            [(kind, gpu) for kind, gpu, _ in asked],
            [
                ("build", False),
                ("build", False),
                ("android", False),
                ("android", True),
                ("android", False),
                ("box", False),
                ("box", True),
                ("desk-android", True),
                ("desk-android", True),
                ("desk-android", True),
                ("desk-android", True),
                ("desk-android", True),
                ("desk-android", True),
                ("desk-android", True),
                ("desk", False),
                ("desk", False),
                ("desk", True),
                ("build", False),
                ("desk-android", True),
            ],
        )
        self.assertEqual(asked[0][2], "python3 tools/lint.py")
        ignored = "--ignore=tests/desk --ignore=tests/apps"
        self.assertTrue(asked[1][2].endswith(f"tests {ignored} -m not in_android"), asked[1][2])
        # The app tests, apart from the other tests inside Android, and between the two all of them.
        apps = "tests/runtime/test_app.py"
        escapes = "tests/runtime/test_box_escape.py"
        installs = "tests/runtime/test_inspect.py"
        fetching = "tests/runtime/test_images.py"
        network = "tests/runtime/test_network.py"
        ignores = (
            f"--ignore={apps} --ignore={escapes} --ignore={installs} --ignore={network} --ignore={fetching}"
        )
        inside = f"tests/runtime {ignores} -m in_android and"
        self.assertTrue(asked[2][2].endswith(f"{inside} not needs_gpu"), asked[2][2])
        self.assertTrue(asked[3][2].endswith(f"{inside} needs_gpu"), asked[3][2])
        self.assertTrue(asked[4][2].endswith(apps), asked[4][2])
        self.assertTrue(asked[5][2].endswith(f"{installs} {network} {fetching}"), asked[5][2])
        self.assertTrue(asked[6][2].endswith(escapes), asked[6][2])
        self.assertTrue((ROOT / apps).is_file() and (ROOT / escapes).is_file())
        windows = "tests/desk/test_app_window.py"
        surfaces = "tests/desk/test_surfaces.py"
        text = "tests/desk/test_text.py"
        launch = "tests/desk/test_launch.py"
        crash = "tests/desk/test_crash.py"
        web = "tests/desk/test_webview.py"
        start = "tests/desk/test_first_start.py"
        documents = "tests/desk/test_documents.py"
        media = "tests/desk/test_media_store.py"
        opening = "tests/desk/test_open.py"
        clips = "tests/desk/test_clipboard.py"
        cares = "tests/desk/test_settings.py"
        life = "tests/desk/test_life.py"
        unseen = " ".join(
            f"tests/desk/test_{name}.py" for name in ("background", "notifications", "media", "alarm")
        )
        permission = "tests/desk/test_permission.py"
        playing = "tests/desk/test_real_media.py"
        camera = "tests/desk/test_camera.py"
        sound = "tests/desk/test_sound.py"
        codecs = "tests/desk/test_codecs.py"
        film = "tests/desk/test_film.py"
        # Dealt out in turn to four containers, and between them all of them.
        queues = (
            (7, (windows, crash, media, permission, camera)),
            (8, (surfaces, web, opening, sound)),
            (9, (text, start, clips, codecs)),
            (10, (launch, documents, cares, film)),
        )
        for number, files in queues:
            self.assertTrue(
                asked[number][2].endswith(" ".join((*files, "-s -m not quiet"))), asked[number][2]
            )
        self.assertTrue(all((ROOT / file).is_file() for file in (windows, surfaces, text)))
        self.assertTrue(asked[11][2].endswith(f"{life} -s -m not quiet"), asked[11][2])
        self.assertTrue(asked[12][2].endswith(f"{unseen} -s -m not quiet"), asked[12][2])
        self.assertTrue(asked[13][2].endswith(f"{playing} -s -m not quiet"), asked[13][2])
        self.assertTrue(asked[14][2].endswith("tests/apps -s"), asked[14][2])
        ignored = (
            windows,
            surfaces,
            text,
            launch,
            crash,
            web,
            start,
            documents,
            media,
            opening,
            clips,
            cares,
            permission,
            sound,
            codecs,
            film,
            camera,
            life,
            *unseen.split(),
            playing,
        )
        others = " ".join(["tests/desk", *(f"--ignore={file}" for file in ignored), "-m"])
        self.assertTrue(asked[15][2].endswith(f"{others} not needs_gpu and not quiet"), asked[15][2])
        self.assertTrue(asked[16][2].endswith(f"{others} needs_gpu and not quiet"), asked[16][2])
        self.assertEqual(asked[17][2], "python3 tools/java_test.py")
        # What measures milliseconds: left out wherever its file is, and run once, last and alone.
        timing = "tests/desk/test_film.py tests/desk/test_alarm.py -s -m quiet"
        self.assertTrue(asked[18][2].endswith(timing), asked[18][2])
        # Every desk part but the one that reads the apps' pictures.
        for _, _, command in [*asked[7:14], *asked[15:17]]:
            self.assertIn("not quiet", command)
        marked = (path for path in (kd.ROOT / "tests").rglob("test_*.py") if path.name != Path(__file__).name)
        found = [path.relative_to(kd.ROOT).as_posix() for path in marked if "mark.quiet" in path.read_text()]
        self.assertEqual(sorted(found), sorted(kd.QUIET))
        self.assertTrue(self.pictures_taken)
        self.assertTrue(self.bridge_built)

    def test_the_apps_alone_draw_first_and_are_then_read(self):
        asked = self.ran("apps")[1]
        self.assertEqual([(kind, gpu) for kind, gpu, _ in asked], [("desk", False)])
        self.assertTrue(asked[0][2].endswith("tests/apps -s"), asked[0][2])
        self.assertTrue(self.pictures_taken)

    def test_a_day_is_an_hour_and_its_short_form_four_minutes(self):
        for name, length in (("day", "60,60"), ("day-short", "12,20")):
            with self.subTest(name):
                asked = self.ran(name)[1]
                self.assertEqual([(kind, gpu) for kind, gpu, _ in asked], [("desk-android", True)])
                self.assertTrue(asked[0][2].startswith(f"env KD_DAY={length} "), asked[0][2])
                self.assertTrue(asked[0][2].endswith("tests/long/day.py -s"), asked[0][2])

    def test_another_name_runs_no_app(self):
        asked = self.ran("something")[1]
        self.assertFalse(self.pictures_taken)
        self.assertFalse(any("tests/apps -s" in command for _, _, command in asked))

    def test_without_android_its_tests_run_where_they_can_say_why_not(self):
        self.assertEqual(self.ran(None, fetched=False)[1][2][0], "build")

    def test_no_chip_is_passed_in_where_there_is_none(self):
        self.assertFalse(any(gpu for _, gpu, _ in self.ran(None, chip=False)[1]))

    def test_a_failure_is_kept(self):
        for failing in range(19):
            codes = tuple(failing + 1 if part == failing else 0 for part in range(19))
            with self.subTest(codes=codes):
                self.assertEqual(self.ran(None, codes)[0], failing + 1)

    def test_a_name_picks_tests_wherever_they_are(self):
        code, asked = self.ran("plan", (0, *(5,) * 16))
        self.assertEqual((code, len(asked)), (0, 17))
        self.assertTrue(all(run.endswith("-k plan") for _, _, run in [*asked[:14], asked[16]]))
        self.assertEqual(asked[15][2], "python3 tools/java_test.py plan")
        self.assertEqual(self.ran("desk", (5, 5, 5, 5, 5, 5, 1, 0, 5, 5, 5, 5, 5, 5, 5, 5, 5))[0], 1)

    def test_a_name_that_picks_nothing_is_not_a_pass(self):
        self.assertEqual(self.ran("no_such_test", (5,) * 17)[0], 5)


class AndroidContainerTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.prepared = self.root / "cache/prepared/abc"
        (self.root / "build").mkdir()
        (self.root / "build/kite-droid.jar").write_bytes(b"")

    def android(self, **named) -> list[str]:
        engine = kd.Engine("podman")
        return engine.android_command("image", ["true"], self.root, self.prepared, **named)

    def values(self, line: list[str], option: str) -> list[str]:
        return [line[i + 1] for i, word in enumerate(line) if word == option]

    def test_it_is_sealed_and_can_change_nothing(self):
        line = self.android()
        for option, value in (
            ("--network", "none"),
            ("--cap-drop", "ALL"),
            ("--security-opt", "no-new-privileges"),
            ("--sysctl", "net.unix.max_dgram_qlen=512"),
            ("--user", "0:0"),
            # Android runs as 10100 in a user space of its own, and the kernel asks for this one (T56).
            ("--cap-add", "SETFCAP"),
        ):
            self.assertEqual(self.values(line, option), [value], option)
        for word in ("--privileged", "--device"):
            self.assertNotIn(word, line)
        volumes = self.values(line, "--volume")
        self.assertTrue(all(volume.endswith(":ro") for volume in volumes), volumes)
        self.assertEqual(line[-2:], ["image", "true"])

    def test_the_desktops_libraries_are_shown_but_cannot_be_changed(self):
        line = self.android(desktop={"lib/libEGL.so.1": Path("/usr/lib/libEGL.so.1.1.0")})
        self.assertIn("/usr/lib/libEGL.so.1.1.0:/host/lib/libEGL.so.1:ro", self.values(line, "--volume"))
        self.assertNotIn("--device", line)

    def test_only_where_boxes_are_made_is_proc_uncovered(self):
        line = self.android(boxes=True)
        self.assertEqual(self.values(line, "--security-opt"), ["no-new-privileges", "unmask=ALL"])

    def test_the_chip_is_the_only_device_and_only_when_asked_for(self):
        self.assertEqual(self.values(self.android(gpu=True), "--device"), [str(kd.RENDER_NODE)])

    def test_what_android_needs_is_where_it_looks(self):
        line = self.android()
        volumes = self.values(line, "--volume")
        for inside, outside in (
            ("/system", "cache/android/system"),
            ("/apex", "cache/android/apex"),
            ("/linkerconfig", "cache/prepared/abc/linkerconfig"),
            ("/data/boot", "cache/prepared/abc/boot"),
            ("/dev/__properties__", "cache/prepared/abc/properties"),
            ("/data/kitedroid", "build/native"),
        ):
            self.assertIn(f"{self.root}/{outside}:{inside}:ro", volumes)
        self.assertIn("KD_PREPARED=/src/cache/prepared/abc", self.values(line, "--env"))
        self.assertIn("KD_NATIVE=/data/kitedroid", self.values(line, "--env"))

    def test_only_the_folders_asked_for_are_shown(self):
        volumes = self.values(self.android(shown=("platform", "build")), "--volume")
        repository = [volume for volume in volumes if volume.split(":")[1].startswith("/src")]
        self.assertEqual(
            repository, [f"{self.root}/platform:/src/platform:ro", f"{self.root}/build:/src/build:ro"]
        )

    def test_preparing_writes_cache_prepared_alone(self):
        line = kd.Engine("podman").prepare_command("image", self.root)
        writable = [volume for volume in self.values(line, "--volume") if not volume.endswith(":ro")]
        self.assertEqual(writable, [f"{self.root}/cache/prepared:/src/cache/prepared"])
        self.assertEqual(self.values(line, "--cap-drop"), ["ALL"])

    def run_kd(self, *words: str, wifi: bool = False) -> list[str]:
        """What `kd run` would start, with the engine and what it needs stood in for."""
        started: list[list[str]] = []

        class Client:
            def __init__(self, line, **options):
                started.append(line)

            def wait(self, timeout=None):
                return 7

            def poll(self):
                return 7

        arguments = kd.parser().parse_args(["run", *words])
        with (
            mock.patch.object(kd, "find_engine", lambda: kd.Engine("podman")),
            mock.patch.object(kd, "prepared_folder", lambda engine, root: self.prepared),
            mock.patch.object(kd, "build_image", lambda engine, root, kind: "image"),
            mock.patch.object(kd.subprocess, "Popen", Client),
            mock.patch.object(kd, "has_wifi", lambda: wifi),
        ):
            self.assertEqual(kd.run(arguments, self.root), 7)
        return started[0]

    def test_run_passes_everything_after_the_class_on(self):
        line = self.run_kd("--log", "I", "--class", "org.kitedroid.Main", "--stay", "-x")
        self.assertEqual(line[-3:], ["org.kitedroid.Main", "--stay", "-x"])
        self.assertEqual(line[line.index("--level") + 1], "I")
        shown = [v.split(":")[1] for v in self.values(line, "--volume") if "/src" in v]
        self.assertEqual(shown, ["/src/platform", "/src/build", "/src/cache/prepared/abc"])

    def test_the_container_sees_that_one_file_of_the_apps_folder(self):
        folder = self.root / "downloads"
        folder.mkdir()
        (folder / "hello.apk").write_bytes(b"")
        (folder / "private.txt").write_bytes(b"")
        line = self.run_kd(str(folder / "hello.apk"), "--until", "application")
        volumes = self.values(line, "--volume")
        self.assertEqual(
            [volume for volume in volumes if str(folder) in volume],
            [f"{folder / 'hello.apk'}:/data/app/base.apk:ro"],
        )
        words = ["org.kitedroid.Main", "--app", "/data/app/base.apk", "--until", "application"]
        self.assertEqual(line[-5:], words)
        self.assertTrue(all(volume.endswith(":ro") for volume in volumes), volumes)

    def test_a_link_is_followed_before_the_engine_is_asked(self):
        (self.root / "real.apk").write_bytes(b"")
        (self.root / "link.apk").symlink_to("real.apk")
        volumes = self.values(self.run_kd(str(self.root / "link.apk")), "--volume")
        self.assertIn(f"{self.root.resolve() / 'real.apk'}:/data/app/base.apk:ro", volumes)

    def test_unanswered_calls_and_wifi_are_told_on_request_only(self):
        start = ("--class", "org.kitedroid.Main")
        quiet = self.values(self.run_kd(*start), "--env")
        self.assertNotIn("KD_CALLS=1", quiet)
        self.assertNotIn("KD_WIFI=1", quiet)
        told = self.values(self.run_kd("--calls", *start, wifi=True), "--env")
        self.assertIn("KD_CALLS=1", told)
        self.assertIn("KD_WIFI=1", told)

    def test_run_needs_the_classes(self):
        (self.root / "build/kite-droid.jar").unlink()
        with self.assertRaisesRegex(kd.Problem, "kd build"):
            self.run_kd("--class", "org.kitedroid.Main")


class AtOnceTest(unittest.TestCase):
    """The containers are stood in for by shells of this computer: what is tested is what `kd` does."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.removed: list[str] = []

        def command_line(engine, command, root, kind, gpu, name):
            return ["sh", "-c", command[0], name]

        patches = (
            mock.patch.object(kd, "find_engine", lambda: kd.Engine("true")),
            mock.patch.object(kd, "command_line", command_line),
        )
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def ran(self, *scripts: str) -> tuple[list[int], str]:
        parts = [kd.Part(f"part {number}", [script]) for number, script in enumerate(scripts)]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            codes = kd.at_once(parts)
        return codes, out.getvalue()

    def test_they_run_at_the_same_time_and_are_printed_in_order(self):
        # The first ends only when the second has started: one after the other would never end.
        pipe = self.folder / "pipe"
        os.mkfifo(pipe)
        codes, said = self.ran(
            f"read line < {pipe}; echo first; echo $line", f"echo go > {pipe}; echo second"
        )
        self.assertEqual(codes, [0, 0])
        self.assertEqual(said.split("\n\n== ")[1:], ["part 0 ==\nfirst\ngo", "part 1 ==\nsecond\n"])

    def test_only_so_many_run_at_the_same_time_the_longest_first(self):
        log = self.folder / "log"
        script = f"echo start >> {log}; sleep 0.2; echo end >> {log}"
        with mock.patch.object(kd, "PARTS_AT_ONCE", 2):
            codes, _ = self.ran(*[script] * 5)
        self.assertEqual(codes, [0] * 5)
        running, most = 0, 0
        for word in log.read_text().split():
            running += 1 if word == "start" else -1
            most = max(most, running)
        self.assertEqual((running, most), (0, 2))
        order = self.folder / "order"
        parts = [kd.Part(str(n), [f"echo {n} >> {order}"], minutes=n) for n in range(4)]
        with mock.patch.object(kd, "PARTS_AT_ONCE", 1), contextlib.redirect_stdout(io.StringIO()):
            kd.at_once(parts)
        self.assertEqual(order.read_text().split(), ["3", "2", "1", "0"])

    def test_every_failure_is_kept_and_named(self):
        codes, said = self.ran("echo fine", "echo oh >&2; exit 3", "exit 5", "kill -9 $$")
        self.assertEqual(codes, [0, 3, 5, 137])
        self.assertIn("== part 1 ==\noh\n", said)
        self.assertIn("Failed: part 1, part 3", said)

    def test_much_output_does_not_stop_a_part(self):
        codes, said = self.ran("sleep 0.2", "head -c 2000000 /dev/zero | tr '\\0' x")
        self.assertEqual(codes, [0, 0])
        self.assertEqual(said.count("x"), 2000000)

    def test_an_interrupt_removes_what_still_runs(self):
        def remove(engine, running):
            for one in running:
                if one.client.poll() is None:
                    self.removed.append(one.name)
                    one.client.kill()
                    one.client.wait()

        with mock.patch.object(kd, "remove", remove), self.assertRaises(KeyboardInterrupt):
            self.ran("true", f"sleep 0.2; kill -TERM {os.getpid()}; exec sleep 30")
        self.assertEqual(len(self.removed), 1, self.removed)
        self.assertTrue(self.removed[0].endswith("-1"), self.removed)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)


class CleanTest(unittest.TestCase):
    def clean(self, root: Path, answer: str, yes: bool = False) -> tuple[list[tuple], str]:
        removed: list[tuple] = []
        listed = "localhost/kite-droid-build:abc\t1 GB\ndocker.io/library/debian:trixie\t124 MB\n"

        def output(engine, *arguments):
            if arguments[0] == "images":
                return listed
            removed.append(arguments)
            return ""

        said = io.StringIO()
        with (
            mock.patch.object(kd, "find_engine", lambda: kd.Engine("podman")),
            mock.patch.object(kd.Engine, "output", output),
            mock.patch("builtins.input", lambda question: answer),
            contextlib.redirect_stdout(said),
        ):
            kd.clean(kd.argparse.Namespace(yes=yes), root)
        return removed, said.getvalue()

    def made(self, folder: str) -> Path:
        root = Path(folder)
        for name in (*kd.MADE, "docs"):
            (root / name).mkdir()
            (root / name / "file").write_text("x")
        return root

    def test_no_keeps_everything(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.made(folder)
            removed, said = self.clean(root, "")
            self.assertEqual(removed, [])
            self.assertTrue((root / "build/file").exists())
            self.assertIn("kite-droid-build:abc", said)

    def test_yes_removes_only_ours(self):
        for answer, yes in (("y", False), ("", True)):
            with self.subTest(yes=yes), tempfile.TemporaryDirectory() as folder:
                root = self.made(folder)
                removed, _ = self.clean(root, answer, yes)
                self.assertEqual(removed, [("rmi", "localhost/kite-droid-build:abc")])
                self.assertEqual(sorted(p.name for p in root.iterdir()), ["docs"])

    def test_a_linked_folder_loses_only_the_link(self):
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as elsewhere:
            (Path(elsewhere) / "kept").write_text("x")
            root = Path(folder)
            (root / "cache").symlink_to(elsewhere)
            self.clean(root, "y")
            self.assertFalse((root / "cache").is_symlink())
            self.assertTrue((Path(elsewhere) / "kept").exists())


if __name__ == "__main__":
    unittest.main()
