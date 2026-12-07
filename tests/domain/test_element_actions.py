"""Aktionen über Refs und Bestätigung per Element (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 2).

- `ClickRef` und `FillRef`: Felder mit Mustern und Grenzen, frozen, `extra="forbid"`, ausführbar.
- `ConfirmElement`: `name` wird beim Anlegen normalisiert (NFKC, Leerraum, `casefold`).

Keine Domänenobjekte auf Modulebene (mutmut-Regel), nur Funktionen.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import TypeAdapter, ValidationError

from click_agent.domain.actions import (
    Action,
    ActionKind,
    ClickRef,
    ExecutableAction,
    FillRef,
)
from click_agent.domain.task import ConfirmElement, ScreenSize, Task


def _action_adapter() -> TypeAdapter[Action]:
    return TypeAdapter(Action)


def _executable_adapter() -> TypeAdapter[ExecutableAction]:
    return TypeAdapter(ExecutableAction)


def _target(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {"ref": "ref_7", "role": "button", "name": "Bestellen", "nth": 0}
    data.update(overrides)
    return data


# --- ActionKind ----------------------------------------------------------------------------


def test_new_action_kinds_have_specified_values() -> None:
    assert ActionKind.CLICK_REF.value == "click_ref"
    assert ActionKind.FILL_REF.value == "fill_ref"


# --- ClickRef ------------------------------------------------------------------------------


def test_click_ref_keeps_all_fields_and_carries_its_kind() -> None:
    action = ClickRef(ref="ref_7", role="button", name="Bestellen", nth=2)
    assert action.kind == ActionKind.CLICK_REF
    assert (action.ref, action.role, action.name, action.nth) == ("ref_7", "button", "Bestellen", 2)
    assert action.expectation is None


def test_click_ref_accepts_expectation() -> None:
    action = ClickRef.model_validate(_target(expectation="Danke-Seite erscheint"))
    assert action.expectation == "Danke-Seite erscheint"


@pytest.mark.parametrize("ref", ["ref_1", "ref_9", "ref_10", "ref_999999", "ref_100000"])
def test_click_ref_accepts_refs_matching_pattern(ref: str) -> None:
    assert ClickRef.model_validate(_target(ref=ref)).ref == ref


@pytest.mark.parametrize(
    "ref",
    [
        "ref_0",
        "ref_01",
        "ref_1234567",
        "ref_",
        "ref_-1",
        "REF_1",
        "e12",
        "f1e3",
        " ref_1",
        "ref_1 ",
        "ref_1\n",
        "ref_1a",
        "",
    ],
)
def test_click_ref_rejects_refs_not_matching_pattern(ref: str) -> None:
    with pytest.raises(ValidationError):
        ClickRef.model_validate(_target(ref=ref))


@pytest.mark.parametrize("role", ["a", "button", "spinbutton", "x" * 30])
def test_click_ref_accepts_roles_matching_pattern(role: str) -> None:
    assert ClickRef.model_validate(_target(role=role)).role == role


@pytest.mark.parametrize(
    "role", ["", "Button", "BUTTON", "button1", "menu item", "menu-item", "x" * 31, "knöpf"]
)
def test_click_ref_rejects_roles_not_matching_pattern(role: str) -> None:
    with pytest.raises(ValidationError):
        ClickRef.model_validate(_target(role=role))


@pytest.mark.parametrize("name", ["", "B", "x" * 200, 'Sag "Hallo"', "€" * 200])
def test_click_ref_accepts_names_up_to_200_characters(name: str) -> None:
    assert ClickRef.model_validate(_target(name=name)).name == name


@pytest.mark.parametrize("name", ["x" * 201, "€" * 201])
def test_click_ref_rejects_names_longer_than_200_characters(name: str) -> None:
    with pytest.raises(ValidationError):
        ClickRef.model_validate(_target(name=name))


@pytest.mark.parametrize("nth", [0, 1, 50])
def test_click_ref_accepts_non_negative_nth(nth: int) -> None:
    assert ClickRef.model_validate(_target(nth=nth)).nth == nth


def test_click_ref_rejects_negative_nth() -> None:
    with pytest.raises(ValidationError):
        ClickRef.model_validate(_target(nth=-1))


@pytest.mark.parametrize("missing", ["ref", "role", "name", "nth"])
def test_click_ref_requires_each_target_field(missing: str) -> None:
    data = {k: v for k, v in _target().items() if k != missing}
    with pytest.raises(ValidationError):
        ClickRef.model_validate(data)


def test_click_ref_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ClickRef.model_validate(_target(selector="#bestellen"))


def test_click_ref_has_no_value_field() -> None:
    with pytest.raises(ValidationError):
        ClickRef.model_validate(_target(value="x"))


def test_click_ref_is_frozen() -> None:
    action = ClickRef(ref="ref_1", role="button", name="OK", nth=0)
    with pytest.raises(ValidationError):
        action.ref = "ref_2"  # type: ignore[misc]  # Absicht: frozen prüfen


# --- FillRef -------------------------------------------------------------------------------


def test_fill_ref_keeps_all_fields_and_carries_its_kind() -> None:
    action = FillRef(ref="ref_3", role="textbox", name="Name", nth=0, value="Max Muster")
    assert action.kind == ActionKind.FILL_REF
    assert (action.ref, action.role, action.name, action.nth) == ("ref_3", "textbox", "Name", 0)
    assert action.value == "Max Muster"


@pytest.mark.parametrize("value", [True, False])
def test_fill_ref_keeps_bool_value_as_bool(value: bool) -> None:
    action = FillRef.model_validate(_target(role="checkbox", name="AGB", value=value))
    assert action.value is value


@pytest.mark.parametrize("value", ["true", "false", "1", "0", "2", "Kaffee", ""])
def test_fill_ref_keeps_string_value_as_string(value: str) -> None:
    action = FillRef.model_validate(_target(role="textbox", name="Menge", value=value))
    assert isinstance(action.value, str)
    assert action.value == value


def test_fill_ref_requires_value() -> None:
    with pytest.raises(ValidationError):
        FillRef.model_validate(_target(role="textbox", name="Name"))


@pytest.mark.parametrize("value", [None, ["a"], {"a": 1}])
def test_fill_ref_rejects_value_that_is_neither_string_nor_bool(value: object) -> None:
    with pytest.raises(ValidationError):
        FillRef.model_validate(_target(role="textbox", name="Name", value=value))


@pytest.mark.parametrize(
    ("field", "value"),
    [("ref", "ref_0"), ("role", "Textbox"), ("name", "x" * 201), ("nth", -1)],
)
def test_fill_ref_validates_target_fields_like_click_ref(field: str, value: object) -> None:
    data = _target(role="textbox", name="Name", value="x")
    data[field] = value
    with pytest.raises(ValidationError):
        FillRef.model_validate(data)


def test_fill_ref_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        FillRef.model_validate(_target(role="textbox", name="Name", value="x", script="alert()"))


def test_fill_ref_is_frozen() -> None:
    action = FillRef(ref="ref_1", role="textbox", name="Name", nth=0, value="a")
    with pytest.raises(ValidationError):
        action.value = "b"  # type: ignore[misc]  # Absicht: frozen prüfen


# --- Unionen -------------------------------------------------------------------------------


def test_click_ref_is_selected_by_kind_in_action_and_executable_action() -> None:
    data = {"kind": "click_ref", **_target()}
    assert isinstance(_action_adapter().validate_python(data), ClickRef)
    assert isinstance(_executable_adapter().validate_python(data), ClickRef)


def test_fill_ref_is_selected_by_kind_in_action_and_executable_action() -> None:
    data = {"kind": "fill_ref", **_target(role="textbox", name="Name", value="Max")}
    assert isinstance(_action_adapter().validate_python(data), FillRef)
    assert isinstance(_executable_adapter().validate_python(data), FillRef)


def test_click_ref_survives_json_round_trip_through_action_union() -> None:
    action = ClickRef(ref="ref_12", role="link", name="Impressum", nth=1)
    adapter = _action_adapter()
    assert adapter.validate_json(adapter.dump_json(action)) == action


@pytest.mark.parametrize("value", ["2", True, False])
def test_fill_ref_survives_json_round_trip_through_action_union(value: str | bool) -> None:
    action = FillRef(ref="ref_4", role="spinbutton", name="Menge", nth=0, value=value)
    adapter = _action_adapter()
    restored = adapter.validate_json(adapter.dump_json(action))
    assert restored == action
    assert isinstance(restored, FillRef)
    assert type(restored.value) is type(value)


# --- Task: neue Arten sind ausführbar ---------------------------------------------------------


def test_task_accepts_click_ref_and_fill_ref_as_allowed_kinds() -> None:
    task = Task(
        id="t",
        goal="Ziel",
        screen=ScreenSize(width=1280, height=800),
        allowed_kinds=frozenset({ActionKind.CLICK_REF, ActionKind.FILL_REF}),
    )
    assert task.allowed_kinds == frozenset({ActionKind.CLICK_REF, ActionKind.FILL_REF})


# --- ConfirmElement ------------------------------------------------------------------------


def test_confirm_element_keeps_role_and_plain_name_casefolded() -> None:
    rule = ConfirmElement(role="button", name="Bestellen")
    assert rule.role == "button"
    assert rule.name == "bestellen"


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        (" bestellen ", "bestellen"),
        ("BESTELLEN", "bestellen"),
        ("  Jetzt \t\n  BESTELLEN  ", "jetzt bestellen"),
        ("Jetzt\u00a0bestellen", "jetzt bestellen"),  # geschütztes Leerzeichen (NFKC)
        ("ＢＥＳＴＥＬＬＥＮ", "bestellen"),  # Vollbreite (NFKC)  # noqa: RUF001
        ("Straße", "strasse"),  # casefold, nicht lower
        ("", ""),
    ],
)
def test_confirm_element_normalizes_name(raw: str, normalized: str) -> None:
    assert ConfirmElement(role="button", name=raw).name == normalized


def test_confirm_element_rules_with_different_spelling_are_equal() -> None:
    assert ConfirmElement(role="button", name=" BESTELLEN ") == ConfirmElement(
        role="button", name="bestellen"
    )


def test_confirm_element_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        ConfirmElement.model_validate({"role": "button", "name": "x", "nth": 0})


def test_confirm_element_is_frozen() -> None:
    rule = ConfirmElement(role="button", name="Bestellen")
    with pytest.raises(ValidationError):
        rule.name = "anders"  # type: ignore[misc]  # Absicht: frozen prüfen


def test_task_parses_confirm_element_from_json_rule() -> None:
    task = Task.model_validate(
        {
            "id": "web",
            "goal": "Ziel",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click_ref"],
            "confirm_rules": [{"role": "button", "name": "Bestellen"}],
        }
    )
    assert task.confirm_rules == (ConfirmElement(role="button", name="bestellen"),)


@given(st.text(max_size=60))
def test_confirm_element_normalization_is_idempotent(name: str) -> None:
    once = ConfirmElement(role="button", name=name).name
    assert ConfirmElement(role="button", name=once).name == once


@given(st.text(max_size=60))
def test_confirm_element_name_has_no_outer_or_double_whitespace(name: str) -> None:
    normalized = ConfirmElement(role="button", name=name).name
    assert normalized == normalized.strip()
    assert "  " not in normalized
    assert normalized == " ".join(normalized.split())


# --- Version 1.1: expectation bei FillRef (Abschnitt 12.2) ---------------------------------------


def test_fill_ref_expectation_defaults_to_none() -> None:
    action = FillRef(ref="ref_1", role="textbox", name="Name", nth=0, value="Max")
    assert action.expectation is None


def test_fill_ref_accepts_expectation() -> None:
    data = _target(role="textbox", name="Name", value="Max", expectation="Feld zeigt Max")
    assert FillRef.model_validate(data).expectation == "Feld zeigt Max"
