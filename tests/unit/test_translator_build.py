"""The tools that build the translator (platform/translator): reading Android.bp files, choosing what counts
for a processor, and fetching."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module", autouse=True)
def tools():
    """The files find each other by name, as where they run."""
    sys.path.insert(0, str(ROOT / "platform/translator"))
    yield
    sys.path.pop(0)
    for name in ("blueprint", "choose", "fetch", "generate", "build"):
        found = sys.modules.get(name)
        if found and "translator" in str(found.__file__):
            del sys.modules[name]


def modules(tmp_path: Path, text: str) -> dict:
    from blueprint import Settings, read_tree

    (tmp_path / "Android.bp").write_text(text)
    return read_tree(tmp_path, Settings({}), lambda folder: False)


def test_lists_and_variables_are_added(tmp_path):
    found = modules(
        tmp_path,
        """
        // a comment
        common = ["a.c"]
        cc_library { name: "one", srcs: common + ["b.c"], cflags: ["-DX=" + "1"], static: { srcs: ["c.c"] } }
        """,
    )["one"]
    assert found.kind == "cc_library"
    assert found.properties["srcs"] == ["a.c", "b.c"]
    assert found.properties["cflags"] == ["-DX=1"]
    assert found.properties["static"] == {"srcs": ["c.c"]}


def test_a_broken_file_is_named(tmp_path):
    from blueprint import BlueprintError

    with pytest.raises(BlueprintError, match="Android.bp"):
        modules(tmp_path, 'cc_library { name: "one", srcs: [')


def test_defaults_come_first_and_each_processor_gets_its_own(tmp_path):
    from choose import ARM64, X86_64, Chooser

    found = modules(
        tmp_path,
        """
        cc_defaults { name: "both", srcs: ["both.c"], arch: { arm64: { srcs: ["arm.c"] } } }
        cc_library { name: "one", defaults: ["both"], srcs: ["one.c"],
            arch: { x86_64: { srcs: ["intel.c"], exclude_srcs: ["both.c"] } } }
        """,
    )
    chooser = Chooser(found, {}, {})
    assert sorted(chooser.chosen(chooser.find("one"), ARM64)["srcs"]) == ["arm.c", "both.c", "one.c"]
    assert sorted(chooser.chosen(chooser.find("one"), X86_64)["srcs"]) == ["intel.c", "one.c"]


def test_a_change_that_no_longer_fits_stops(tmp_path):
    from fetch import FetchError, change

    (tmp_path / "a.cc").write_text("old and old")
    entry = {"project": "p", "old": "old", "new": "new", "files": {"a.cc": 1}}
    with pytest.raises(FetchError, match="2 times, not 1"):
        change(tmp_path, [entry])
    assert (tmp_path / "a.cc").read_text() == "old and old"
    change(tmp_path, [{**entry, "files": {"a.cc": 2}}])
    assert (tmp_path / "a.cc").read_text() == "new and new"


def test_every_change_belongs_to_a_pinned_project():
    import tomllib

    folder = ROOT / "platform/translator"
    projects = tomllib.loads((folder / "sources.toml").read_text())["project"]
    changes = tomllib.loads((folder / "changes.toml").read_text())["change"]
    assert {entry["project"] for entry in changes} <= {project["path"] for project in projects}
    assert all(len(project["commit"]) == 40 for project in projects)


def built(tmp_path: Path, text: str, name: str, whole: bool = False) -> str:
    """The build of one ARM64 library that takes neither a C nor a C++ library."""
    from choose import ARM64, Chooser
    from generate import Generator

    (tmp_path / "clang/lib/clang/21").mkdir(parents=True)
    generator = Generator(tmp_path, "out", "clang", Chooser(modules(tmp_path, text), {}, {}), {})
    (generator.whole if whole else generator.objects)(generator.chooser.find(name), ARM64, "")
    return "\n".join(generator.lines)


PLAIN = 'stl: "none", system_shared_libs: [],'


def test_a_flag_of_two_words_becomes_two(tmp_path):
    (tmp_path / "a.c").touch()
    text = f'cc_library_static {{ name: "one", srcs: ["a.c"], cflags: ["-include b.h"], {PLAIN} }}'
    assert " -include b.h " in built(tmp_path, text, "one")


def test_headers_of_a_library_taken_in_whole_are_passed_on(tmp_path):
    (tmp_path / "a.c").touch()
    lines = built(
        tmp_path,
        f"""
        cc_library_static {{ name: "inner", export_include_dirs: ["inside"], {PLAIN} }}
        cc_library_static {{ name: "middle", whole_static_libs: ["inner"], {PLAIN} }}
        cc_library_static {{ name: "one", srcs: ["a.c"], static_libs: ["middle"], {PLAIN} }}
        """,
        "one",
    )
    assert "-I./inside" in lines


def test_only_shared_libraries_have_a_version_for_arm64_apps(tmp_path):
    (tmp_path / "plain.c").touch()
    (tmp_path / "guest.c").touch()
    lines = built(
        tmp_path,
        f"""
        cc_library {{ name: "libx", srcs: ["plain.c"], {PLAIN} }}
        cc_library_shared {{ name: "libnative_bridge_guest_libx", srcs: ["guest.c"], {PLAIN} }}
        cc_library_shared {{ name: "one", whole_static_libs: ["libx"], {PLAIN} }}
        """,
        "one",
        whole=True,
    )
    assert "plain.c" in lines
    assert "guest.c" not in lines


def test_a_library_wins_over_its_description_for_app_developers(tmp_path):
    found = modules(
        tmp_path,
        """
        cc_library { name: "libx", srcs: ["x.c"] }
        ndk_library { name: "libx", symbol_file: "libx.map.txt" }
        """,
    )
    assert found["libx"].kind == found["//.:libx"].kind == "cc_library"
