"""Android's rules for who may reach whose part. Each refusal is also tried with its check left out."""

from dataclasses import replace

import pytest

from policy import App, Part, rules

MINE, OTHERS = frozenset({"aa"}), frozenset({"bb"})
PERMISSION = "org.owner.USE"
SERVICE = Part(1, "Service", exported=True, permissions=(PERMISSION,), actions=("org.owner.BIND",))
OWNER = App("org.owner", 10101, MINE, (SERVICE,), defines={PERMISSION: "normal"})
CALLER = App(
    "org.caller", 10102, OTHERS, asks=frozenset({PERMISSION}), sees_packages=frozenset({"org.owner"})
)
THIRD = App("org.third", 10103, OTHERS)
ALLOWED = ["10102>10101:1"]


def owner(level: str = "normal", **part) -> App:
    return replace(OWNER, parts=(replace(SERVICE, **part),), defines={PERMISSION: level})


@pytest.mark.parametrize(
    ("caller", "owning"),
    [
        (CALLER, OWNER),
        (replace(CALLER, sees_packages=frozenset(), sees_actions=frozenset({"org.owner.BIND"})), OWNER),
        (
            replace(CALLER, sees_packages=frozenset(), sees_authorities=frozenset({"org.owner.rows"})),
            owner(authority="org.owner.rows"),
        ),
        (replace(CALLER, asks=frozenset()), owner(permissions=())),
        (replace(CALLER, signers=MINE), owner("signature")),
        (replace(CALLER, granted=frozenset({PERMISSION})), owner("dangerous")),
    ],
)
def test_allowed(caller, owning):
    assert rules([owning, caller, THIRD]) == ALLOWED


@pytest.mark.parametrize(
    ("check", "caller", "owning", "third"),
    [
        ("exported", CALLER, owner(exported=False), THIRD),
        ("exported", CALLER, owner(exported=None), THIRD),
        ("visible", replace(CALLER, sees_packages=frozenset()), OWNER, THIRD),
        ("visible", replace(CALLER, sees_packages=frozenset({"org.third"})), OWNER, THIRD),
        ("asks", replace(CALLER, asks=frozenset()), OWNER, THIRD),
        ("granted", CALLER, owner("dangerous"), THIRD),
        ("signature", CALLER, owner("signature"), THIRD),
        ("signature", replace(CALLER, signers=MINE | OTHERS), owner("signature"), THIRD),
        ("signature", replace(CALLER, signers=frozenset()), owner("signature"), THIRD),
        ("level", replace(CALLER, signers=MINE), owner("signature|privileged"), THIRD),
        ("level", CALLER, owner("something new"), THIRD),
        ("definer", CALLER, replace(OWNER, defines={}), THIRD),
        ("definer", CALLER, OWNER, replace(THIRD, defines={PERMISSION: "normal"})),
    ],
)
def test_refused_and_only_by_this_check(check, caller, owning, third):
    apps = [owning, caller, third]
    assert rules(apps, "") == []
    assert ALLOWED[0] in rules(apps, check)


def test_a_part_without_a_signer_known_on_either_side():
    nobody = frozenset()
    apps = [replace(owner("signature"), signers=nobody), replace(CALLER, signers=nobody)]
    assert rules(apps) == []


def test_two_permissions_are_both_needed():
    both = replace(
        owner(permissions=(PERMISSION, "org.owner.MORE")),
        defines={PERMISSION: "normal", "org.owner.MORE": "normal"},
    )
    assert rules([both, CALLER]) == []


def test_two_apps_of_one_number_reach_nothing():
    assert rules([OWNER, replace(CALLER, uid=OWNER.uid)]) == []
