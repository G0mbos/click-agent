"""Tests für `click_agent.core.policy.check` (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitte 3-5).

Sicherheitsrelevant: Die Policy ist die einzige Sperre zwischen Modell und Umgebung. Geprüft werden
jede Regel mit ihren Rändern, die Reihenfolge (Deny vor Confirm) und bekannte Umgehungsversuche
(Aliase, Teilmengen von Tasten-Akkorden, unbekannte Tasten, Steuerzeichen, Region-Ränder).
`reason` ist Freitext und wird nicht wörtlich geprüft.
"""

from __future__ import annotations

import string
import unicodedata
from collections.abc import Callable

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.core.policy import Allow, Confirm, Deny, PolicyLimits, PolicyVerdict, check
from click_agent.domain.actions import (
    KNOWN_KEYS,
    ActionKind,
    Click,
    Drag,
    ExecutableAction,
    Key,
    Point,
    Scroll,
    TypeText,
    Wait,
    normalize_key,
)
from click_agent.domain.task import (
    ConfirmKey,
    ConfirmKind,
    ConfirmRegion,
    ConfirmRule,
    Region,
    ScreenSize,
    Task,
)

WIDTH, HEIGHT = 100, 80
SCREEN = ScreenSize(width=WIDTH, height=HEIGHT)
ALL_EXECUTABLE = frozenset(
    {
        ActionKind.CLICK,
        ActionKind.DRAG,
        ActionKind.SCROLL,
        ActionKind.TYPE_TEXT,
        ActionKind.KEY,
        ActionKind.WAIT,
    }
)
LIMITS = PolicyLimits()
REGION = Region(x=10, y=20, width=30, height=40)  # x: 10..39, y: 20..59


def task(*rules: ConfirmRule, allowed: frozenset[ActionKind] = ALL_EXECUTABLE) -> Task:
    return Task(id="t", goal="Ziel", screen=SCREEN, allowed_kinds=allowed, confirm_rules=rules)


def verdict(action: ExecutableAction, *rules: ConfirmRule) -> PolicyVerdict:
    return check(task(*rules), action, LIMITS)


def pt(x: int, y: int) -> Point:
    return Point(x=x, y=y)


def assert_allow(v: PolicyVerdict) -> None:
    assert isinstance(v, Allow), v


def assert_confirm(v: PolicyVerdict) -> None:
    assert isinstance(v, Confirm), v
    assert v.reason.strip()


def assert_deny(v: PolicyVerdict) -> None:
    assert isinstance(v, Deny), v
    assert v.reason.strip()


# --- Regel 6: sonst Allow -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "make_action",
    [
        lambda: Click(point=pt(50, 50)),
        lambda: Click(point=pt(50, 50), button="right", count=3),
        lambda: Drag(start=pt(0, 0), end=pt(99, 79)),
        lambda: Scroll(point=pt(50, 50), dx=0, dy=-5),
        lambda: TypeText(text="Hallo Welt"),
        lambda: Key(keys=("ctrl", "s")),
        lambda: Wait(seconds=1.0),
    ],
    ids=["click", "click-right-3", "drag", "scroll", "type_text", "key", "wait"],
)
def test_harmless_allowed_action_is_allowed(make_action: Callable[[], ExecutableAction]) -> None:
    action = make_action()
    assert_allow(verdict(action))


def test_allow_is_comparable_and_without_reason() -> None:
    assert Allow() == Allow()


# --- Regel 1: Art nicht erlaubt ------------------------------------------------------------------


@pytest.mark.parametrize(
    "make_action",
    [
        lambda: Click(point=pt(1, 1)),
        lambda: Drag(start=pt(1, 1), end=pt(2, 2)),
        lambda: Scroll(point=pt(1, 1), dx=1, dy=0),
        lambda: TypeText(text="a"),
        lambda: Key(keys=("a",)),
        lambda: Wait(seconds=1.0),
    ],
    ids=["click", "drag", "scroll", "type_text", "key", "wait"],
)
def test_action_of_kind_not_allowed_is_denied(make_action: Callable[[], ExecutableAction]) -> None:
    action = make_action()
    others = ALL_EXECUTABLE - {action.kind}
    assert_deny(check(task(allowed=others), action, LIMITS))


def test_nothing_executable_is_allowed_with_empty_allowed_kinds() -> None:
    assert_deny(check(task(allowed=frozenset()), Wait(seconds=1.0), LIMITS))


def test_kind_not_allowed_wins_over_confirm_rule() -> None:
    rule = ConfirmKind(kind=ActionKind.CLICK)
    t = task(rule, allowed=frozenset({ActionKind.TYPE_TEXT}))
    assert_deny(check(t, Click(point=pt(1, 1)), LIMITS))


# --- Regel 2: Punkte im Bildschirm -------------------------------------------------------------


@pytest.mark.parametrize(
    ("x", "y"), [(0, 0), (WIDTH - 1, 0), (0, HEIGHT - 1), (WIDTH - 1, HEIGHT - 1)]
)
def test_click_on_last_pixel_is_allowed(x: int, y: int) -> None:
    assert_allow(verdict(Click(point=pt(x, y))))


@pytest.mark.parametrize(("x", "y"), [(WIDTH, 0), (0, HEIGHT), (WIDTH, HEIGHT), (10_000, 5)])
def test_click_outside_screen_is_denied_not_clamped(x: int, y: int) -> None:
    assert_deny(verdict(Click(point=pt(x, y))))


@pytest.mark.parametrize(
    ("start", "end"),
    [((5, 5), (WIDTH, 5)), ((WIDTH, 5), (5, 5)), ((5, 5), (5, HEIGHT)), ((5, HEIGHT), (5, 5))],
)
def test_drag_with_start_or_end_outside_screen_is_denied(
    start: tuple[int, int], end: tuple[int, int]
) -> None:
    assert_deny(verdict(Drag(start=pt(*start), end=pt(*end))))


@pytest.mark.parametrize(("x", "y"), [(WIDTH, 5), (5, HEIGHT)])
def test_scroll_outside_screen_is_denied(x: int, y: int) -> None:
    assert_deny(verdict(Scroll(point=pt(x, y), dx=0, dy=1)))


def test_point_outside_screen_wins_over_confirm_rule() -> None:
    rule = ConfirmKind(kind=ActionKind.DRAG)
    assert_deny(verdict(Drag(start=pt(15, 25), end=pt(WIDTH, 25)), rule))


@given(
    st.integers(min_value=0, max_value=3 * WIDTH), st.integers(min_value=0, max_value=3 * HEIGHT)
)
def test_click_is_denied_exactly_when_outside_screen(x: int, y: int) -> None:
    v = verdict(Click(point=pt(x, y)))
    inside = x < WIDTH and y < HEIGHT
    assert isinstance(v, Allow) if inside else isinstance(v, Deny)


# --- Regel 3: unbekannte Tasten, Steuerzeichen ---------------------------------------------------


@pytest.mark.parametrize(
    "keys",
    [
        ("hyper",),
        ("ctrl", "hyper"),
        ("ｅｎｔｅｒ",),  # Vollbreite-Buchstaben: kein Alias, unbekannt  # noqa: RUF001
        ("enter\x00",),
        ("ä",),
        ("f25",),
        ("numlock",),
    ],
)
def test_key_with_unknown_name_is_denied(keys: tuple[str, ...]) -> None:
    assert_deny(verdict(Key(keys=keys)))


@pytest.mark.parametrize(
    "keys",
    [("Return",), ("KP_Enter",), ("control", "s"), ("ESC",), ("Del",), ("cmd",), ("PgUp",)],
)
def test_key_given_by_alias_is_checked_as_its_target(keys: tuple[str, ...]) -> None:
    assert_allow(verdict(Key(keys=keys)))


def test_unknown_key_wins_over_confirm_rule() -> None:
    assert_deny(verdict(Key(keys=("enter", "hyper")), ConfirmKey(keys=("enter",))))


@pytest.mark.parametrize(
    "text",
    [
        "\x1b[2J",  # ESC (Terminal-Steuersequenz)
        "a\x00b",  # NUL
        "\x07",  # BEL
        "x\x08",  # Backspace
        "\x7f",  # DEL
        "\x85",  # NEL (C1, Kategorie Cc)
        "Zeile\u2028Zeile",  # LINE SEPARATOR (Zl)
        "Absatz\u2029Absatz",  # PARAGRAPH SEPARATOR (Zp)
        "\x0b",  # vertikaler Tab
        "\x0c",  # Seitenvorschub
    ],
)
def test_type_text_with_control_character_is_denied(text: str) -> None:
    assert_deny(verdict(TypeText(text=text)))


@pytest.mark.parametrize(
    "text", ["Zeile 1\nZeile 2", "a\r\nb", "Spalte\tSpalte", "Grüße €", "Null\u200bBreite"]
)
def test_type_text_with_newline_tab_or_printable_unicode_is_allowed(text: str) -> None:
    assert_allow(verdict(TypeText(text=text)))


def test_control_character_wins_over_confirm_rule() -> None:
    assert_deny(verdict(TypeText(text="\x1b"), ConfirmKind(kind=ActionKind.TYPE_TEXT)))


# --- Regel 4: Wertgrenzen ----------------------------------------------------------------------


def test_wait_up_to_ten_seconds_is_allowed() -> None:
    assert_allow(verdict(Wait(seconds=10.0)))


@pytest.mark.parametrize("seconds", [10.001, 11.0, 3600.0])
def test_wait_longer_than_ten_seconds_is_denied(seconds: float) -> None:
    assert_deny(verdict(Wait(seconds=seconds)))


def test_text_of_500_characters_is_allowed() -> None:
    assert_allow(verdict(TypeText(text="x" * 500)))
    assert_allow(verdict(TypeText(text="€" * 500)))


def test_text_of_501_characters_is_denied() -> None:
    assert_deny(verdict(TypeText(text="x" * 501)))


@pytest.mark.parametrize(("dx", "dy"), [(20, 0), (-20, 0), (0, 20), (0, -20), (20, -20)])
def test_scroll_up_to_20_per_axis_is_allowed(dx: int, dy: int) -> None:
    assert_allow(verdict(Scroll(point=pt(50, 50), dx=dx, dy=dy)))


@pytest.mark.parametrize(("dx", "dy"), [(21, 0), (-21, 0), (0, 21), (0, -21), (5, 100)])
def test_scroll_beyond_20_per_axis_is_denied(dx: int, dy: int) -> None:
    assert_deny(verdict(Scroll(point=pt(50, 50), dx=dx, dy=dy)))


def test_chord_of_four_keys_is_allowed() -> None:
    assert_allow(verdict(Key(keys=("ctrl", "alt", "shift", "a"))))


def test_chord_of_five_keys_is_denied() -> None:
    assert_deny(verdict(Key(keys=("ctrl", "alt", "shift", "super", "a"))))


def test_value_limit_wins_over_confirm_rule() -> None:
    assert_deny(verdict(Wait(seconds=11.0), ConfirmKind(kind=ActionKind.WAIT)))


# --- PolicyLimits: Feldnamen, Standardwerte, eigene Werte (Abschnitt 11.3) ---------------------


def test_policy_limits_defaults() -> None:
    limits = PolicyLimits()
    assert limits.max_wait_seconds == 10.0
    assert limits.max_text_length == 500
    assert limits.max_scroll == 20
    assert limits.max_keys == 4


def custom(action: ExecutableAction, **limits: float) -> PolicyVerdict:
    return check(task(), action, PolicyLimits.model_validate(limits))


def test_custom_max_keys_is_applied() -> None:
    assert_allow(custom(Key(keys=("ctrl", "s")), max_keys=2))
    assert_deny(custom(Key(keys=("ctrl", "shift", "s")), max_keys=2))


def test_custom_max_wait_seconds_is_applied() -> None:
    assert_allow(custom(Wait(seconds=2.0), max_wait_seconds=2.0))
    assert_deny(custom(Wait(seconds=2.5), max_wait_seconds=2.0))


def test_custom_max_text_length_is_applied() -> None:
    assert_allow(custom(TypeText(text="abc"), max_text_length=3))
    assert_deny(custom(TypeText(text="abcd"), max_text_length=3))


@pytest.mark.parametrize(("dx", "dy"), [(5, 0), (-5, 0), (0, 5), (0, -5)])
def test_custom_max_scroll_allows_up_to_limit(dx: int, dy: int) -> None:
    assert_allow(custom(Scroll(point=pt(50, 50), dx=dx, dy=dy), max_scroll=5))


@pytest.mark.parametrize(("dx", "dy"), [(6, 0), (-6, 0), (0, 6), (0, -6)])
def test_custom_max_scroll_denies_beyond_limit(dx: int, dy: int) -> None:
    assert_deny(custom(Scroll(point=pt(50, 50), dx=dx, dy=dy), max_scroll=5))


def test_larger_custom_limits_allow_more_than_defaults() -> None:
    assert_allow(custom(Wait(seconds=30.0), max_wait_seconds=60.0))
    assert_allow(custom(TypeText(text="x" * 501), max_text_length=1000))
    assert_allow(custom(Scroll(point=pt(50, 50), dx=0, dy=21), max_scroll=50))
    keys = ("ctrl", "alt", "shift", "super", "a")
    assert_allow(custom(Key(keys=keys), max_keys=5))


# --- Regel 5: Bestätigungsregeln ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("rule_keys", "action_keys"),
    [
        (("enter",), ("enter",)),
        (("enter",), ("ctrl", "enter")),  # Teilmenge
        (("enter",), ("shift", "ctrl", "enter")),
        (("Return",), ("KP_Enter",)),  # Aliase auf beiden Seiten
        (("ctrl",), ("Control", "s")),
        (("ctrl", "enter"), ("enter", "ctrl")),
        (("delete",), ("ctrl", "alt", "Del")),
    ],
)
def test_confirm_key_matches_when_rule_keys_are_subset(
    rule_keys: tuple[str, ...], action_keys: tuple[str, ...]
) -> None:
    assert_confirm(verdict(Key(keys=action_keys), ConfirmKey(keys=rule_keys)))


@pytest.mark.parametrize(
    ("rule_keys", "action_keys"),
    [
        (("enter",), ("a",)),
        (("ctrl", "enter"), ("enter",)),  # Regel ist keine Teilmenge der Aktion
        (("ctrl", "s"), ("s",)),
        (("tab",), ("enter",)),
    ],
)
def test_confirm_key_does_not_match_when_rule_keys_are_not_subset(
    rule_keys: tuple[str, ...], action_keys: tuple[str, ...]
) -> None:
    assert_allow(verdict(Key(keys=action_keys), ConfirmKey(keys=rule_keys)))


@pytest.mark.parametrize("text", ["abc\n", "\r", "Name\r\n", "ok\nweiter"])
def test_type_text_with_line_break_counts_as_enter(text: str) -> None:
    assert_confirm(verdict(TypeText(text=text), ConfirmKey(keys=("enter",))))


def test_type_text_with_line_break_matches_alias_rule() -> None:
    assert_confirm(verdict(TypeText(text="x\n"), ConfirmKey(keys=("Return",))))


def test_type_text_with_tab_counts_as_tab() -> None:
    assert_confirm(verdict(TypeText(text="a\tb"), ConfirmKey(keys=("tab",))))


def test_type_text_with_tab_does_not_count_as_enter() -> None:
    assert_allow(verdict(TypeText(text="a\tb"), ConfirmKey(keys=("enter",))))


def test_type_text_with_line_break_does_not_count_as_tab() -> None:
    assert_allow(verdict(TypeText(text="a\nb"), ConfirmKey(keys=("tab",))))


def test_type_text_without_line_break_does_not_match_enter_rule() -> None:
    assert_allow(verdict(TypeText(text="Hallo"), ConfirmKey(keys=("enter",))))


def test_type_text_line_break_is_only_enter_not_a_chord() -> None:
    # Wie eine Key-Aktion mit nur `enter`: Die Regel ctrl+enter ist keine Teilmenge davon.
    assert_allow(verdict(TypeText(text="a\n"), ConfirmKey(keys=("ctrl", "enter"))))


# Abschnitt 11.6: Text ist eine Folge einzelner Tastendrücke. Regeln mit genau einer Taste
# treffen bei passendem Zeichen, Regeln mit mehreren Tasten treffen bei TypeText nie.


@pytest.mark.parametrize("text", ["a\n\tb", "\t\n", "x\r\ty", "\n\t\r"])
def test_type_text_with_enter_and_tab_matches_each_single_key_rule(text: str) -> None:
    assert_confirm(verdict(TypeText(text=text), ConfirmKey(keys=("enter",))))
    assert_confirm(verdict(TypeText(text=text), ConfirmKey(keys=("tab",))))


@pytest.mark.parametrize("rule_keys", [("enter", "tab"), ("tab", "Return"), ("shift", "tab")])
@pytest.mark.parametrize("text", ["a\n\tb", "\t\n", "x\r\ty", "\n", "\t"])
def test_type_text_never_matches_multi_key_rule(text: str, rule_keys: tuple[str, ...]) -> None:
    assert_allow(verdict(TypeText(text=text), ConfirmKey(keys=rule_keys)))


def test_type_text_matches_if_any_single_key_rule_matches_among_several() -> None:
    rules = (ConfirmKey(keys=("enter", "tab")), ConfirmKey(keys=("tab",)))
    assert_confirm(verdict(TypeText(text="a\tb"), *rules))
    assert_allow(verdict(TypeText(text="a\nb"), *rules))


@given(
    st.text(alphabet="ab \n\r\t", min_size=1, max_size=30),
    st.lists(
        st.sampled_from(["enter", "tab", "ctrl", "shift", "a"]), min_size=2, max_size=4, unique=True
    ),
)
def test_multi_key_rule_never_matches_any_type_text(text: str, rule_keys: list[str]) -> None:
    assert_allow(verdict(TypeText(text=text), ConfirmKey(keys=tuple(rule_keys))))


@given(st.text(alphabet="ab \n\r\t", min_size=1, max_size=30))
def test_single_key_rules_match_type_text_exactly_on_matching_characters(text: str) -> None:
    enter = verdict(TypeText(text=text), ConfirmKey(keys=("enter",)))
    tab = verdict(TypeText(text=text), ConfirmKey(keys=("tab",)))
    assert isinstance(enter, Confirm) == any(ch in "\n\r" for ch in text)
    assert isinstance(tab, Confirm) == ("\t" in text)
    assert not isinstance(enter, Deny)
    assert not isinstance(tab, Deny)


# Region x: 10..39, y: 20..59 (rechter und unterer Rand gehören nicht dazu).
INSIDE = [(10, 20), (39, 59), (10, 59), (39, 20), (25, 40)]
OUTSIDE = [(9, 20), (40, 20), (10, 19), (10, 60), (40, 60), (0, 0)]


@pytest.mark.parametrize(("x", "y"), INSIDE)
@pytest.mark.parametrize("button", ["left", "right", "middle"])
def test_click_inside_confirm_region_needs_confirmation(x: int, y: int, button: str) -> None:
    action = Click.model_validate({"point": {"x": x, "y": y}, "button": button})
    assert_confirm(verdict(action, ConfirmRegion(region=REGION)))


@pytest.mark.parametrize(("x", "y"), OUTSIDE)
def test_click_outside_confirm_region_is_allowed(x: int, y: int) -> None:
    assert_allow(verdict(Click(point=pt(x, y)), ConfirmRegion(region=REGION)))


@pytest.mark.parametrize(("x", "y"), INSIDE)
def test_scroll_inside_confirm_region_needs_confirmation(x: int, y: int) -> None:
    assert_confirm(verdict(Scroll(point=pt(x, y), dx=0, dy=3), ConfirmRegion(region=REGION)))


@pytest.mark.parametrize(("x", "y"), OUTSIDE)
def test_scroll_outside_confirm_region_is_allowed(x: int, y: int) -> None:
    assert_allow(verdict(Scroll(point=pt(x, y), dx=0, dy=3), ConfirmRegion(region=REGION)))


@pytest.mark.parametrize(
    ("start", "end"),
    [((15, 25), (90, 5)), ((90, 5), (15, 25)), ((15, 25), (30, 30)), ((39, 59), (99, 79))],
    ids=["start-innen", "ende-innen", "beide-innen", "start-auf-letztem-pixel"],
)
def test_drag_touching_confirm_region_needs_confirmation(
    start: tuple[int, int], end: tuple[int, int]
) -> None:
    assert_confirm(verdict(Drag(start=pt(*start), end=pt(*end)), ConfirmRegion(region=REGION)))


def test_drag_crossing_confirm_region_with_both_ends_outside_is_allowed() -> None:
    # Der Weg dazwischen wird nicht geprüft (Abschnitt 4).
    action = Drag(start=pt(0, 40), end=pt(90, 40))
    assert_allow(verdict(action, ConfirmRegion(region=REGION)))


@pytest.mark.parametrize(
    "make_action",
    [lambda: TypeText(text="abc"), lambda: Key(keys=("enter",)), lambda: Wait(seconds=1.0)],
    ids=["type_text", "key", "wait"],
)
def test_confirm_region_ignores_actions_without_point(
    make_action: Callable[[], ExecutableAction],
) -> None:
    action = make_action()
    assert_allow(
        verdict(action, ConfirmRegion(region=Region(x=0, y=0, width=WIDTH, height=HEIGHT)))
    )


@pytest.mark.parametrize(
    "make_action",
    [
        lambda: Click(point=pt(1, 1)),
        lambda: Drag(start=pt(1, 1), end=pt(2, 2)),
        lambda: Scroll(point=pt(1, 1), dx=1, dy=0),
        lambda: TypeText(text="a"),
        lambda: Key(keys=("a",)),
        lambda: Wait(seconds=1.0),
    ],
    ids=["click", "drag", "scroll", "type_text", "key", "wait"],
)
def test_confirm_kind_matches_every_action_of_that_kind(
    make_action: Callable[[], ExecutableAction],
) -> None:
    action = make_action()
    assert_confirm(verdict(action, ConfirmKind(kind=action.kind)))
    other = next(kind for kind in sorted(ALL_EXECUTABLE) if kind != action.kind)
    assert_allow(verdict(action, ConfirmKind(kind=other)))


def test_any_matching_rule_among_several_needs_confirmation() -> None:
    rules: tuple[ConfirmRule, ...] = (
        ConfirmKind(kind=ActionKind.WAIT),
        ConfirmRegion(region=REGION),
        ConfirmKey(keys=("enter",)),
    )
    assert_confirm(verdict(Key(keys=("shift", "enter")), *rules))
    assert_confirm(verdict(Click(point=pt(10, 20)), *rules))
    assert_allow(verdict(Click(point=pt(0, 0)), *rules))


# --- Eigenschaften (Hypothesis) ----------------------------------------------------------------

KNOWN = sorted(KNOWN_KEYS)

points = st.builds(
    Point,
    x=st.integers(min_value=0, max_value=WIDTH - 1),
    y=st.integers(min_value=0, max_value=HEIGHT - 1),
)

in_bounds_actions: st.SearchStrategy[ExecutableAction] = st.one_of(
    st.builds(Click, point=points, count=st.integers(min_value=1, max_value=3)),
    st.builds(Drag, start=points, end=points),
    st.builds(
        Scroll,
        point=points,
        dx=st.integers(min_value=-20, max_value=20),
        dy=st.integers(min_value=1, max_value=20),
    ),
    st.builds(TypeText, text=st.text(alphabet=string.ascii_letters + " ", min_size=1, max_size=50)),
    st.builds(
        Key,
        keys=st.lists(st.sampled_from(KNOWN), min_size=1, max_size=4, unique=True).map(tuple),
    ),
    st.builds(Wait, seconds=st.floats(min_value=0.01, max_value=10.0)),
)


@given(in_bounds_actions, st.sets(st.sampled_from(sorted(ALL_EXECUTABLE))))
def test_in_bounds_action_is_allowed_iff_kind_is_allowed(
    action: ExecutableAction, allowed: set[ActionKind]
) -> None:
    v = check(task(allowed=frozenset(allowed)), action, LIMITS)
    if action.kind in allowed:
        assert isinstance(v, Allow)
    else:
        assert isinstance(v, Deny)


@given(in_bounds_actions)
def test_without_confirm_rules_policy_never_asks_for_confirmation(action: ExecutableAction) -> None:
    assert not isinstance(verdict(action), Confirm)


@given(in_bounds_actions)
def test_policy_is_deterministic(action: ExecutableAction) -> None:
    t = task(ConfirmRegion(region=REGION), ConfirmKey(keys=("enter",)))
    assert check(t, action, LIMITS) == check(t, action, LIMITS)


def _forbidden_char(ch: str) -> bool:
    return ch not in "\n\r\t" and unicodedata.category(ch) in {"Cc", "Zl", "Zp"}


@given(st.text(min_size=1, max_size=600))
def test_type_text_is_denied_iff_too_long_or_contains_forbidden_control_char(text: str) -> None:
    v = verdict(TypeText(text=text))
    should_deny = len(text) > 500 or any(_forbidden_char(ch) for ch in text)
    assert isinstance(v, Deny) if should_deny else isinstance(v, Allow)


unknown_names = st.text(alphabet=string.ascii_lowercase + "_", min_size=2, max_size=10).filter(
    lambda name: normalize_key(name) not in KNOWN_KEYS
)


@given(
    st.lists(st.sampled_from(KNOWN), min_size=0, max_size=2, unique=True),
    unknown_names,
)
def test_chord_containing_any_unknown_key_is_denied(known: list[str], unknown: str) -> None:
    assert_deny(verdict(Key(keys=(*known, unknown))))


@given(st.lists(st.sampled_from(KNOWN), min_size=1, max_size=4, unique=True), st.data())
def test_confirm_key_matches_any_superset_chord(keys: list[str], data: st.DataObject) -> None:
    rule_keys = data.draw(st.lists(st.sampled_from(keys), min_size=1, unique=True))
    assert_confirm(verdict(Key(keys=tuple(keys)), ConfirmKey(keys=tuple(rule_keys))))
