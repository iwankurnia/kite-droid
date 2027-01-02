"""Writes the build of the translator for ninja, from the Android.bp files of the pinned sources.

Android's own build system reads the whole of Android first, which takes more memory and disk than an ordinary
computer has. This reads only what the translator needs, and builds only that (docs/translator.md).
"""

from __future__ import annotations

import argparse
import re
import shlex
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from blueprint import BlueprintError, Map, Module, Settings, read_tree
from choose import ARM64, HOST, X86_64, Chooser, System

HERE = Path(__file__).resolve().parent
# A guest library of this name stands in for Android's own of the name behind it.
GUEST = "libnative_bridge_guest_"
LIBRARY_KINDS = ("cc_library", "cc_library_shared", "cc_library_static", "cc_library_host_static")
COMPILED = {".c": "c", ".cc": "cpp", ".cpp": "cpp", ".cxx": "cpp", ".S": "asm", ".s": "asm"}

# Android's own choices that change what the code does; those that only add warnings or debugging are left
# out.
COMMON = [
    # For the tools of the build as well, as in Android's own.
    "-DANDROID",
    "-O2",
    "-w",
    "-fno-exceptions",
    "-fno-strict-aliasing",
    "-ffp-contract=off",
    "-fmessage-length=0",
    "-no-canonical-prefixes",
    "-DNDEBUG",
    "-UDEBUG",
    "-D__compiler_offsetof=__builtin_offsetof",
    "-faddrsig",
    "-fPIC",
    "-ffunction-sections",
    "-fdata-sections",
    "-fstack-protector-strong",
]
ANDROID = [
    "-D__ANDROID_UNAVAILABLE_SYMBOLS_ARE_WEAK__",
    "-fno-short-enums",
    "-funwind-tables",
    "-D_FORTIFY_SOURCE=3",
    "-fstack-clash-protection",
    "-ftrivial-auto-var-init=zero",
    "-Wa,--noexecstack",
    "-nostdlibinc",
]
# Every file of Android may use these without asking for them.
EVERYWHERE = [
    "system/core/include",
    "system/logging/liblog/include",
    "hardware/libhardware/include",
    "frameworks/native/include",
    "frameworks/native/opengl/include",
    "frameworks/av/include",
]
LINK = [
    "-nostdlib",
    "-fuse-ld=lld",
    "-Wl,-z,noexecstack",
    "-Wl,-z,relro",
    "-Wl,-z,now",
    "-Wl,--build-id=md5",
    "-Wl,--gc-sections",
    "-Wl,--icf=safe",
    "-Wl,-z,max-page-size=16384",
    "-Wl,--no-undefined-version",
    "-Wl,--hash-style=gnu",
    "-Wl,--exclude-libs,libunwind.a",
    "-Wl,--strip-debug",
]

RULES = """
ninja_required_version = 1.10
rule cc
  command = $clang $flags -MD -MF $out.d -c $in -o $out
  depfile = $out.d
  deps = gcc
  description = $system $in
rule ar
  command = rm -f $out && $ar rcsD $out @$out.rsp
  rspfile = $out.rsp
  rspfile_content = $in
  description = archive $out
rule object
  command = $clang $flags -nostdlib -r -fuse-ld=lld -o $out $in
  description = object $out
rule link
  command = $clang @$out.rsp -o $out
  rspfile = $out.rsp
  rspfile_content = $flags
  description = link $out
rule prefix
  command = $objcopy --prefix-symbols=$prefix $in $out
  description = rename symbols $out
rule run
  command = rm -rf $folder && mkdir -p $folder && $command
  description = generate $name
rule go
  command = D=$$PWD/$out.go && mkdir -p $$D/src/kite-tool && cp $in $$D/src/kite-tool && $
      for one in $packages; do P=$$D/src/$${one%%=*} && mkdir -p $$P && $
      cp $$(echo $${one#*=} | tr , ' ') $$P || exit 1; done && $
      GO111MODULE=off GOPATH=$$D GOCACHE=$$D/cache GOMAXPROCS=2 go build -o $out kite-tool
  description = tool $out
rule script
  command = printf '%s\\n' '#!/bin/sh' $text > $out && chmod 755 $out
  description = tool $out
"""


@dataclass
class Headers:
    """Where a module's headers are, and the generated ones that must exist before anything uses them."""

    flags: list[str] = field(default_factory=list)
    made: list[str] = field(default_factory=list)

    def add(self, other: Headers) -> None:
        self.flags += [flag for flag in other.flags if flag not in self.flags]
        self.made += [path for path in other.made if path not in self.made]


def once(items: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(items))


def escaped(path: str) -> str:
    return path.replace("$", "$$").replace(" ", "$ ").replace(":", "$:")


class Generator:
    """Paths are relative to the folder of the sources, which is where ninja runs."""

    def __init__(self, sources: Path, out: str, compiler: str, chooser: Chooser, headers: Map) -> None:
        self.sources = sources
        self.out = out
        self.compiler = compiler
        self.chooser = chooser
        self.headers = headers
        self.lines = [
            RULES,
            f"clang = {compiler}/bin/clang",
            f"ar = {compiler}/bin/llvm-ar",
            f"objcopy = {compiler}/bin/llvm-objcopy",
        ]
        self.done: dict[tuple, object] = {}
        # Each library or program of ours, and the shared libraries it needs.
        self.needs: dict[str, list[str]] = {}
        found = sorted((sources / compiler / "lib/clang").iterdir())
        self.runtime = f"{compiler}/lib/clang/{found[-1].name}/lib/linux"

    # ---- small helpers

    def build(
        self, rule: str, outputs: list[str], inputs: list[str], after: Iterable[str] = (), **values
    ) -> None:
        line = f"build {' '.join(map(escaped, outputs))}: {rule} {' '.join(map(escaped, inputs))}"
        implicit = once(values.pop("needs", []))
        if implicit:
            line += " | " + " ".join(map(escaped, implicit))
        waits = once(after)
        if waits:
            line += " || " + " ".join(map(escaped, waits))
        self.lines.append(line)
        for name, value in values.items():
            self.lines.append(f"  {name} = {value.replace(chr(10), ' ')}")

    def find(self, name: str, module: Module, system: System) -> Module:
        """The module of that name; for an ARM64 app, the version that is made for it."""
        if system is ARM64 and GUEST + name in self.chooser.modules:
            return self.chooser.find(GUEST + name)
        return self.chooser.find(name, module.folder)

    def files(self, names: list[str], module: Module, system: System) -> list[str]:
        """Source files as paths: patterns filled in, and groups and generated files followed."""
        result: list[str] = []
        for name in names:
            if name.startswith((":", "//")):
                plain, _, tag = name.partition("{")
                other = self.chooser.find(plain, module.folder)
                if other.kind == "filegroup":
                    result += self.files(self.chooser.chosen(other, system).get("srcs", []), other, system)
                elif other.kind in ("genrule", "cc_genrule", "gensrcs"):
                    made = self.generated(other, system)
                    wanted = tag.removesuffix("}").removeprefix(".")
                    result += [path for path in made if not wanted or path.endswith("/" + wanted)]
                else:
                    raise BlueprintError(f"{module.name}: a {other.kind} ({name}) cannot be a source")
            elif "*" in name:
                folder = self.sources / module.folder
                found = sorted(
                    str(path.relative_to(self.sources)) for path in folder.glob(name) if path.is_file()
                )
                result += found
            else:
                path = f"{module.folder}/{name}"
                if not (self.sources / path).is_file():
                    raise BlueprintError(f"{module.name}: {path} is missing; is it in sources.toml?")
                result.append(path)
        return result

    # ---- generated files

    def tool(self, name: str, module: Module) -> str:
        """The program of that name for the computer that builds."""
        other = self.chooser.find(name, module.folder)
        path = f"{self.out}/tools/{other.name}"
        if ("tool", path) in self.done:
            return path
        self.done["tool", path] = True
        if other.kind.startswith("python_binary"):
            parts = self.chooser.chosen(other, HOST)
            places, needs = self.python(other)
            main = f"{other.folder}/{parts.get('main', parts['srcs'][0])}"
            text = f'PYTHONDONTWRITEBYTECODE=1 PYTHONPATH={":".join(places)} exec python3 {main} "$@"'
            self.build("script", [path], [], needs=needs, text=shlex.quote(text).replace("$", "$$"))
        elif other.kind == "sh_binary":
            return f"{other.folder}/{self.chooser.chosen(other, HOST)['src']}"
        elif other.kind == "blueprint_go_binary":
            main, packages = other.properties, self.go(other)
            needs = [path for files in packages.values() for path in files]
            sources = self.files(main["srcs"], other, HOST)
            places = " ".join(f"{name}={','.join(files)}" for name, files in packages.items())
            self.build("go", [path], sources, needs=needs, packages=places)
        else:
            self.link(other, HOST, path)
        return path

    def go(self, module: Module) -> dict[str, list[str]]:
        """The Go packages that it uses, and the files of each."""
        found: dict[str, list[str]] = {}
        for name in module.properties.get("deps", []):
            other = self.chooser.find(name, module.folder)
            found[other.properties["pkgPath"]] = self.files(other.properties["srcs"], other, HOST)
            found |= self.go(other)
        return found

    def python(self, module: Module) -> tuple[list[str], list[str]]:
        parts = self.chooser.chosen(module, HOST)
        places, needs = [module.folder], self.files(parts.get("srcs", []), module, HOST)
        for name in parts.get("libs", []):
            more, files = self.python(self.chooser.find(name, module.folder))
            places += more
            needs += files
        return once(places), once(needs)

    def generated(self, module: Module, system: System) -> list[str]:
        # A plain genrule's result is the same on every system; a cc_genrule may choose by the system.
        name = f"{module.name}-{system.name}" if module.kind == "cc_genrule" else module.name
        folder = f"{self.out}/gen/{name}"
        parts = self.chooser.chosen(module, system)
        if module.kind == "gensrcs":
            raise BlueprintError(f"{module.name}: gensrcs is not understood yet")
        made = [f"{folder}/{path}" for path in parts.get("out", [])]
        if ("generated", name) in self.done:
            return made
        self.done["generated", name] = True
        inputs = self.files(parts.get("srcs", []), module, system)
        places: dict[str, list[str]] = {}
        needs = list(inputs)
        for tool in parts.get("tools", []):
            places[tool] = [self.tool(tool, module)]
        for tool in parts.get("tool_files", []):
            places[tool] = self.files([tool], module, system)
        for source in parts.get("srcs", []):
            places.setdefault(source, self.files([source], module, system))
        for paths in places.values():
            needs += paths
        first = next(iter(places), "")

        def fill(found: re.Match) -> str:
            word = found[1]
            if word == "in":
                return " ".join(inputs)
            if word == "out":
                return " ".join(made)
            if word == "genDir":
                return folder
            if word.startswith("location"):
                asked = word.partition(" ")[2].strip() or first
                return " ".join(places[asked])
            raise BlueprintError(f"{module.name}: $({word}) is not understood")

        command = re.sub(r"\$\(([^)]*)\)", fill, parts["cmd"].replace("$$", "\0")).replace("\0", "$")
        folders = " ".join(once([folder] + [str(Path(path).parent) for path in made]))
        command = f"mkdir -p {folders} && ( {command} )"
        self.build("run", made, [], needs=needs, name=name, folder=folder, command=command.replace("$", "$$"))
        return made

    # ---- headers

    def toolchain(self, name: str, system: System) -> list[str] | None:
        """Android takes these from the compiler's own package, and so does this."""
        folder = f"{self.compiler}/android_libc++/platform/{'aarch64' if system is ARM64 else 'x86_64'}/lib"
        # Built without exceptions, for the linker.
        plain = folder.replace("/platform/", "/platform_noexcept/")
        unwind = f"{self.runtime}/{'aarch64' if system is ARM64 else 'x86_64'}/libunwind.a"
        builtins = (
            f"{self.runtime}/libclang_rt.builtins-{'aarch64' if system is ARM64 else 'x86_64'}-android.a"
        )
        return {
            "libc++": [f"{folder}/libc++.so"],
            "libc++_static": [f"{folder}/libc++_static.a", f"{folder}/libc++abi.a"],
            "libc++_static_noexcept": [
                f"{plain}/libc++_static_noexcept.a",
                f"{plain}/libc++abi_noexcept.a",
            ],
            "libc++demangle": [f"{folder}/libc++demangle.a"],
            "libc++demangle_noexcept": [f"{plain}/libc++demangle_noexcept.a"],
            "libunwind": [unwind],
            # The same under another name, which LINK does not hide: the C library offers it to everybody.
            "libunwind-exported": [unwind.replace(".a", "-exported.a")],
            "libclang_rt.builtins": [builtins],
        }.get(name)

    def exports(self, module: Module, system: System) -> Headers:
        """The headers that others see who use this module."""
        key = ("exports", id(module), system.name)
        if key in self.done:
            return self.done[key]  # type: ignore[return-value]
        result = self.done[key] = Headers()
        parts = self.chooser.chosen(module, system)
        for name in parts.get("export_include_dirs", []):
            result.flags.append(f"-I{module.folder}/{name}")
        result.flags += [f"-I{folder}" for folder in self.headers.get(module.name, [])]
        for name in parts.get("export_system_include_dirs", []):
            result.flags.append(f"-isystem{module.folder}/{name}")
        for name in parts.get("export_generated_headers", []):
            result.add(self.made_headers(self.chooser.find(name, module.folder), system))
        for kind in ("header", "static", "shared"):
            for name in parts.get(f"export_{kind}_lib_headers", []):
                result.add(self.headers_of(name, module, system))
        for name in parts.get("whole_static_libs", []):
            result.add(self.headers_of(name, module, system))
        return result

    def made_headers(self, module: Module, system: System) -> Headers:
        made = self.generated(module, system)
        name = f"{module.name}-{system.name}" if module.kind == "cc_genrule" else module.name
        folder = f"{self.out}/gen/{name}"
        inner = self.chooser.chosen(module, system).get("export_include_dirs", [])
        return Headers([f"-I{folder}"] + [f"-I{folder}/{name}" for name in inner], made)

    def headers_of(self, name: str, module: Module, system: System) -> Headers:
        if self.toolchain(name, system) or name in ("libc++_headers", "libunwind_headers"):
            # Android's linker takes no C++ library, and names one of these instead.
            return Headers(self.cpp_library(system)) if name.startswith("libc++") else Headers()
        return self.exports(self.find(name, module, system), system)

    def cpp_library(self, system: System) -> list[str]:
        """Where the headers of the C++ library are."""
        common = f"-isystem{self.compiler}/include/c++/v1"
        if not system.android:
            return [f"-isystem{self.compiler}/include/x86_64-unknown-linux-gnu/c++/v1", common]
        kind = "aarch64" if system is ARM64 else "x86_64"
        return [f"-isystem{self.compiler}/android_libc++/platform/{kind}/include/c++/v1", common]

    # ---- code

    def flags(self, module: Module, parts: Map, system: System) -> tuple[dict[str, list[str]], list[str]]:
        """The flags for each language, and the generated headers to wait for."""
        headers = Headers()
        folder = module.folder
        headers.flags += [f"-I{folder}/{name}" for name in parts.get("local_include_dirs", [])]
        headers.flags += [f"-I{name}" for name in parts.get("include_dirs", [])]
        headers.flags.append(f"-I{folder}")
        headers.add(self.exports(module, system))
        for name in parts.get("generated_headers", []):
            headers.add(self.made_headers(self.chooser.find(name, folder), system))
        for kind in ("header_libs", "static_libs", "whole_static_libs", "shared_libs"):
            for name in parts.get(kind, []):
                headers.add(self.headers_of(name, module, system))
        if system.android and parts.get("system_shared_libs") != [] and module.name != "libc_headers":
            headers.add(self.exports(self.chooser.find("libc_headers"), system))
        # These come last: a module's own file of the same name wins.
        headers.flags += [f"-isystem{name}" for name in EVERYWHERE]
        # They belong before those of the C library, which they take in and add to.
        library = [flag for flag in headers.flags if flag.endswith("c++/v1")]
        headers.flags = [flag for flag in headers.flags if flag not in library]
        if not system.android or parts.get("stl") != "none":
            library = self.cpp_library(system)
        cpp = ["-nostdinc++", *library]
        common = [f"--target={system.triple}", *COMMON, *(ANDROID if system.android else []), *system.flags]
        # Some hold two words in one, as in "-include stdio.h".
        own = [word for flag in parts.get("cflags", []) for word in flag.split(" ") if word]
        # Warnings are switched off for all of it, so nobody's -Werror may bring one back.
        own = [flag for flag in own if not re.match(r"-W(?!a,|l,)", flag)]
        rtti = ["-frtti" if parts.get("rtti") else "-fno-rtti"]
        c_standard = parts.get("c_std") or "gnu23"
        standard = parts.get("cpp_std") or "gnu++23"
        standard = {"experimental": "gnu++2c"}.get(standard, standard)
        cppflags = [flag for flag in parts.get("cppflags", []) if not flag.startswith("-W")]
        conly = [flag for flag in parts.get("conlyflags", []) if not flag.startswith("-W")]
        asm = [flag for flag in parts.get("asflags", []) if not flag.startswith("-W")]
        # The order is Soong's: a module's own folders win over those of its libraries, and of the C++
        # library's.
        return {
            "c": [*common, f"-std={c_standard}", *own, *conly, *headers.flags],
            "cpp": [*common, f"-std={standard}", "-fvisibility-inlines-hidden", *rtti, *own, *cppflags]
            + [flag for flag in headers.flags if not flag.startswith("-isystem")]
            + cpp
            + [flag for flag in headers.flags if flag.startswith("-isystem")],
            # Assembler takes none of `cflags`, as with Soong: one of them may bring in a header in C.
            "asm": [*common, "-D__ASSEMBLY__", *asm, *headers.flags],
        }, headers.made

    def objects(self, module: Module, system: System, link: str) -> list[str]:
        parts = self.chooser.chosen(module, system, link)
        if parts.get("enabled") is False:
            raise BlueprintError(f"{module.name} is not meant for {system.name}")
        sources = self.files(parts.get("srcs", []), module, system)
        for name in parts.get("generated_sources", []):
            sources += self.generated(self.chooser.find(name, module.folder), system)
        sources = once(path for path in sources if Path(path).suffix in COMPILED)
        merged = self.chooser.merged(module)
        differs = bool(
            merged.get("static") or merged.get("shared") or "shared:" in str(merged.get("arch", ""))
        )
        folder = f"{self.out}/{system.name}/obj/{module.name}{'-' + link if differs and link else ''}"
        key = ("objects", folder)
        if key in self.done:
            return self.done[key]  # type: ignore[return-value]
        result = self.done[key] = []
        flags, made = self.flags(module, parts, system)
        for path in sources:
            suffix = Path(path).suffix
            kind = COMPILED[suffix]
            inside = path.replace("../", "").removeprefix(module.folder + "/")
            target = f"{folder}/{inside}.o"
            line = " ".join(shlex.quote(flag) for flag in flags[kind]).replace("$", "$$")
            self.build("cc", [target], [path], after=made, flags=line, system=system.name)
            result.append(target)
        return result

    def whole(self, module: Module, system: System, link: str) -> list[str]:
        """The module's objects, and those of the libraries it takes in whole."""
        result = list(self.objects(module, system, link))
        for name in self.chooser.chosen(module, system, link).get("whole_static_libs", []):
            result += self.toolchain(name, system) or self.whole(
                self.chooser.find(name, module.folder), system, "static"
            )
        return once(result)

    def archive(self, module: Module, system: System) -> str:
        path = f"{self.out}/{system.name}/static/{module.name}.a"
        if ("archive", path) not in self.done:
            self.done["archive", path] = True
            inputs = self.whole(module, system, "static")
            archives = [item for item in inputs if item.endswith(".a")]
            if archives:
                raise BlueprintError(f"{module.name}: an archive cannot hold {archives}")
            self.build("ar", [path], inputs)
        return path

    def static_libraries(self, module: Module, system: System, link: str, seen: list[str]) -> list[str]:
        """What is linked in, each followed by what it needs itself."""
        parts = self.chooser.chosen(module, system, link)
        for name in parts.get("static_libs", []):
            ready = self.toolchain(name, system)
            if ready:
                seen += [path for path in ready if path not in seen]
                continue
            # Only shared libraries have a version made for ARM64 apps.
            other = self.chooser.find(name, module.folder)
            path = self.archive(other, system)
            if path not in seen:
                seen.append(path)
                self.static_libraries(other, system, "static", seen)
        for name in parts.get("whole_static_libs", []):
            if not self.toolchain(name, system):
                self.static_libraries(self.chooser.find(name, module.folder), system, "static", seen)
        return seen

    def shared(self, name: str, module: Module, system: System) -> str:
        """The shared library to link with."""
        ready = self.toolchain(name, system)
        if ready:
            return ready[0]
        if system is X86_64 and not name.startswith("libberberis"):
            return self.stand_in(name)
        return self.library(self.find(name, module, system), system)

    def stand_in(self, name: str) -> str:
        """An empty library with the name of one that is in the user's Android.

        Ours only has to ask for it by name. Whether Android really has every function that is
        asked for is checked afterwards, against Android itself (build.py).
        """
        path = f"{self.out}/stand-in/{name}.so"
        if ("stand-in", name) not in self.done:
            self.done["stand-in", name] = True
            flags = f"-x c /dev/null --target={X86_64.triple} -shared -nostdlib -fuse-ld=lld"
            flags += f" -Wl,-soname,{name}.so"
            self.build("link", [path], [], flags=flags)
        return path

    def object_module(self, name: str, module: Module, system: System) -> str:
        """A cc_object: several files made into one object."""
        other = self.chooser.find(name, module.folder)
        path = f"{self.out}/{system.name}/object/{other.name}.o"
        if ("object", path) not in self.done:
            self.done["object", path] = True
            inputs = list(self.objects(other, system, ""))
            inputs += [
                self.object_module(inner, other, system)
                for inner in self.chooser.chosen(other, system).get("objs", [])
            ]
            self.build("object", [path], inputs, flags=f"--target={system.triple}")
        return path

    def library(self, module: Module, system: System) -> str:
        parts = self.chooser.chosen(module, system, "shared")
        stem = parts.get("stem", module.name) + parts.get("suffix", "")
        path = f"{self.out}/{system.name}/shared/{module.name}/{stem}.so"
        if ("library", path) not in self.done:
            self.done["library", path] = True
            self.needs[path] = self.link(module, system, path)
        return path

    def program(self, module: Module, system: System) -> str:
        parts = self.chooser.chosen(module, system)
        path = f"{self.out}/{system.name}/{parts.get('stem', module.name)}{parts.get('suffix', '')}"
        self.needs[path] = self.link(module, system, path)
        return path

    def closure(self, paths: list[str]) -> list[str]:
        """These, and every shared library that one of them needs."""
        found: list[str] = []
        waiting = list(paths)
        while waiting:
            path = waiting.pop(0)
            if path not in found:
                found.append(path)
                waiting += self.needs.get(path, [])
        return found

    def link(self, module: Module, system: System, path: str) -> list[str]:
        """Writes the line that links it; the answer is the shared libraries it needs."""
        program = "binary" in module.kind
        link = "" if program else "shared"
        parts = self.chooser.chosen(module, system, link)
        objects = list(self.objects(module, system, link))
        prefix = parts.get("prefix_symbols")
        whole = [item for item in self.whole(module, system, link) if item not in objects]
        archives = [item for item in whole if item.endswith(".a")]
        objects += [item for item in whole if not item.endswith(".a")]
        statics = self.static_libraries(module, system, link, [])
        flags = [f"--target={system.triple}", *parts.get("ldflags", [])]
        shared: list[str] = []
        needs: list[str] = []
        if system.android:
            flags = [f"--target={system.triple}", *LINK, *parts.get("ldflags", [])]
            names = list(parts.get("shared_libs", []))
            if parts.get("stl") != "none":
                names.append("libc++")
            system_libraries = parts.get("system_shared_libs")
            names += ["libc", "libm", "libdl"] if system_libraries is None else system_libraries
            # libm is asked for by every library, itself included, and under another name than its module's.
            found = [self.shared(name, module, system) for name in names]
            shared = once(other for other in found if other != path)
            statics += self.toolchain("libunwind", system) or []
            statics += self.toolchain("libclang_rt.builtins", system) or []
            if not parts.get("nocrt"):
                kind = "dynamic" if program else "so"
                objects.insert(0, self.object_module(f"crtbegin_{kind}", module, system))
                objects.append(
                    self.object_module("crtend_android" if program else "crtend_so", module, system)
                )
            if not program:
                flags += ["-shared", f"-Wl,-soname,{Path(path).name}"]
            # Stand-ins are empty: what stays open is checked against Android afterwards.
            flags.append("-Wl,--unresolved-symbols=ignore-all" if system is X86_64 else "-Wl,--no-undefined")
        else:
            # A tool of the build is used here only, so it takes everything into itself.
            for name in parts.get("shared_libs", []):
                other = self.chooser.find(name, module.folder)
                statics += [self.archive(other, system)]
                statics += self.static_libraries(other, system, "static", [])
            flags += [f"-L{self.compiler}/lib/x86_64-unknown-linux-gnu", "-fuse-ld=lld", "-nostdlib++"]
            statics += [f"{self.compiler}/lib/x86_64-unknown-linux-gnu/libc++.a"]
            statics += [f"{self.compiler}/lib/x86_64-unknown-linux-gnu/libc++abi.a"]
            flags += ["-lpthread", "-ldl", "-lm", "-Wl,--gc-sections"]
        script = parts.get("version_script")
        if script:
            needs = self.files([script], module, system)
            flags.append(f"-Wl,--version-script,{needs[0]}")
        for script in self.files(parts.get("linker_scripts", []), module, system):
            flags.append(f"-Wl,--script,{script}")
            needs.append(script)
        line = [*(shlex.quote(flag) for flag in flags), *objects]
        if archives:
            line += ["-Wl,--whole-archive", *archives, "-Wl,--no-whole-archive"]
        line += ["-Wl,--start-group", *statics, "-Wl,--end-group", *shared]
        target = f"{path}.plain" if prefix else path
        needs = [*objects, *archives, *statics, *shared, *needs]
        self.build("link", [target], [], needs=needs, flags=" ".join(line).replace("$", "$$"))
        if prefix:
            self.build("prefix", [path], [target], prefix=prefix)
        return shared


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, help="the folder of the fetched sources")
    parser.add_argument("out", help="where to build, relative to that folder")
    arguments = parser.parse_args()
    settings = tomllib.loads((HERE / "package.toml").read_text(encoding="utf-8"))
    sources = arguments.sources
    skipped = tuple(settings["skip"])
    flags = {f"release_flag({name})": value for name, value in settings["release"].items()}
    modules = read_tree(sources, Settings(flags), lambda folder: f"{folder}/".startswith(skipped))
    # Ours come last and win: they stand in for what this build leaves out.
    ours = read_tree(sources, Settings(flags), lambda folder: folder != "ours")
    modules = {name: module for name, module in modules.items() if module.name not in ours} | ours
    chooser = Chooser(modules, settings["variables"], settings["product"])
    generator = Generator(sources, arguments.out, settings["compiler"], chooser, settings["headers"])
    package = []
    for name in settings["x86_64"]["libraries"]:
        package.append((generator.library(chooser.find(name), X86_64), "lib64"))
    programs = [generator.program(chooser.find(name), ARM64) for name in settings["arm64"]["programs"]]
    libraries = [generator.library(chooser.find(name), ARM64) for name in settings["arm64"]["libraries"]]
    package += [(path, "bin/arm64") for path in programs]
    # The x86-64 side finds what it needs in Android; for ARM64 there is nothing but this package.
    package += [
        (path, "lib64/arm64") for path in generator.closure([*programs, *libraries]) if path not in programs
    ]
    target = Path(sources / arguments.out)
    target.mkdir(parents=True, exist_ok=True)
    text = "\n".join(generator.lines) + "\n"
    (target / "build.ninja").write_text(text, encoding="utf-8")
    listing = "".join(f"{path}\t{folder}/{Path(path).name}\n" for path, folder in package)
    (target / "package.txt").write_text(listing, encoding="utf-8")
    print(f"{len(package)} files to make, {text.count(': cc ')} to compile")


if __name__ == "__main__":
    main()
