"""From a module as written to a module as built: its defaults merged, and the parts for one system chosen."""

from __future__ import annotations

from dataclasses import dataclass

from blueprint import BlueprintError, Map, Module, merge


@dataclass(frozen=True)
class System:
    """One kind of computer that code is built for."""

    name: str
    arch: str
    triple: str
    sections: tuple[str, ...]
    """The parts under `target:` that apply, in the order in which they are laid over the rest."""
    flags: tuple[str, ...] = ()
    android: bool = True


ARM64 = System(
    "arm64",
    "arm64",
    # As Android builds itself: the version is that of "the newest there will ever be".
    "aarch64-linux-android10000",
    (
        "linux",
        "bionic",
        "not_windows",
        "linux_arm64",
        "android",
        "android64",
        "android_arm64",
        "native_bridge",
    ),
    # The last one makes weak what Android expects a translator to replace.
    ("-march=armv8-a", "-mbranch-protection=standard", "-D__ANDROID_NATIVE_BRIDGE__"),
)
X86_64 = System(
    "x86_64",
    "x86_64",
    "x86_64-linux-android10000",
    ("linux", "bionic", "not_windows", "linux_x86_64", "android", "android64", "android_x86_64"),
    # What every Android on x86-64 may count on, and nothing that an older computer lacks.
    ("-march=x86-64", "-msse3", "-mssse3", "-msse4.1", "-msse4.2", "-mpopcnt"),
)
HOST = System(
    "host",
    "x86_64",
    "x86_64-linux-gnu",
    (
        "host",
        "linux",
        "not_windows",
        "glibc",
        "linux_x86_64",
        "host_linux",
        "linux_glibc",
        "linux_glibc_x86_64",
    ),
    android=False,
)

# Lists from which `exclude_...` takes things out again.
_EXCLUDABLE = ("srcs", "static_libs", "shared_libs", "header_libs", "whole_static_libs", "generated_sources")


class Chooser:
    """Answers what a module looks like on a system."""

    def __init__(self, modules: dict[str, Module], variables: Map, product: Map) -> None:
        self.modules = modules
        self.variables = variables
        """The values of `soong_config_variables`; those not named take their `conditions_default`."""
        self.product = product
        """The values of `product_variables`; those not named do not apply."""
        self._merged: dict[int, Map] = {}
        self._chosen: dict[tuple[int, str, str], Map] = {}

    def find(self, name: str, folder: str = "") -> Module:
        plain = name.removeprefix(":") if not name.startswith("//") else name
        module = self.modules.get(f"//{folder}:{plain}") or self.modules.get(plain)
        if module is None and plain.startswith("//"):
            module = self.modules.get(plain.partition(":")[2])
        if module is None:
            raise BlueprintError(f"{folder or 'the sources'}: there is no module named {plain}")
        return module

    def merged(self, module: Module) -> Map:
        """The module with everything from its defaults below it."""
        known = self._merged.get(id(module))
        if known is not None:
            return known
        own = dict(module.properties)
        for name, cases in own.pop("soong_config_variables", {}).items():
            own = merge(own, self._case(cases, self.variables.get(name)))
        result: Map = {}
        for name in own.pop("defaults", []):
            inherited = dict(self.merged(self.find(name, module.folder)))
            inherited.pop("name", None)
            result = merge(result, inherited)
        self._merged[id(module)] = result = merge(result, own)
        return result

    @staticmethod
    def _case(cases: Map, value: object) -> Map:
        if isinstance(value, str) and value in cases:
            return dict(cases[value])
        if value is True:
            return {name: part for name, part in cases.items() if name != "conditions_default"}
        return dict(cases.get("conditions_default", {}))

    def chosen(self, module: Module, system: System, link: str = "") -> Map:
        """The module for that system. `link` is "static" or "shared" for a library that can be both."""
        key = (id(module), system.name, link)
        if key in self._chosen:
            return self._chosen[key]
        result = dict(self.merged(module))
        target = result.pop("target", {})
        overlays = [
            result.pop("arch", {}).get(system.arch, {}),
            result.pop("multilib", {}).get("lib64", {}),
            *(target.get(name, {}) for name in system.sections),
        ]
        for name, part in result.pop("product_variables", {}).items():
            if self.product.get(name):
                overlays.append(_filled(part, self.product[name]))
        for part in overlays:
            result = merge(result, part)
        kinds = {kind: result.pop(kind, {}) for kind in ("static", "shared")}
        result = merge(result, kinds.get(link, {}))
        for name in _EXCLUDABLE:
            out = set(result.pop(f"exclude_{name}", []))
            if out:
                result[name] = [item for item in result.get(name, []) if item not in out]
        self._chosen[key] = result
        return result


def _filled(part: Map, value: object) -> Map:
    """`%d` in a product variable's flags stands for its value."""
    return {
        name: [item.replace("%d", str(value)) for item in items] if isinstance(items, list) else items
        for name, items in part.items()
    }
