"""Begründungen der Policy (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 5).

`reason` ist ein verständlicher deutscher Satz und wird nicht wörtlich geprüft. Geprüft wird nur ein
Schlüsselwort, das die verletzte Regel nennt (Nutzer 2026-12-06), groß/klein-genau.
Damit fällt ein leerer oder ersetzter Text auf, eine Umformulierung bricht keinen Test.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from click_agent.core.policy import Confirm, Deny, PolicyLimits, PolicyVerdict, check
from click_agent.domain.actions import (
    KNOWN_KEYS,
    ActionKind,
    Click,
    ExecutableAction,
    Key,
    Point,
    Scroll,
    TypeText,
    Wait,
)
from click_agent.domain.task import ConfirmKind, ConfirmRule, ScreenSize, Task


def make_task(*rules: ConfirmRule) -> Task:
    return Task(
        id="t",
        goal="Ziel",
        screen=ScreenSize(width=100, height=80),
        allowed_kinds=frozenset(
            {
                ActionKind.CLICK,
                ActionKind.DRAG,
                ActionKind.SCROLL,
                ActionKind.TYPE_TEXT,
                ActionKind.KEY,
                ActionKind.WAIT,
            }
        ),
        confirm_rules=rules,
    )


def deny_reason(action: ExecutableAction) -> str:
    verdict: PolicyVerdict = check(make_task(), action, PolicyLimits())
    assert isinstance(verdict, Deny), verdict
    return verdict.reason


def assert_mentions(text: str, *keywords: str) -> None:
    for keyword in keywords:
        assert keyword in text, (keyword, text)


@pytest.mark.parametrize(
    ("make_action", "keywords"),
    [
        (lambda: Click(point=Point(x=100, y=5)), ("Bildschirm",)),
        (lambda: Key(keys=("ctrl", "foo")), ("unbekannt", "Taste")),
        (lambda: TypeText(text="a\x1bb"), ("Steuerzeichen",)),
        (lambda: Wait(seconds=11.0), ("Wartezeit",)),
        (lambda: TypeText(text="x" * 501), ("Text", "lang")),
        (lambda: Scroll(point=Point(x=5, y=5), dx=0, dy=21), ("Scroll",)),
        (lambda: Key(keys=("ctrl", "alt", "shift", "super", "a")), ("Tasten", "viele")),
    ],
    ids=["outside_screen", "unknown_key", "control_char", "wait", "text", "scroll", "keys"],
)
def test_deny_reason_names_the_violated_rule(
    make_action: Callable[[], ExecutableAction], keywords: tuple[str, ...]
) -> None:
    assert_mentions(deny_reason(make_action()), *keywords)


def test_chord_of_all_known_keys_is_denied_for_size_not_as_unknown() -> None:
    # Regel 3 greift nicht (jede Taste ist bekannt), erst Regel 4 (zu viele Tasten).
    reason = deny_reason(Key(keys=tuple(sorted(KNOWN_KEYS))))
    assert_mentions(reason, "viele")
    assert "unbekannt" not in reason


def test_confirm_reason_names_the_confirmation() -> None:
    verdict = check(
        make_task(ConfirmKind(kind=ActionKind.CLICK)),
        Click(point=Point(x=5, y=5)),
        PolicyLimits(),
    )
    assert isinstance(verdict, Confirm), verdict
    assert_mentions(verdict.reason, "Bestätigung")
