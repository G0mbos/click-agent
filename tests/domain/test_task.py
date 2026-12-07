"""Tests für `click_agent.domain.task` (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 4).

Wann eine Bestätigungsregel trifft, prüft `tests/core/test_policy.py` über `check`.
"""

from __future__ import annotations

import re
from random import Random

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.domain.actions import KNOWN_KEYS, ActionKind, Key
from click_agent.domain.task import (
    ConfirmKey,
    ConfirmKind,
    ConfirmRegion,
    ConfirmRule,
    Region,
    ScreenSize,
    Task,
)

SCREEN = ScreenSize(width=1280, height=800)
EXECUTABLE = frozenset(
    {
        ActionKind.CLICK,
        ActionKind.DRAG,
        ActionKind.SCROLL,
        ActionKind.TYPE_TEXT,
        ActionKind.KEY,
        ActionKind.WAIT,
    }
)


def make_task(
    allowed: frozenset[ActionKind] = EXECUTABLE, rules: tuple[ConfirmRule, ...] = ()
) -> Task:
    return Task(id="t", goal="Ziel", screen=SCREEN, allowed_kinds=allowed, confirm_rules=rules)


# --- ScreenSize und Region ---------------------------------------------------------------------


def test_screen_size_accepts_positive_dimensions() -> None:
    size = ScreenSize(width=1, height=1)
    assert (size.width, size.height) == (1, 1)


@pytest.mark.parametrize(("width", "height"), [(0, 10), (10, 0), (-1, 10), (10, -1)])
def test_screen_size_rejects_non_positive_dimensions(width: int, height: int) -> None:
    with pytest.raises(ValidationError):
        ScreenSize(width=width, height=height)


def test_region_accepts_origin_and_positive_size() -> None:
    region = Region(x=0, y=0, width=1, height=1)
    assert (region.x, region.y, region.width, region.height) == (0, 0, 1, 1)


@pytest.mark.parametrize(
    ("x", "y", "width", "height"),
    [(-1, 0, 10, 10), (0, -1, 10, 10), (0, 0, 0, 10), (0, 0, 10, 0), (0, 0, -5, 10)],
)
def test_region_rejects_negative_origin_or_empty_size(
    x: int, y: int, width: int, height: int
) -> None:
    with pytest.raises(ValidationError):
        Region(x=x, y=y, width=width, height=height)


# --- Task ---------------------------------------------------------------------------------------


def test_task_has_no_confirm_rules_by_default() -> None:
    task = Task(id="t", goal="Ziel", screen=SCREEN, allowed_kinds=EXECUTABLE)
    assert task.confirm_rules == ()


def test_task_keeps_its_fields() -> None:
    rule = ConfirmKind(kind=ActionKind.TYPE_TEXT)
    task = make_task(frozenset({ActionKind.CLICK}), (rule,))
    assert task.id == "t"
    assert task.goal == "Ziel"
    assert task.screen == SCREEN
    assert task.allowed_kinds == frozenset({ActionKind.CLICK})
    assert task.confirm_rules == (rule,)


def test_task_accepts_empty_allowed_kinds() -> None:
    # RequestInput und Finish sind immer erlaubt; eine Aufgabe ohne ausführbare Arten ist gültig.
    assert make_task(frozenset()).allowed_kinds == frozenset()


@pytest.mark.parametrize("kind", [ActionKind.REQUEST_INPUT, ActionKind.FINISH])
def test_task_rejects_non_executable_allowed_kinds(kind: ActionKind) -> None:
    with pytest.raises(ValidationError):
        make_task(frozenset({ActionKind.CLICK, kind}))


@pytest.mark.parametrize("kind", [ActionKind.REQUEST_INPUT, ActionKind.FINISH])
def test_task_rejection_names_the_non_executable_kind(kind: ActionKind) -> None:
    expected = re.escape(f"{kind.value} ist keine ausführbare Aktionsart.")
    with pytest.raises(ValidationError, match=expected):
        make_task(frozenset({ActionKind.CLICK, kind}))


def test_task_is_frozen() -> None:
    task = make_task()
    with pytest.raises(ValidationError):
        task.goal = "anderes Ziel"  # type: ignore[misc]


def test_task_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        Task.model_validate(
            {
                "id": "t",
                "goal": "Ziel",
                "screen": {"width": 10, "height": 10},
                "allowed_kinds": ["click"],
                "admin": True,
            }
        )


# --- Bestätigungsregeln -------------------------------------------------------------------------


@pytest.mark.parametrize("kind", [ActionKind.REQUEST_INPUT, ActionKind.FINISH])
def test_confirm_kind_rejects_non_executable_kinds(kind: ActionKind) -> None:
    with pytest.raises(ValidationError):
        ConfirmKind(kind=kind)


@pytest.mark.parametrize("kind", [ActionKind.REQUEST_INPUT, ActionKind.FINISH])
def test_confirm_kind_rejection_names_the_non_executable_kind(kind: ActionKind) -> None:
    expected = re.escape(f"{kind.value} ist keine ausführbare Aktionsart.")
    with pytest.raises(ValidationError, match=expected):
        ConfirmKind(kind=kind)


@pytest.mark.parametrize("kind", sorted(EXECUTABLE))
def test_confirm_kind_accepts_executable_kinds(kind: ActionKind) -> None:
    assert ConfirmKind(kind=kind).kind == kind


def test_confirm_key_normalizes_like_key() -> None:
    assert ConfirmKey(keys=(" Return ",)) == ConfirmKey(keys=("enter",))
    assert ConfirmKey(keys=("Control",)) == ConfirmKey(keys=("ctrl",))


# Abschnitt 11.12: ConfirmKey speichert die Tasten normalisiert und sortiert wie `Key`.


def test_confirm_key_stores_keys_normalized_and_sorted() -> None:
    assert ConfirmKey(keys=("s", "Control")).keys == ("ctrl", "s")
    assert ConfirmKey(keys=("Return", "CTRL")).keys == ("ctrl", "enter")
    assert ConfirmKey(keys=(" Esc ",)).keys == ("escape",)


def test_confirm_key_equality_ignores_order_and_spelling() -> None:
    assert ConfirmKey(keys=("s", "ctrl")) == ConfirmKey(keys=("CTRL", "s"))
    assert ConfirmKey(keys=("enter", "shift", "ctrl")) == ConfirmKey(
        keys=("Control", "Shift", "Return")
    )


# (Schreibweise, normalisierter Name): bekannte Tasten in mehreren Schreibweisen und Aliase.
_SPELLINGS: list[tuple[str, str]] = [(k, k) for k in sorted(KNOWN_KEYS)]
_SPELLINGS += [(k.upper(), k) for k in sorted(KNOWN_KEYS)]
_SPELLINGS += [(f" {k} ", k) for k in sorted(KNOWN_KEYS)]
_SPELLINGS += [
    ("Return", "enter"),
    ("control", "ctrl"),
    ("ESC", "escape"),
    ("del", "delete"),
    ("cmd", "super"),
    ("Option", "alt"),
    ("pgup", "pageup"),
    ("PgDn", "pagedown"),
]

key_chords = st.lists(
    st.sampled_from(_SPELLINGS), min_size=1, max_size=6, unique_by=lambda pair: pair[1]
)


@given(key_chords)
def test_confirm_key_keys_are_sorted_normalized_names(chord: list[tuple[str, str]]) -> None:
    raw = tuple(spelling for spelling, _ in chord)
    expected = tuple(sorted(name for _, name in chord))
    assert ConfirmKey(keys=raw).keys == expected


@given(key_chords, st.randoms(use_true_random=False))
def test_confirm_key_stores_same_keys_as_key_for_any_order(
    chord: list[tuple[str, str]], rnd: Random
) -> None:
    raw = [spelling for spelling, _ in chord]
    shuffled = list(raw)
    rnd.shuffle(shuffled)
    rule = ConfirmKey(keys=tuple(raw))
    assert rule == ConfirmKey(keys=tuple(shuffled))
    assert rule.keys == Key(keys=tuple(shuffled)).keys
    assert rule.keys == tuple(sorted(rule.keys))


@pytest.mark.parametrize(
    "keys",
    [
        (),
        ("",),
        ("   ",),
        ("ctrl+enter",),
        ("+",),
        ("page up",),
        ("a\tb",),
        ("ctrl", "Control"),
        ("enter", "Return"),
    ],
    ids=[
        "leer",
        "leerer-name",
        "nur-leerraum",
        "plus-akkord",
        "nur-plus",
        "leerraum-innen",
        "tab-innen",
        "doppelt-alias",
        "doppelt-enter-return",
    ],
)
def test_confirm_key_rejects_invalid_key_lists_like_key(keys: tuple[str, ...]) -> None:
    # Abschnitt 11.7: dieselbe Validierung wie bei `Key`.
    with pytest.raises(ValidationError):
        ConfirmKey(keys=keys)


def test_confirm_region_keeps_region() -> None:
    region = Region(x=1, y=2, width=3, height=4)
    assert ConfirmRegion(region=region).region == region
