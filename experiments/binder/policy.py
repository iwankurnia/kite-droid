"""Who may find which part of whom, by Android's rules, from what the installed packages declare. The desktop's
side works it out before an app starts and hands the broker the answer; no running app is asked.

Only what is clearly allowed is: what is missing, unknown or said twice is refused."""

import os
from dataclasses import dataclass, field

LEFT_OUT = os.environ.get("KD_OPEN", "")  # a check to leave out, for the tests that show what it is for


@dataclass(frozen=True)
class Part:
    """A service or a provider."""

    number: int
    name: str
    exported: bool | None = None  # None: the manifest does not say
    permissions: tuple[str, ...] = ()  # each one is needed
    actions: tuple[str, ...] = ()  # of its intent filters
    authority: str = ""  # a provider's


@dataclass(frozen=True)
class App:
    package: str
    uid: int
    signers: frozenset[str]
    parts: tuple[Part, ...] = ()
    defines: dict[str, str] = field(default_factory=dict)  # permission: its protection level
    asks: frozenset[str] = frozenset()  # uses-permission
    granted: frozenset[str] = frozenset()  # of those the person was asked about, the ones with a yes
    sees_packages: frozenset[str] = frozenset()  # <queries>
    sees_actions: frozenset[str] = frozenset()
    sees_authorities: frozenset[str] = frozenset()


def holds(caller: App, permission: str, apps: list[App], left_out: str = LEFT_OUT) -> bool:
    definers = [app for app in apps if permission in app.defines]
    if len(definers) != 1 and left_out != "definer":
        return False  # Nobody's, or claimed by two: whoever came second must not decide
    if permission not in caller.asks and left_out != "asks":
        return False
    level = definers[0].defines[permission] if definers else "normal"
    if level == "normal":
        return True
    if level == "dangerous":
        return permission in caller.granted or left_out == "granted"
    if level == "signature":
        # All of them, and at least one: no signer known is no signer shared.
        same = bool(caller.signers) and caller.signers == definers[0].signers
        return same or left_out == "signature"
    return left_out == "level"  # "signature|privileged" and the like are for a phone's system


def sees(caller: App, owner: App, part: Part) -> bool:
    """Package visibility, as for an app made for Android 11 or later, whatever the caller was made for."""
    return (
        owner.package in caller.sees_packages
        or bool(caller.sees_actions & set(part.actions))
        or bool(part.authority and part.authority in caller.sees_authorities)
    )


def may(caller: App, owner: App, part: Part, apps: list[App], left_out: str = LEFT_OUT) -> bool:
    if caller.uid == owner.uid:
        return caller == owner  # a number belongs to one app: two with the same are a fault of ours
    if part.exported is not True and left_out != "exported":
        return False
    if not sees(caller, owner, part) and left_out != "visible":
        return False
    return all(holds(caller, one, apps, left_out) for one in part.permissions)


def rules(apps: list[App], left_out: str = LEFT_OUT) -> list[str]:
    """What `broker` takes after `--`."""
    return [
        f"{caller.uid}>{owner.uid}:{part.number}"
        for caller in apps
        for owner in apps
        if caller is not owner
        for part in owner.parts
        if may(caller, owner, part, apps, left_out)
    ]
