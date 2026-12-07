"""Policy für Aktionen über Refs (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 3).

- `allowed_kinds` gilt auch für `click_ref` und `fill_ref`.
- `FillRef` mit Text folgt den Regeln von `TypeText` (Steuerzeichen, `max_text_length`).
- `ConfirmElement` trifft genau `ClickRef`/`FillRef` mit gleicher Rolle und gleichem
  normalisiertem Namen; `ConfirmRegion` trifft sie nie. Bestehende Regeln bleiben unverändert.

Sicherheitsrelevant: Umgehungsversuche über Schreibweise, Leerraum, Vollbreite und `nth`.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.core.policy import Allow, Confirm, Deny, PolicyLimits, PolicyVerdict, check
from click_agent.domain.actions import (
    ActionKind,
    Click,
    ClickRef,
    ExecutableAction,
    FillRef,
    Key,
    Point,
    TypeText,
)
from click_agent.domain.task import (
    ConfirmElement,
    ConfirmKey,
    ConfirmKind,
    ConfirmRegion,
    ConfirmRule,
    Region,
    ScreenSize,
    Task,
)

ALL_KINDS = frozenset(
    {
        ActionKind.CLICK,
        ActionKind.DRAG,
        ActionKind.SCROLL,
        ActionKind.TYPE_TEXT,
        ActionKind.KEY,
        ActionKind.WAIT,
        ActionKind.CLICK_REF,
        ActionKind.FILL_REF,
    }
)


def task(*rules: ConfirmRule, allowed: frozenset[ActionKind] = ALL_KINDS) -> Task:
    return Task(
        id="t",
        goal="Ziel",
        screen=ScreenSize(width=100, height=80),
        allowed_kinds=allowed,
        confirm_rules=rules,
    )


def verdict(
    action: ExecutableAction, *rules: ConfirmRule, limits: PolicyLimits | None = None
) -> PolicyVerdict:
    return check(task(*rules), action, limits if limits is not None else PolicyLimits())


def click_ref(role: str = "button", name: str = "Bestellen", nth: int = 0) -> ClickRef:
    return ClickRef(ref="ref_5", role=role, name=name, nth=nth)


def fill_ref(
    value: str | bool = "Max", role: str = "textbox", name: str = "Name", nth: int = 0
) -> FillRef:
    return FillRef(ref="ref_6", role=role, name=name, nth=nth, value=value)


def bestellen() -> ConfirmElement:
    return ConfirmElement(role="button", name="Bestellen")


def assert_allow(v: PolicyVerdict) -> None:
    assert isinstance(v, Allow), v


def assert_confirm(v: PolicyVerdict) -> None:
    assert isinstance(v, Confirm), v
    assert v.reason.strip()


def assert_deny(v: PolicyVerdict) -> None:
    assert isinstance(v, Deny), v
    assert v.reason.strip()


# --- allowed_kinds -------------------------------------------------------------------------


def test_click_ref_and_fill_ref_are_allowed_without_rules() -> None:
    assert_allow(verdict(click_ref()))
    assert_allow(verdict(fill_ref()))


def test_click_ref_is_denied_when_kind_not_allowed() -> None:
    v = check(task(allowed=ALL_KINDS - {ActionKind.CLICK_REF}), click_ref(), PolicyLimits())
    assert_deny(v)


def test_fill_ref_is_denied_when_kind_not_allowed() -> None:
    v = check(task(allowed=ALL_KINDS - {ActionKind.FILL_REF}), fill_ref(), PolicyLimits())
    assert_deny(v)


def test_allowing_click_does_not_allow_click_ref() -> None:
    v = check(task(allowed=frozenset({ActionKind.CLICK})), click_ref(), PolicyLimits())
    assert_deny(v)


def test_allowing_type_text_does_not_allow_fill_ref() -> None:
    v = check(task(allowed=frozenset({ActionKind.TYPE_TEXT})), fill_ref(), PolicyLimits())
    assert_deny(v)


def test_denied_kind_wins_over_matching_confirm_element() -> None:
    v = check(task(bestellen(), allowed=frozenset({ActionKind.CLICK})), click_ref(), PolicyLimits())
    assert_deny(v)


# --- FillRef-Text wie TypeText ---------------------------------------------------------------


def test_fill_ref_text_at_max_length_is_allowed() -> None:
    assert_allow(verdict(fill_ref("a" * 500)))


def test_fill_ref_text_over_max_length_is_denied() -> None:
    assert_deny(verdict(fill_ref("a" * 501)))


def test_fill_ref_uses_configured_max_text_length() -> None:
    limits = PolicyLimits(max_text_length=5)
    assert_allow(verdict(fill_ref("abcde"), limits=limits))
    assert_deny(verdict(fill_ref("abcdef"), limits=limits))


@pytest.mark.parametrize("value", ["a\x00b", "\x1b[2J", "a\x07", "x\x7f", "\u202eabc"])
def test_fill_ref_with_control_characters_is_judged_like_type_text(value: str) -> None:
    # Gleiche Entscheidung wie TypeText: die Policy für Text gilt unverändert.
    expected = type(verdict(TypeText(text=value)))
    assert type(verdict(fill_ref(value))) is expected


@pytest.mark.parametrize("value", ["a\x00b", "\x1b[2J", "a\x07"])
def test_fill_ref_with_c0_control_characters_is_denied(value: str) -> None:
    assert_deny(verdict(fill_ref(value)))


@pytest.mark.parametrize("value", ["", "Max Muster", "Müller-Lüdenscheidt", "3", "a@b.de"])
def test_fill_ref_with_normal_text_is_allowed(value: str) -> None:
    assert_allow(verdict(fill_ref(value)))


@given(st.text(min_size=1, max_size=600))
def test_fill_ref_text_gets_same_verdict_type_as_type_text(value: str) -> None:
    assert type(verdict(fill_ref(value))) is type(verdict(TypeText(text=value)))


def test_fill_ref_with_empty_value_is_allowed() -> None:
    # Ein leerer Wert leert das Feld; TypeText kennt keinen leeren Text (min_length=1).
    assert_allow(verdict(fill_ref("")))


@pytest.mark.parametrize("value", [True, False])
def test_fill_ref_with_bool_value_is_allowed(value: bool) -> None:
    assert_allow(verdict(fill_ref(value, role="checkbox", name="AGB")))


def test_fill_ref_bool_value_is_allowed_even_with_tiny_text_limit() -> None:
    assert_allow(verdict(fill_ref(True, role="checkbox"), limits=PolicyLimits(max_text_length=1)))


# --- ConfirmElement --------------------------------------------------------------------------


def test_confirm_element_matches_click_ref_with_same_role_and_name() -> None:
    assert_confirm(verdict(click_ref(), bestellen()))


@pytest.mark.parametrize(
    "name",
    [
        "bestellen",
        "BESTELLEN",
        " Bestellen ",
        "\tBestellen\n",
        "ＢＥＳＴＥＬＬＥＮ",  # Vollbreite  # noqa: RUF001
    ],
)
def test_confirm_element_matches_click_ref_with_normalized_equal_name(name: str) -> None:
    assert_confirm(verdict(click_ref(name=name), bestellen()))


@pytest.mark.parametrize("nth", [0, 1, 7])
def test_confirm_element_matches_regardless_of_nth(nth: int) -> None:
    assert_confirm(verdict(click_ref(nth=nth), bestellen()))


def test_confirm_element_matches_fill_ref_with_same_role_and_name() -> None:
    rule = ConfirmElement(role="checkbox", name="AGB akzeptieren")
    assert_confirm(verdict(fill_ref(True, role="checkbox", name="  agb   AKZEPTIEREN "), rule))


def test_confirm_element_rule_with_messy_name_matches_plain_element() -> None:
    rule = ConfirmElement(role="button", name="  JETZT   bestellen ")
    assert_confirm(verdict(click_ref(name="Jetzt bestellen"), rule))


def test_confirm_element_does_not_match_other_role() -> None:
    assert_allow(verdict(click_ref(role="link"), bestellen()))


@pytest.mark.parametrize(
    "name", ["Bestellen jetzt", "Jetzt bestellen", "Bestelle", "Bestellen!", "Bestel len", ""]
)
def test_confirm_element_does_not_match_other_name(name: str) -> None:
    assert_allow(verdict(click_ref(name=name), bestellen()))


def test_confirm_element_does_not_match_coordinate_click() -> None:
    assert_allow(verdict(Click(point=Point(x=50, y=50)), bestellen()))


def test_confirm_element_does_not_match_type_text_with_same_text() -> None:
    assert_allow(verdict(TypeText(text="Bestellen"), bestellen()))


def test_confirm_element_does_not_match_fill_ref_value() -> None:
    # Der Wert ist kein Name: ein Textfeld "Name" mit Wert "Bestellen" trifft die Regel nicht.
    assert_allow(verdict(fill_ref("Bestellen", role="textbox", name="Name"), bestellen()))


def test_any_of_several_confirm_elements_matches() -> None:
    rules = (ConfirmElement(role="link", name="Löschen"), bestellen())
    assert_confirm(verdict(click_ref(), *rules))


# --- Bestehende Regeln und neue Arten ----------------------------------------------------------


def test_confirm_region_does_not_match_click_ref() -> None:
    whole_screen = ConfirmRegion(region=Region(x=0, y=0, width=100, height=80))
    assert_allow(verdict(click_ref(), whole_screen))


def test_confirm_region_does_not_match_fill_ref() -> None:
    whole_screen = ConfirmRegion(region=Region(x=0, y=0, width=100, height=80))
    assert_allow(verdict(fill_ref(), whole_screen))


def test_confirm_kind_click_ref_matches_every_click_ref() -> None:
    rule = ConfirmKind(kind=ActionKind.CLICK_REF)
    assert_confirm(verdict(click_ref(role="link", name="Irgendwas"), rule))
    assert_allow(verdict(fill_ref(), rule))


def test_confirm_kind_fill_ref_matches_every_fill_ref() -> None:
    rule = ConfirmKind(kind=ActionKind.FILL_REF)
    assert_confirm(verdict(fill_ref(), rule))
    assert_allow(verdict(click_ref(), rule))


def test_confirm_kind_click_does_not_match_click_ref() -> None:
    assert_allow(verdict(click_ref(), ConfirmKind(kind=ActionKind.CLICK)))


def test_confirm_region_still_matches_coordinate_click_next_to_confirm_element() -> None:
    region = ConfirmRegion(region=Region(x=10, y=10, width=20, height=20))
    assert_confirm(verdict(Click(point=Point(x=15, y=15)), region, bestellen()))
    assert_allow(verdict(Click(point=Point(x=50, y=50)), region, bestellen()))


def test_confirm_key_enter_still_matches_key_next_to_confirm_element() -> None:
    assert_confirm(verdict(Key(keys=("enter",)), ConfirmKey(keys=("enter",)), bestellen()))


def test_too_long_fill_ref_is_denied_even_if_confirm_element_matches() -> None:
    rule = ConfirmElement(role="textbox", name="Name")
    assert_deny(verdict(fill_ref("a" * 501), rule))


# --- Property: Schreibweise umgeht die Regel nicht ----------------------------------------------

_WORD = st.text(alphabet="abcdefghijklmnopqrstuvwxyzäöüABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÜ", min_size=1)


@given(
    words=st.lists(_WORD.filter(lambda w: len(w) <= 12), min_size=1, max_size=4),
    gaps=st.lists(st.sampled_from([" ", "  ", "\t", "\n", "\u00a0"]), min_size=5, max_size=5),
    upper=st.booleans(),
)
def test_confirm_element_matches_any_spelling_variant(
    words: list[str], gaps: list[str], upper: bool
) -> None:
    canonical = " ".join(words)
    variant = gaps[0] + gaps[1].join(words) + gaps[-1]
    variant = variant.upper() if upper else variant.lower()
    if len(variant) > 200:
        return
    rule = ConfirmElement(role="button", name=canonical)
    assert_confirm(verdict(click_ref(name=variant), rule))


# --- Version 1.1: FillRef und Tasten (Abschnitt 12.3) -------------------------------------------


@pytest.mark.parametrize("value", ["Max\n", "a\nb", "Max\r", "a\r\nb"])
def test_fill_ref_with_line_break_needs_confirm_under_enter_rule(value: str) -> None:
    assert_confirm(verdict(fill_ref(value), ConfirmKey(keys=("enter",))))


def test_fill_ref_with_tab_needs_confirm_under_tab_rule() -> None:
    assert_confirm(verdict(fill_ref("a\tb"), ConfirmKey(keys=("tab",))))


def test_fill_ref_without_line_break_needs_no_confirm_under_enter_rule() -> None:
    assert_allow(verdict(fill_ref("Max Muster"), ConfirmKey(keys=("enter",))))


@pytest.mark.parametrize("value", [True, False])
@pytest.mark.parametrize("keys", [("enter",), ("tab",)])
def test_fill_ref_bool_presses_no_key(value: bool, keys: tuple[str, ...]) -> None:
    assert_allow(verdict(fill_ref(value, role="checkbox", name="AGB"), ConfirmKey(keys=keys)))


@pytest.mark.parametrize("value", ["a\nb", "a\rb", "a\tb", "ab"])
@pytest.mark.parametrize("keys", [("enter",), ("tab",)])
def test_fill_ref_text_is_judged_like_type_text_under_key_rule(
    value: str, keys: tuple[str, ...]
) -> None:
    rule = ConfirmKey(keys=keys)
    assert type(verdict(fill_ref(value), rule)) is type(verdict(TypeText(text=value), rule))
