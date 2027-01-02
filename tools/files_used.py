#!/usr/bin/env python3
"""The list of Android's files that kite-droid uses (step M9.1, platform/files.toml).

    tools/files_used.py list RECORDED   write platform/files.toml and .tsv from what record_files.py saw
    tools/files_used.py tree            make cache/android-used, which holds the listed files and no other
    tools/files_used.py check           name what the list lacks

The list is what was opened, and what no test opens but somebody will need: each group says why. Links and
folders are all kept; they hold nothing.
"""

import argparse
import fnmatch
import json
import os
import re
import shutil
import struct
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LISTED = "platform/files.toml"
TABLE = "platform/files.tsv"
PARTS = ("system", "apex", "product")
# Virtual machines: nothing of ours can start one. Its Java code stays, being on the boot class path, and so
# do the module's settings: without its flags no app gets as far as being checked.
NOT_TAKEN = tuple(
    f"apex/com.android.virt/{one}"
    for one in ("bin/", "lib64/", "etc/fs/", "etc/microdroid", "etc/u-boot.rom")
)
SEEN = "seen"

# Each group beside what was seen: its name, why it is there, and the names it takes (`*` also matches `/`).
RULES = {
    "fonts": ("Scripts and emoji that no test shows.", ["system/fonts/*"]),
    "settings": (
        "Certificates, fonts' lists, languages, keyboards, permissions and Android's own licence notices.",
        ["system/etc/*", "system/usr/*", "system/build.prop"],
    ),
    "framework": (
        "Java code of rare paths. Not the ready-compiled `oat` and `x86_64`: we compile our own.",
        ["system/framework/?*.jar", "system/framework/framework-res.apk"],
    ),
    "times-languages-certificates": (
        "Time zones, languages and certificate authorities, whole.",
        ["apex/com.android.tzdata/*", "apex/com.android.i18n/*", "apex/com.android.conscrypt/*"],
    ),
    "modules": (
        "Libraries, Java code and settings of every module: error paths, rare calls. No virtual machines.",
        [
            "apex/apex-info-list.xml",
            "apex/*/apex_manifest.pb",
            "apex/*/lib64/*",
            "apex/*/javalib/*",
            "apex/*/etc/*",
            "apex/com.android.art/bin/*",
            "apex/com.android.runtime/bin/*",
        ],
    ),
    "web-view": (
        "The web view's own files, whole: which it opens depends on the page.",
        ["product/app/webview/*"],
    ),
    "commands": (
        "Programs that apps start themselves (Runtime.exec).",
        [f"system/bin/{name}" for name in ("sh", "toybox", "toolbox", "getprop", "logcat", "log", "ping")],
    ),
}
LOADED = (
    "Libraries an app may load by name (public.libraries.txt) and the framework's own, loaded at first use."
)
NEEDED = "Named by a kept program or library (DT_NEEDED)."
# Without these nothing starts, whatever a recording says.
ALWAYS = (
    "system/bin/app_process64",
    "system/build.prop",
    "system/etc/fonts.xml",
    "apex/apex-info-list.xml",
    "apex/com.android.art/bin/dex2oat64",
    "apex/com.android.runtime/bin/linker64",
    "apex/com.android.runtime/bin/linkerconfig",
    "apex/com.android.runtime/lib64/bionic/libc.so",
    "system/framework/framework.jar",
    "system/framework/framework-res.apk",
    "product/app/webview/webview.apk",
)


class Problem(Exception):
    """Something the person can act on."""


def files_of(tree: Path) -> set[str]:
    """Every file of the tree by name, links aside."""
    found = set()
    for part in PARTS:
        for place, _, names in os.walk(tree / part):
            for name in names:
                path = os.path.join(place, name)
                if not os.path.islink(path):
                    found.add(os.path.relpath(path, tree))
    return found


def matching(names: set[str], patterns: list[str]) -> set[str]:
    return {
        name
        for name in names
        if not name.startswith(NOT_TAKEN) and any(fnmatch.fnmatchcase(name, one) for one in patterns)
    }


def needed(path: Path) -> list[str]:
    """The libraries that a 64-bit little-endian ELF file names; none for any other file."""
    with path.open("rb") as file:
        head = file.read(64)
        if head[:6] != b"\x7fELF\x02\x01":
            return []
        offset, size, count = struct.unpack_from("<Q", head, 32)[0], *struct.unpack_from("<HH", head, 54)
        file.seek(offset)
        table = file.read(size * count)
        parts = [struct.unpack_from("<IIQQQQ", table, i * size) for i in range(count)]
        loads = [(address, where, length) for kind, _, where, address, _, length in parts if kind == 1]
        entries = []
        for kind, _, where, _, _, length in parts:
            if kind == 2:  # PT_DYNAMIC
                file.seek(where)
                data = file.read(length)
                entries = list(struct.iter_unpack("<qQ", data[: len(data) // 16 * 16]))
        strings = next((value for tag, value in entries if tag == 5), None)
        if strings is None:
            return []
        start = next(
            where + strings - address for address, where, length in loads if 0 <= strings - address < length
        )
        found = []
        for tag, value in entries:
            if tag == 1:
                file.seek(start + value)
                found.append(file.read(256).split(b"\0")[0].decode())
        return found


def libraries(names: set[str]) -> dict[str, list[str]]:
    """Where each library of Android's lies, by its file name."""
    found: dict[str, list[str]] = {}
    for name in sorted(names):
        if name.endswith(".so") and "/lib64/" in name and not name.startswith(NOT_TAKEN):
            found.setdefault(name.rsplit("/", 1)[1], []).append(name)
    return found


def loaded_by_name(tree: Path, known: dict[str, list[str]]) -> set[str]:
    wanted = {name for name in known if name.endswith("_jni.so")}
    for listing in (tree / "system/etc").glob("public.libraries*.txt"):
        wanted |= {line.split()[0] for line in listing.read_text().splitlines() if line[:1].isalpha()}
    return {path for name in wanted for path in known.get(name, [])}


def closure(tree: Path, names: set[str], known: dict[str, list[str]]) -> set[str]:
    """What the programs and libraries of `names` need, and what those need, that is not in `names`."""
    added: set[str] = set()
    todo = list(names)
    while todo:
        for library in needed(tree / todo.pop()):
            places = known.get(library, [])
            # One place of that name is enough: which one the linker takes is its configuration's business.
            if places and not any(place in names or place in added for place in places):
                added.update(places)
                todo.extend(places)
    return added


def groups(tree: Path, seen: set[str]) -> dict[str, tuple[str, set[str]]]:
    everything = files_of(tree)
    opened = {name for name in seen & everything if not name.startswith(NOT_TAKEN)}
    found = {SEEN: ("Opened while the tests, the ten apps, real media and the camera ran.", opened)}
    taken = set(opened)

    def add(name: str, why: str, files: set[str]) -> None:
        found[name] = (why, files - taken)
        taken.update(files)

    for name, (why, patterns) in RULES.items():
        add(name, why, matching(everything, patterns))
    known = libraries(everything)
    add("loaded-by-name", LOADED, loaded_by_name(tree, known))
    add("needed", NEEDED, closure(tree, taken, known))
    return found


def read_list(root: Path = ROOT) -> set[str]:
    tables = tomllib.loads((root / LISTED).read_text(encoding="utf-8"))
    return {name for table in tables.values() for name in table["files"]}


def missing(tree: Path, listed: set[str]) -> list[str]:
    """What the list lacks, or names without there being such a file, one line each."""
    everything = files_of(tree)
    wrong = [f"{name}: listed, but Android has no such file" for name in sorted(listed - everything)]
    wrong += [f"{name}: nothing starts without it" for name in ALWAYS if name in everything - listed]
    for group, (why, patterns) in RULES.items():
        wrong += [
            f"{name}: not listed ({group}: {why})" for name in sorted(matching(everything, patterns) - listed)
        ]
    known = libraries(everything)
    wrong += [f"{name}: not listed ({LOADED})" for name in sorted(loaded_by_name(tree, known) - listed)]
    for name in sorted(listed & everything):
        for library in needed(tree / name):
            places = known.get(library, [])
            if places and not listed.intersection(places):
                wrong.append(f"{places[0]}: not listed, and {name} needs it")
    return wrong


def make_tree(tree: Path, into: Path, listed: set[str]) -> None:
    """Hard links to the listed files, every link and folder, and the manifest: all of it or nothing."""
    if absent := sorted(listed - files_of(tree)):
        raise Problem(f"Android has no {absent[0]}, which {LISTED} lists ({len(absent)} such)")
    staging = into.with_name(into.name + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    for part in PARTS:
        for place, folders, names in os.walk(tree / part):
            relative = Path(place).relative_to(tree)
            (staging / relative).mkdir(parents=True, exist_ok=True)
            for name in [*names, *folders]:
                source, path = Path(place) / name, (relative / name).as_posix()
                if source.is_symlink():
                    os.symlink(os.readlink(source), staging / path)
                elif name in names and path in listed:
                    os.link(source, staging / path)
    shutil.copy2(tree / "manifest.json", staging / "manifest.json")
    shutil.rmtree(into, ignore_errors=True)
    staging.rename(into)


def licences(downloads: Path) -> dict[str, tuple[str, str]]:
    """The project and licence that Google's parts list (sbom.spdx.json) gives for a file."""
    listing = json.loads((downloads / "sbom.spdx.json").read_text(encoding="utf-8"))
    sources = {
        one["spdxElementId"]: one["relatedSpdxElement"]
        .removeprefix("SPDXRef-SOURCE-")
        .removeprefix("SPDXRef-")
        for one in listing["relationships"]
        if one["relationshipType"] == "GENERATED_FROM" and one["relatedSpdxElement"] != "SPDXRef-PLATFORM"
    }
    found = {}
    for one in listing["files"]:
        licence = one.get("licenseConcluded", "NOASSERTION")
        # The list names a licence after the folder that states it: the nearest it says to a project.
        folders = re.findall(r"LicenseRef-((?!Android-|opensourcerequest)[\w.+-]+?)-license", licence)
        project = sources.get(one["SPDXID"]) or " ".join(folders) or "not stated"
        found[one["fileName"].lstrip("/")] = (project, licence.replace("LicenseRef-", ""))
    return found


def table(tree: Path, downloads: Path, listed: set[str]) -> str:
    known = licences(downloads)
    lines = ["file\tbytes\tlicence folder or source\tlicence"]
    for name in sorted(listed):
        row = known.get(name)
        if not row and name.startswith("apex/") and name.count("/") > 1:
            module = name.split("/")[1]
            whole = known.get(f"system/apex/{module}.apex") or known.get(f"system/apex/{module}.capex")
            row = (f"{whole[0]} (of the module)", whole[1]) if whole else None
        project, licence = row or ("not stated", "not stated")
        lines.append(f"{name}\t{(tree / name).stat().st_size}\t{project}\t{licence}")
    return "\n".join(lines) + "\n"


def write_list(root: Path, seen: set[str]) -> None:
    tree = root / "cache/android"
    text = [
        "# The files of Android that kite-droid uses (M9.1). Written by `tools/files_used.py list`.",
        "# Beside them every link and folder of the tree. files.tsv gives each file's size and licence.",
    ]
    for name, (why, files) in groups(tree, seen).items():
        text += ["", f"[{name}]", f"why = {json.dumps(why)}", "files = ["]
        text += [f"    {json.dumps(one)}," for one in sorted(files)]
        text.append("]")
    (root / LISTED).write_text("\n".join(text) + "\n", encoding="utf-8")
    listed = read_list(root)
    (root / TABLE).write_text(table(tree, root / "cache/downloads", listed), encoding="utf-8")


def main(words: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("what", choices=("list", "tree", "check"))
    parser.add_argument("recorded", nargs="?", type=Path)
    arguments = parser.parse_args(words)
    tree = ROOT / "cache/android"
    try:
        if arguments.what == "list":
            if not arguments.recorded:
                raise Problem("`list` needs the file that tools/record_files.py wrote")
            write_list(ROOT, set(arguments.recorded.read_text().splitlines()))
        listed = read_list()
        if arguments.what == "tree":
            make_tree(tree, ROOT / "cache/android-used", listed)
        if wrong := missing(tree, listed):
            print(f"{LISTED} is not whole:\n  " + "\n  ".join(wrong[:40]), file=sys.stderr)
            return 1
        size = sum((tree / name).stat().st_size for name in listed)
        print(f"{len(listed)} files of Android's, {size / 1e6:.0f} MB")
    except (Problem, OSError) as problem:
        print(f"files_used: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
