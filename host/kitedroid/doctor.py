"""`kite-droid doctor`: what this computer has of what kite-droid needs.

`gather` looks at the computer and `judge` says what that means, so each can be tried without the other.
"""

import ctypes
import json
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from . import box, hostlibs, images, network, paths
from .paths import Problem

KERNEL_NEEDED = (5, 9)
GTK_NEEDED = (4, 14)
PORTALS = ("Settings", "FileChooser", "OpenURI", "Notification", "Camera", "ScreenCast")
# getauxval(AT_HWCAP2) and the bit that says FSGSBASE may be used (docs/bridge.md).
AT_HWCAP2, HWCAP2_FSGSBASE = 26, 2
CLONE_NEWUSER, CLONE_NEWNET = 0x10000000, 0x40000000
PROBE_SECONDS = 15
# Run by a Python of its own: GTK may print, stop or be missing, and none of that may touch us.
DESKTOP_PROBE = f"""
import json
found = {{"gtk": None, "gtk_problem": "", "portals": {{}}, "portal_problem": "", "portal_service": False}}
try:
    import gi
    gi.require_version("Gtk", "4.0")
    from gi.repository import Gio, GLib, Gtk
    found["gtk"] = [Gtk.get_major_version(), Gtk.get_minor_version()]
except (ImportError, ValueError) as error:
    found["gtk_problem"] = str(error)
try:
    from gi.repository import Gio, GLib
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    for name in {PORTALS!r}:
        try:
            answer = bus.call_sync(
                "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", ("org.freedesktop.portal." + name, "version")),
                None, Gio.DBusCallFlags.NONE, 5000)
            found["portals"][name] = answer.unpack()[0]
            found["portal_service"] = True
        except GLib.Error as error:
            # Any answer but these two is the portal's own, so it is there and lacks this one.
            remote = Gio.DBusError.get_remote_error(error) or ""
            if remote.endswith((".InvalidArgs", ".UnknownInterface", ".UnknownProperty")):
                found["portal_service"] = True
            found["portal_problem"] = found["portal_problem"] or error.message
except (ImportError, ValueError) as error:
    found["portal_problem"] = str(error)
except Exception as error:
    found["portal_problem"] = str(error)
print(json.dumps(found))
"""
# Makes a user namespace and then a network one, which takes rights in the first: Ubuntu's AppArmor allows the
# first and refuses the second.
# Where Ubuntu looks for packaging/apparmor/kite-droid.
PROFILE = Path("/etc/apparmor.d/kite-droid")
NAMESPACE_PROBE = f"""
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
for flag in ({CLONE_NEWUSER}, {CLONE_NEWNET}):
    if libc.unshare(flag):
        sys.exit(os.strerror(ctypes.get_errno()))
"""


@dataclass(frozen=True)
class Facts:
    """What was seen. The defaults are a computer that has everything."""

    kernel: str = "6.12.0"
    machine: str = "x86_64"
    fsgsbase: bool = True
    bwrap: bool = True
    pasta: bool = True
    # How it keeps apps from the computer's loopback, or why it cannot.
    pasta_closes: tuple[str, ...] = ("--no-map-gw", "--map-host-loopback", "none")
    pasta_problem: str = ""
    nftables: bool = True
    # Why no user namespace could be made, or nothing.
    namespaces_refused: str = ""
    apparmor_restricts: bool = False
    # Our own copy of bwrap, and the AppArmor profile for it, as our packages install them.
    own_bwrap: bool = False
    own_profile: bool = False
    namespaces_switched_off: bool = False
    render_nodes: tuple[str, ...] = ("renderD128",)
    render_nodes_usable: tuple[str, ...] = ("renderD128",)
    library_problem: str = ""
    libraries_missing: tuple[str, ...] = ()
    egl_drivers: tuple[str, ...] = ("50_mesa",)
    mesa_drivers: bool = True
    pipewire_library: bool = True
    pipewire_server: bool = True
    gtk: tuple[int, int] | None = (4, 18)
    gtk_problem: str = ""
    portals: Mapping[str, int] = field(default_factory=lambda: dict.fromkeys(PORTALS, 1))
    portal_problem: str = ""
    # A portal service answered, whatever it offers.
    portal_service: bool = True
    unpackers_missing: tuple[str, ...] = ()
    certificates: bool = True
    android_older: bool = False


@dataclass(frozen=True)
class Check:
    name: str
    # "ok", "limited" (apps run, with less) or "missing" (apps cannot run).
    state: str
    found: str
    means: str = ""
    todo: str = ""
    without: str = ""


def _run(command: list[str]) -> tuple[int, str, str]:
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=PROBE_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        return -1, "", str(error)
    return done.returncode, done.stdout, done.stderr


def _number(path: str) -> int | None:
    try:
        return int(Path(path).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None


def _fsgsbase() -> bool:
    getauxval = ctypes.CDLL(None).getauxval
    getauxval.restype, getauxval.argtypes = ctypes.c_ulong, [ctypes.c_ulong]
    return bool(getauxval(AT_HWCAP2) & HWCAP2_FSGSBASE)


def _namespaces_refused(bwrap: str | None) -> str:
    # With bwrap there, ask it: it is what will make the box, and AppArmor may treat it apart.
    if bwrap:
        command = [bwrap, "--unshare-user", "--unshare-net", "--ro-bind", "/", "/", "true"]
    else:
        command = [sys.executable, "-c", NAMESPACE_PROBE]
    code, _, errors = _run(command)
    if code == 0:
        return ""
    return errors.strip().splitlines()[-1] if errors.strip() else f"it ended with {code}"


def _pipewire_server(environment: Mapping[str, str]) -> bool:
    name = environment.get("PIPEWIRE_REMOTE") or "pipewire-0"
    folder = environment.get("PIPEWIRE_RUNTIME_DIR") or environment.get("XDG_RUNTIME_DIR", "")
    path = name if os.path.isabs(name) else os.path.join(folder, name)
    if not os.path.isabs(path):
        return False
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(PROBE_SECONDS)
        try:
            connection.connect(path)
        except OSError:
            return False
    return True


def _desktop() -> dict:
    code, output, errors = _run([sys.executable, "-c", DESKTOP_PROBE])
    try:
        return json.loads(output.strip().splitlines()[-1])
    except (IndexError, ValueError):
        said = errors.strip().splitlines()[-1:] or [f"it ended with {code}"]
        return {
            "gtk": None,
            "gtk_problem": said[0],
            "portals": {},
            "portal_problem": said[0],
            "portal_service": False,
        }


def _certificates() -> bool:
    """Whether a secure connection can be checked at all."""
    places = ssl.get_default_verify_paths()
    if places.capath and any(Path(places.capath).glob("*.[0-9]")):
        return True
    return ssl.create_default_context().cert_store_stats()["x509_ca"] > 0


def _android_older(environment: Mapping[str, str]) -> bool:
    where = paths.find(environment)
    return images.older(where.android, where.data / "android")


def _pasta_closes() -> tuple[tuple[str, ...], str]:
    program = network.tool("pasta")
    try:
        return tuple(network.closed_ways(program)) if program else (), ""
    except Problem as problem:
        return (), str(problem)


def gather(environment: Mapping[str, str] = os.environ) -> Facts:
    libraries = hostlibs.find()
    own = box.OWN_BWRAP.is_file()
    bwrap = str(box.OWN_BWRAP) if own else shutil.which("bwrap")
    nodes = sorted(Path("/dev/dri").glob("renderD*"))
    desktop = _desktop()
    drivers = tuple(sorted(Path(p).stem for p in libraries.files if p.startswith("egl_vendor.d/")))
    closes, problem = _pasta_closes()
    return Facts(
        kernel=platform.release(),
        machine=platform.machine(),
        fsgsbase=_fsgsbase(),
        bwrap=bwrap is not None,
        pasta=network.tool("pasta") is not None,
        pasta_closes=closes,
        pasta_problem=problem,
        nftables=network.has_rules(),
        namespaces_refused=_namespaces_refused(bwrap),
        apparmor_restricts=_number("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == 1,
        own_bwrap=own,
        own_profile=PROFILE.is_file(),
        namespaces_switched_off=_number("/proc/sys/user/max_user_namespaces") == 0
        or _number("/proc/sys/kernel/unprivileged_userns_clone") == 0,
        render_nodes=tuple(node.name for node in nodes),
        render_nodes_usable=tuple(n.name for n in nodes if os.access(n, os.R_OK | os.W_OK)),
        library_problem=hostlibs.problem(libraries),
        libraries_missing=tuple(sorted(libraries.missing - set(hostlibs.WELCOME))),
        egl_drivers=drivers,
        mesa_drivers=any(
            (place.startswith("dri/") and place.endswith("_dri.so")) or place.startswith("lib/libgallium")
            for place in libraries.files
        ),
        pipewire_library="lib/libpipewire-0.3.so.0" in libraries.files,
        pipewire_server=_pipewire_server(environment),
        gtk=tuple(desktop["gtk"]) if desktop["gtk"] else None,
        gtk_problem=desktop["gtk_problem"],
        portals=desktop["portals"],
        portal_problem=desktop["portal_problem"],
        portal_service=desktop["portal_service"],
        unpackers_missing=tuple(name for name in images.TOOLS if not images.tool(name)),
        certificates=_certificates(),
        android_older=_android_older(environment),
    )


SLOWER = "Apps run, drawn on the processor: slower, and games or web pages may not work."


def _kernel(facts: Facts) -> Check:
    version = re.match(r"(\d+)\.(\d+)", facts.kernel)
    if facts.machine != "x86_64":
        return Check(
            "Processor",
            "missing",
            facts.machine,
            "kite-droid runs on x86-64 only.",
            "Use an x86-64 computer.",
        )
    if not version or (int(version[1]), int(version[2])) < KERNEL_NEEDED:
        return Check(
            "Kernel",
            "missing",
            facts.kernel,
            "The kernel is older than kite-droid needs.",
            f"Update to Linux {KERNEL_NEEDED[0]}.{KERNEL_NEEDED[1]} or later.",
        )
    return Check("Kernel", "ok", facts.kernel)


def _fsgs(facts: Facts) -> Check:
    if facts.fsgsbase:
        return Check("FSGSBASE", "ok", "offered by the processor and the kernel")
    return Check(
        "FSGSBASE",
        "limited",
        "not offered",
        "Android cannot call the desktop's graphics driver without it.",
        "It needs Intel from 2012 or AMD from Zen, Linux 5.9 or later, and no `nofsgsbase` kernel option.",
        SLOWER,
    )


def _bwrap(facts: Facts) -> Check:
    if facts.bwrap:
        return Check("bubblewrap", "ok", "bwrap is there")
    return Check(
        "bubblewrap",
        "missing",
        "bwrap not found",
        "It makes the sealed box each app runs in; no app is started without one.",
        "Install the package `bubblewrap`.",
    )


def _namespaces(facts: Facts) -> Check:
    if not facts.namespaces_refused:
        return Check("User namespaces", "ok", "allowed")
    if facts.namespaces_switched_off:
        todo = (
            "Switched off by a kernel setting: set user.max_user_namespaces above 0 (and, on Debian,"
            " kernel.unprivileged_userns_clone to 1)."
        )
    elif facts.apparmor_restricts:
        todo = "Ubuntu's AppArmor allows them only to programs with a profile. "
        if not facts.own_bwrap:
            todo += "kite-droid's package for Ubuntu brings its own bwrap with one: install that."
        elif not facts.own_profile:
            todo += f"kite-droid's is missing: {PROFILE}. Install the package again."
        else:
            todo += f"Load kite-droid's: `sudo apparmor_parser -r {PROFILE}`."
    else:
        todo = "Something refuses them, such as a container or a security policy. Allow them for bwrap."
    return Check(
        "User namespaces",
        "missing",
        f"refused: {facts.namespaces_refused}",
        "Without them there is no box for an app without root.",
        todo,
    )


def _render_node(facts: Facts) -> Check:
    if facts.render_nodes_usable:
        return Check("Graphics chip", "ok", ", ".join(facts.render_nodes_usable))
    if facts.render_nodes:
        found = f"{', '.join(facts.render_nodes)}: no permission"
        todo = "Add yourself to the group that owns /dev/dri/renderD* (often `render`), then sign in again."
    else:
        found, todo = "no render node in /dev/dri", "Load the graphics driver; a virtual machine needs 3D on."
    return Check("Graphics chip", "limited", found, "The chip cannot be used to draw.", todo, SLOWER)


def _mesa(facts: Facts) -> Check:
    if facts.library_problem:
        found = facts.library_problem
    elif not facts.egl_drivers:
        found = "no EGL driver is listed"
    elif facts.libraries_missing:
        found = f"not found: {', '.join(facts.libraries_missing)}"
    elif any("mesa" in name for name in facts.egl_drivers) and not facts.mesa_drivers:
        found = "Mesa's drivers are not here"
    else:
        return Check("Mesa", "ok", f"EGL drivers: {', '.join(facts.egl_drivers)}")
    return Check(
        "Mesa",
        "limited",
        found,
        "Apps cannot use the desktop's graphics driver.",
        "Install Mesa's EGL, OpenGL ES and DRI drivers.",
        SLOWER,
    )


def _gtk(facts: Facts) -> Check:
    needed = f"{GTK_NEEDED[0]}.{GTK_NEEDED[1]}"
    if facts.gtk and facts.gtk >= GTK_NEEDED:
        return Check("GTK", "ok", f"{facts.gtk[0]}.{facts.gtk[1]}")
    found = f"{facts.gtk[0]}.{facts.gtk[1]}" if facts.gtk else f"not usable: {facts.gtk_problem}"
    return Check(
        "GTK",
        "missing",
        found,
        "kite-droid shows apps' windows with GTK from Python.",
        f"Install GTK {needed} or later for Python (Debian, Ubuntu: `python3-gi gir1.2-gtk-4.0`;"
        " Fedora: `python3-gobject gtk4 gobject-introspection`; Arch: `python-gobject gtk4`).",
    )


def _portals(facts: Facts) -> Check:
    absent = [name for name in PORTALS if name not in facts.portals]
    found = ", ".join(f"{name} {version}" for name, version in facts.portals.items())
    if not absent:
        return Check("Portals", "ok", found)
    if not facts.portal_service:
        found = f"no portal service answered: {facts.portal_problem or 'none is installed'}"
    elif not facts.portals:
        found = f"the service offers none of: {', '.join(PORTALS)}"
    else:
        found = f"{found}; not there: {', '.join(absent)}"
    return Check(
        "Portals",
        "limited",
        found,
        "The desktop's service for file choosers, camera, screen sharing, links and notifications.",
        "Install `xdg-desktop-portal` and the one for your desktop, and run this from a desktop session.",
        "Apps run; what a missing portal gives (files, camera, notifications, dark mode) is not there.",
    )


def _pipewire(facts: Facts) -> Check:
    if not facts.pipewire_library:
        found, todo = "its library is not here", "Install PipeWire's client library (`libpipewire-0.3`)."
    elif not facts.pipewire_server:
        found, todo = "no server answers", "Install and start PipeWire, and run this from a desktop session."
    else:
        return Check("PipeWire", "ok", "library and server")
    return Check("PipeWire", "limited", found, "It carries sound and camera.", todo, "Apps run, silent.")


def _nftables(facts: Facts) -> Check:
    if facts.nftables:
        return Check("nftables", "ok", "there")
    return Check(
        "nftables",
        "limited",
        "not found",
        "It keeps a sealed app's network away from this computer.",
        "Install the package `nftables`.",
        "Apps run without network.",
    )


def _pasta(facts: Facts) -> Check:
    if facts.pasta and facts.pasta_problem:
        return Check(
            "pasta",
            "limited",
            facts.pasta_problem,
            "It gives a sealed app its network, and must not give it this computer's own services.",
            "Install a newer version of the package `passt`.",
            "Apps run without network.",
        )
    if facts.pasta:
        older = "--map-host-loopback" not in facts.pasta_closes
        return Check("pasta", "ok", "there, an older one that --no-map-gw makes safe" if older else "there")
    return Check(
        "pasta",
        "limited",
        "not found",
        "It gives a sealed app its network.",
        "Install the package `passt`.",
        "Apps run without network.",
    )


def _unpackers(facts: Facts) -> Check:
    if not facts.unpackers_missing:
        return Check("Unpacking tools", "ok", "fsck.erofs and debugfs are there")
    packages = " and ".join(f"`{images.TOOLS[name]}`" for name in facts.unpackers_missing)
    return Check(
        "Unpacking tools",
        "limited",
        f"not found: {', '.join(facts.unpackers_missing)}",
        "They unpack Android after `kite-droid setup` has fetched it.",
        f"Install {packages}.",
        "Apps run where Android is here already; it cannot be fetched.",
    )


def _roots(facts: Facts) -> Check:
    if facts.certificates:
        return Check("Root certificates", "ok", "there")
    return Check(
        "Root certificates",
        "limited",
        "none found",
        "Without them no secure connection can be checked, and Android cannot be fetched.",
        "Install the package `ca-certificates`.",
        "Apps run where Android is here already.",
    )


def judge(facts: Facts) -> list[Check]:
    checks = (
        _kernel,
        _fsgs,
        _namespaces,
        _bwrap,
        _render_node,
        _mesa,
        _gtk,
        _portals,
        _pipewire,
        _pasta,
        _nftables,
        _unpackers,
        _roots,
    )
    found = [check(facts) for check in checks]
    if facts.android_older:
        found.append(Check("Android", "limited", images.OLDER))
    return found


def report(checks: list[Check]) -> str:
    words = {"ok": "ok     ", "limited": "LIMITED", "missing": "MISSING"}
    lines = []
    for check in checks:
        lines.append(f"{words[check.state]} {check.name}: {check.found}")
        for label, text in (
            ("What it means", check.means),
            ("What to do", check.todo),
            ("Still works", check.without),
        ):
            if text:
                lines.append(f"          {label}: {text}")
    if any(check.state == "missing" for check in checks):
        lines.append("Apps cannot run here until what is MISSING is there.")
    elif any(check.state == "limited" for check in checks):
        lines.append("Apps can run here, with the limits above.")
    else:
        lines.append("This computer has everything.")
    return "\n".join(lines)
