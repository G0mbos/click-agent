"""Plandatei laden und Platzhalter ersetzen (docs/SPEC-PLANER.md 1.1, Abschnitte 4, 6 und 7).

Festgelegt im Auftrag zu Baustein 17:
- `load_plan(path, name, values)` liefert einen `ResolvedPlan`: direkte Schritte als fertige
  Aktionen (`TypeText`, `Key`, `Wait`), Klick-Schritte als `GroundStep(target, count)`.
- Platzhalter `{name}` (Muster `[a-z_][a-z0-9_]*`) nur in `text` und `target`; genau eine
  Ersetzung, ein Wert mit `{x}` bleibt wörtlich.
- Jeder Fehler wird `PlanError` (fail closed); Meldungen nennen Namen, nie Werte.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from click_agent.domain.actions import Key, TypeText, Wait
from click_agent.planfile import (
    GroundStep,
    KeyStep,
    PlanError,
    PlanFile,
    ResolvedPlan,
    load_plan,
)

VALID_PLAN = """\
plans:
  buchung:
    description: Testplan mit allen Schrittarten
    placeholders:
      konto: Kontonummer
      betrag: Geldbetrag
    steps:
      - kind: double_click
        target: "das Konto {konto} im Kontenbaum"
      - kind: type_text
        text: "{betrag}"
      - kind: key
        keys: [Return]
      - kind: wait
        seconds: 0.5
      - kind: click
        target: "die Schaltfläche OK"
      - kind: key
        keys: [ctrl, i]
  leer:
    description: Plan ohne Platzhalter
    placeholders: {}
    steps:
      - kind: key
        keys: [Tab]
"""

VALUES = {"konto": "4910", "betrag": "8,50"}
PRIVATE_VALUE = "geheimwert-geheimwert"  # erfundener „echter“ Wert; darf in keiner Meldung stehen


def write_plan(directory: Path, content: str, name: str = "programm.yaml") -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    return path


def single_plan(steps: str, placeholders: str = "{}") -> str:
    """Plandatei mit genau einem Plan `p`; `steps` ist der eingerückte YAML-Block der Schritte."""
    return (
        "plans:\n"
        "  p:\n"
        "    description: Test\n"
        f"    placeholders: {placeholders}\n"
        "    steps:\n"
        f"{steps}"
    )


# --- Normalfall --------------------------------------------------------------------------------


def test_valid_plan_resolves_to_actions_and_ground_steps(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)

    resolved = load_plan(path, "buchung", VALUES)

    assert resolved == ResolvedPlan(
        name="buchung",
        steps=(
            GroundStep(target="das Konto 4910 im Kontenbaum", count=2),
            TypeText(text="8,50"),
            Key(keys=("enter",)),
            Wait(seconds=0.5),
            GroundStep(target="die Schaltfläche OK", count=1),
            Key(keys=("ctrl", "i")),
        ),
    )


def test_plan_without_placeholders_needs_no_values(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)

    resolved = load_plan(path, "leer", {})

    assert resolved == ResolvedPlan(name="leer", steps=(Key(keys=("tab",)),))


def test_other_plans_in_the_file_do_not_need_values(tmp_path: Path) -> None:
    """Werte gelten nur für den gewählten Plan; `buchung` braucht hier keine."""
    path = write_plan(tmp_path, VALID_PLAN)
    assert load_plan(path, "leer", {}).name == "leer"


def test_placeholder_used_twice_is_replaced_everywhere(tmp_path: Path) -> None:
    steps = '      - kind: type_text\n        text: "{a}-{a}/{b}"\n'
    path = write_plan(tmp_path, single_plan(steps, "{a: A, b: B}"))

    resolved = load_plan(path, "p", {"a": "x", "b": "y"})

    assert resolved.steps == (TypeText(text="x-x/y"),)


def test_placeholder_in_click_target_is_replaced(tmp_path: Path) -> None:
    steps = '      - kind: click\n        target: "Zeile {name_1}"\n'
    path = write_plan(tmp_path, single_plan(steps, "{name_1: Name}"))

    resolved = load_plan(path, "p", {"name_1": "Müller & Söhne"})

    assert resolved.steps == (GroundStep(target="Zeile Müller & Söhne", count=1),)


def test_value_with_braces_is_inserted_literally_once(tmp_path: Path) -> None:
    """Genau eine Ersetzung: `{b}` im Wert von `a` wird nicht noch einmal ersetzt."""
    steps = '      - kind: type_text\n        text: "{a}|{b}"\n'
    path = write_plan(tmp_path, single_plan(steps, "{a: A, b: B}"))

    resolved = load_plan(path, "p", {"a": "{b}", "b": "{a}"})

    assert resolved.steps == (TypeText(text="{b}|{a}"),)


def test_resolved_plan_is_frozen(tmp_path: Path) -> None:
    resolved = load_plan(write_plan(tmp_path, VALID_PLAN), "leer", {})
    with pytest.raises(ValidationError):
        resolved.name = "anders"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern


def test_plan_error_is_a_value_error() -> None:
    assert issubclass(PlanError, ValueError)


# --- Ablehnung, fail closed ---------------------------------------------------------------------


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(PlanError):
        load_plan(tmp_path / "fehlt.yaml", "buchung", VALUES)


def test_invalid_yaml_is_rejected(tmp_path: Path) -> None:
    path = write_plan(tmp_path, "plans: [nicht geschlossen\n  - : :\n")
    with pytest.raises(PlanError):
        load_plan(path, "p", {})


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("", id="leere-datei"),
        pytest.param("- eine\n- liste\n", id="liste-statt-mapping"),
        pytest.param("plaene: {}\n", id="falscher-schluessel"),
        pytest.param("plans: {}\nextra: 1\n", id="zusatzfeld-oben"),
    ],
)
def test_wrong_top_level_is_rejected(tmp_path: Path, content: str) -> None:
    path = write_plan(tmp_path, content)
    with pytest.raises(PlanError):
        load_plan(path, "p", {})


@pytest.mark.parametrize(
    ("steps", "placeholders"),
    [
        pytest.param("      - kind: drag\n        target: x\n", "{}", id="unbekannte-art"),
        pytest.param(
            "      - kind: click\n        target: x\n        button: right\n",
            "{}",
            id="zusatzfeld-im-schritt",
        ),
        pytest.param('      - kind: click\n        target: ""\n', "{}", id="leeres-ziel"),
        pytest.param(
            '      - kind: double_click\n        target: ""\n', "{}", id="leeres-doppelklick-ziel"
        ),
        pytest.param('      - kind: type_text\n        text: ""\n', "{}", id="leerer-text"),
        pytest.param("      - kind: wait\n        seconds: 0\n", "{}", id="wait-null"),
        pytest.param("      - kind: wait\n        seconds: -1\n", "{}", id="wait-negativ"),
        pytest.param("      - kind: key\n        keys: []\n", "{}", id="akkord-leer"),
        pytest.param("      - kind: key\n        keys: [ctrl+i]\n", "{}", id="akkord-mit-plus"),
        pytest.param("      - kind: key\n        keys: [ctrl, ctrl]\n", "{}", id="akkord-doppelt"),
        pytest.param("      - kind: key\n        key: Tab\n", "{}", id="key-statt-keys"),
        pytest.param("      - kind: click\n", "{}", id="ziel-fehlt"),
    ],
)
def test_invalid_step_is_rejected(tmp_path: Path, steps: str, placeholders: str) -> None:
    path = write_plan(tmp_path, single_plan(steps, placeholders))
    with pytest.raises(PlanError):
        load_plan(path, "p", {})


def test_plan_without_steps_is_rejected(tmp_path: Path) -> None:
    content = "plans:\n  p:\n    description: Test\n    placeholders: {}\n    steps: []\n"
    with pytest.raises(PlanError):
        load_plan(write_plan(tmp_path, content), "p", {})


def test_plan_with_extra_field_is_rejected(tmp_path: Path) -> None:
    content = single_plan("      - kind: key\n        keys: [Tab]\n") + "    autor: x\n"
    with pytest.raises(PlanError):
        load_plan(write_plan(tmp_path, content), "p", {})


def test_unknown_plan_name_is_rejected_and_named(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "gibt_es_nicht", {})
    assert "gibt_es_nicht" in str(caught.value)


def test_undeclared_placeholder_is_rejected_and_named(tmp_path: Path) -> None:
    steps = '      - kind: type_text\n        text: "{konto} {unbekannt}"\n'
    path = write_plan(tmp_path, single_plan(steps, "{konto: Konto}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"konto": "4910"})
    assert "unbekannt" in str(caught.value)


def test_undeclared_placeholder_in_target_is_rejected(tmp_path: Path) -> None:
    steps = '      - kind: double_click\n        target: "Konto {konto}"\n'
    path = write_plan(tmp_path, single_plan(steps))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert "konto" in str(caught.value)


def test_missing_value_is_rejected_and_named(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "buchung", {"konto": "4910"})
    assert "betrag" in str(caught.value)


def test_missing_value_of_declared_but_unused_placeholder_is_rejected(tmp_path: Path) -> None:
    """Jeder deklarierte Platzhalter braucht einen Wert, auch wenn kein Schritt ihn nutzt."""
    steps = "      - kind: key\n        keys: [Tab]\n"
    path = write_plan(tmp_path, single_plan(steps, "{datum: Datum}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert "datum" in str(caught.value)


def test_undeclared_value_is_rejected_and_named(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "buchung", {**VALUES, "zusatz": "x"})
    assert "zusatz" in str(caught.value)


def test_value_that_makes_text_empty_is_rejected(tmp_path: Path) -> None:
    """Ein leerer Wert ergäbe `TypeText(text="")`; auch das wird `PlanError`, nicht Pydantic."""
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError):
        load_plan(path, "buchung", {"konto": "4910", "betrag": ""})


_EMPTY_VALUE_PLAN = """\
plans:
  p:
    description: Leere Werte
    placeholders: {im_text: A, im_ziel: B, ungenutzt: C}
    steps:
      - kind: type_text
        text: "Betrag {im_text} EUR"
      - kind: click
        target: "Konto {im_ziel}"
"""


@pytest.mark.parametrize("empty", ["im_text", "im_ziel", "ungenutzt"])
def test_empty_placeholder_value_is_rejected_fail_closed(tmp_path: Path, empty: str) -> None:
    """Ein leerer Wert wird abgelehnt, auch wenn der Schritttext dadurch nicht leer würde."""
    path = write_plan(tmp_path, _EMPTY_VALUE_PLAN)
    values = {"im_text": "8,50", "im_ziel": "4910", "ungenutzt": "x"}
    values[empty] = ""
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", values)
    assert empty in str(caught.value)


# --- Platzhalter-Syntax: jedes `{…}` ist ein deklarierter Name nach `[a-z_][a-z0-9_]*` ---------

_NAME_PATTERN = re.compile(r"[a-z_][a-z0-9_]*")


@pytest.mark.parametrize(
    "text",
    [
        "{Betrag}",  # Großbuchstabe: kein gültiger Name
        "{}",  # leerer Name
        "{a-b}",  # Bindestrich
        "{1abc}",  # beginnt mit Ziffer
        "{ betrag }",  # Leerzeichen
        "{betrag.wert}",  # Punkt
        "{betrag}{Betrag}",  # gültig neben ungültig
    ],
)
@pytest.mark.parametrize("kind", ["type_text", "click", "double_click"])
def test_invalid_brace_expression_in_step_is_rejected(tmp_path: Path, text: str, kind: str) -> None:
    field = "text" if kind == "type_text" else "target"
    steps = f"      - kind: {kind}\n        {field}: {json.dumps(text)}\n"
    path = write_plan(tmp_path, single_plan(steps, "{betrag: Geldbetrag}"))
    with pytest.raises(PlanError):
        load_plan(path, "p", {"betrag": "8,50"})


@pytest.mark.parametrize("kind", ["type_text", "click", "double_click"])
def test_undeclared_valid_name_in_any_field_is_rejected(tmp_path: Path, kind: str) -> None:
    field = "text" if kind == "type_text" else "target"
    steps = f'      - kind: {kind}\n        {field}: "{{betrag}} {{zusatz}}"\n'
    path = write_plan(tmp_path, single_plan(steps, "{betrag: Geldbetrag}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"betrag": "8,50"})
    assert "zusatz" in str(caught.value)


@pytest.mark.parametrize("name", ["Betrag", "a-b", "1x", "", "kasse nr", "konto.nr", "ä"])
def test_invalid_name_in_placeholders_is_rejected(tmp_path: Path, name: str) -> None:
    """Auch ein ungenutzter Platzhalter mit ungültigem Namen macht den Plan ungültig."""
    steps = "      - kind: key\n        keys: [Tab]\n"
    path = write_plan(tmp_path, single_plan(steps, "{" + json.dumps(name) + ": Typ}"))
    with pytest.raises(PlanError):
        load_plan(path, "p", {name: "wert"})


@pytest.mark.parametrize("name", ["a", "_", "_x", "kasse_nr", "a1", "betrag_2"])
def test_valid_placeholder_names_are_accepted(tmp_path: Path, name: str) -> None:
    steps = f'      - kind: type_text\n        text: "<{{{name}}}>"\n'
    path = write_plan(tmp_path, single_plan(steps, f"{{{name}: Typ}}"))

    resolved = load_plan(path, "p", {name: "wert"})

    assert resolved.steps == (TypeText(text="<wert>"),)


# Druckbare BMP-Zeichen ohne Klammern; als JSON-String ist jeder davon gültiges YAML.
_BRACE_FREE = st.text(
    alphabet=st.characters(
        categories=["L", "N", "P", "S", "Zs"], max_codepoint=0xFFFF, exclude_characters="{}"
    ),
    max_size=12,
).filter(lambda s: _NAME_PATTERN.fullmatch(s) is None)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=60)
@given(inner=_BRACE_FREE)
def test_any_invalid_name_in_braces_is_rejected(tmp_path: Path, inner: str) -> None:
    steps = f"      - kind: type_text\n        text: {json.dumps('{' + inner + '}')}\n"
    path = write_plan(tmp_path, single_plan(steps, "{ok: Typ}"))
    with pytest.raises(PlanError):
        load_plan(path, "p", {"ok": "wert"})


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=60)
@given(name=_BRACE_FREE)
def test_any_invalid_declared_name_is_rejected(tmp_path: Path, name: str) -> None:
    steps = "      - kind: key\n        keys: [Tab]\n"
    path = write_plan(tmp_path, single_plan(steps, "{" + json.dumps(name) + ": Typ}"))
    with pytest.raises(PlanError):
        load_plan(path, "p", {name: "wert"})


# --- Einzelne, doppelte und verschachtelte Klammern: ablehnen, kein Escape (fail closed) ----------

_KIND_FIELD = {"type_text": "text", "click": "target", "double_click": "target"}


def _one_step(kind: str, value: str) -> str:
    return f"      - kind: {kind}\n        {_KIND_FIELD[kind]}: {json.dumps(value)}\n"


@pytest.mark.parametrize(
    "text",
    [
        "{",  # einzelne öffnende Klammer
        "}",  # einzelne schließende Klammer
        "{abc",  # öffnend ohne Gegenstück
        "abc}",  # schließend ohne Gegenstück
        "}{",  # falsch herum
        "Betrag {betrag",  # gültiger Name, aber nicht geschlossen
        "betrag} EUR",  # gültiger Name, aber nicht geöffnet
        "{betrag} }",  # gültiger Platzhalter plus einzelne Klammer
        "{ {betrag}",  # einzelne Klammer vor gültigem Platzhalter
        "{{a}}",  # doppelte Klammern (kein Escape)
        "{{betrag}}",  # doppelte Klammern um deklarierten Namen
        "{{",  # doppelt öffnend
        "}}",  # doppelt schließend
        "{a{b}}",  # verschachtelt
        "{betrag{betrag}}",  # verschachtelt mit deklariertem Namen
    ],
)
@pytest.mark.parametrize("kind", ["type_text", "click", "double_click"])
def test_unbalanced_or_nested_braces_in_step_are_rejected(
    tmp_path: Path, text: str, kind: str
) -> None:
    path = write_plan(tmp_path, single_plan(_one_step(kind, text), "{betrag: Geldbetrag}"))
    with pytest.raises(PlanError):
        load_plan(path, "p", {"betrag": "8,50"})


@pytest.mark.parametrize("kind", ["type_text", "click", "double_click"])
def test_unbalanced_brace_message_contains_no_values(tmp_path: Path, kind: str) -> None:
    path = write_plan(tmp_path, single_plan(_one_step(kind, "{betrag} }"), "{betrag: Geldbetrag}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"betrag": f"{PRIVATE_VALUE}-betrag"})
    assert PRIVATE_VALUE not in str(caught.value)


# Druckbare BMP-Zeichen (mit Klammern); als JSON-String ist jeder davon gültiges YAML.
def _printable(exclude: str = "") -> st.SearchStrategy[str]:
    return st.characters(
        categories=["L", "N", "P", "S", "Zs"], max_codepoint=0xFFFF, exclude_characters=exclude
    )


_CHAR = _printable()
# Bausteine beliebiger Umgebung: freier Text (gern mit `o`/`k`), gültige `{ok}`, lose Klammern.
_FILLER = st.one_of(
    st.text(alphabet=st.one_of(st.sampled_from("ok"), _CHAR), max_size=5),
    st.just("{ok}"),
    st.sampled_from(["{", "}"]),
)


@st.composite
def _text_with_stray_brace(draw: st.DrawFn) -> str:
    """Beliebiger Text mit mindestens einer Klammer, die in keinem gültigen `{ok}` stehen kann.

    Konstruktiv statt per Filter: Ein `{` gehört nur dann zu `{ok}`, wenn direkt `o` folgt, ein
    `}` nur, wenn direkt `k` davor steht. Der eingefügte Störer verletzt das unabhängig von der
    Umgebung (anderes Zeichen daneben oder Textanfang bzw. -ende), der Text ist also ungültig.
    """
    parts = draw(st.lists(_FILLER, max_size=6))
    mode = draw(st.sampled_from(["offen_mitte", "zu_mitte", "offen_ende", "zu_anfang"]))
    if mode == "offen_ende":
        return "".join(parts) + "{"
    if mode == "zu_anfang":
        return "}" + "".join(parts)
    if mode == "offen_mitte":
        stray = "{" + draw(_printable(exclude="o"))
    else:
        stray = draw(_printable(exclude="k")) + "}"
    parts.insert(draw(st.integers(0, len(parts))), stray)
    return "".join(parts)


_TEXT_WITH_BRACES = _text_with_stray_brace()


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=80)
@given(text=_TEXT_WITH_BRACES, kind=st.sampled_from(sorted(_KIND_FIELD)))
def test_any_stray_brace_outside_declared_placeholder_is_rejected(
    tmp_path: Path, text: str, kind: str
) -> None:
    path = write_plan(tmp_path, single_plan(_one_step(kind, text), "{ok: Typ}"))
    with pytest.raises(PlanError):
        load_plan(path, "p", {"ok": "wert"})


_PLAIN_TEXT = st.text(
    alphabet=st.characters(
        categories=["L", "N", "P", "S"], max_codepoint=0xFFFF, exclude_characters="{}"
    ),
    min_size=1,
    max_size=16,
)


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=60)
@given(text=_PLAIN_TEXT)
def test_any_text_without_braces_stays_valid_and_unchanged(tmp_path: Path, text: str) -> None:
    steps = _one_step("type_text", text) + _one_step("click", text)
    path = write_plan(tmp_path, single_plan(steps))

    resolved = load_plan(path, "p", {})

    assert resolved.steps == (TypeText(text=text), GroundStep(target=text, count=1))


# --- Sicherheit: sicheres YAML, keine Werte in Meldungen ------------------------------------------


def test_python_object_tag_is_rejected_without_side_effect(tmp_path: Path) -> None:
    """Unsicheres Laden würde `os.mkdir` ausführen; sicheres Laden lehnt den Tag ab."""
    marker = tmp_path / "ausgefuehrt"
    content = f"plans: !!python/object/apply:os.mkdir ['{marker.as_posix()}']\n"
    path = write_plan(tmp_path, content)

    with pytest.raises(PlanError):
        load_plan(path, "p", {})
    assert not marker.exists()


def test_python_name_tag_is_rejected(tmp_path: Path) -> None:
    path = write_plan(tmp_path, "plans: !!python/name:os.system\n")
    with pytest.raises(PlanError):
        load_plan(path, "p", {})


def _secret_values() -> dict[str, str]:
    return {"konto": f"{PRIVATE_VALUE}-konto", "betrag": f"{PRIVATE_VALUE}-betrag"}


def _assert_no_values(error: PlanError) -> None:
    message = str(error)
    assert PRIVATE_VALUE not in message
    assert PRIVATE_VALUE not in repr(error)


def test_undeclared_value_message_contains_no_values(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "buchung", {**_secret_values(), "zusatz": f"{PRIVATE_VALUE}-zusatz"})
    _assert_no_values(caught.value)


def test_missing_value_message_contains_no_values(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "buchung", {"konto": f"{PRIVATE_VALUE}-konto"})
    _assert_no_values(caught.value)


def test_undeclared_placeholder_message_contains_no_values(tmp_path: Path) -> None:
    steps = '      - kind: type_text\n        text: "{konto} {unbekannt}"\n'
    path = write_plan(tmp_path, single_plan(steps, "{konto: Konto}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"konto": f"{PRIVATE_VALUE}-konto"})
    _assert_no_values(caught.value)


def test_unknown_plan_message_contains_no_values(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "fehlt", _secret_values())
    _assert_no_values(caught.value)


def test_invalid_step_message_contains_no_values(tmp_path: Path) -> None:
    steps = (
        '      - kind: type_text\n        text: "{konto}"\n      - kind: wait\n        seconds: 0\n'
    )
    path = write_plan(tmp_path, single_plan(steps, "{konto: Konto}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"konto": f"{PRIVATE_VALUE}-konto"})
    _assert_no_values(caught.value)


def test_empty_result_message_contains_no_values(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "buchung", {"konto": f"{PRIVATE_VALUE}-konto", "betrag": ""})
    _assert_no_values(caught.value)


# --- Schrittmodelle -----------------------------------------------------------------------------


def test_key_step_accepts_valid_chord() -> None:
    step = KeyStep(kind="key", keys=("ctrl", "i"))
    assert Key(keys=step.keys) == Key(keys=("ctrl", "i"))


@pytest.mark.parametrize("keys", [(), ("ctrl+i",), ("tab", "tab"), ("",)])
def test_key_step_rejects_invalid_chord(keys: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError):
        KeyStep(kind="key", keys=keys)


def test_plan_file_steps_are_discriminated_by_kind() -> None:
    data = {
        "plans": {
            "p": {
                "description": "d",
                "placeholders": {},
                "steps": [{"kind": "wait", "seconds": 1}, {"kind": "click", "target": "x"}],
            }
        }
    }
    parsed = PlanFile.model_validate(data)
    assert [type(step).__name__ for step in parsed.plans["p"].steps] == ["WaitStep", "ClickStep"]


def test_plan_file_rejects_empty_steps() -> None:
    data = {"plans": {"p": {"description": "d", "placeholders": {}, "steps": []}}}
    with pytest.raises(ValidationError):
        PlanFile.model_validate(data)


# --- Property: Werte landen wörtlich im Ergebnis ------------------------------------------------

_VALUE_TEXT = st.text(
    alphabet=st.characters(exclude_categories=["Cs"]), min_size=1, max_size=40
) | st.sampled_from(["{a}", "{b}", "{", "}", "{{a}}", "{a", "a}", "{x}{y}"])

_PROPERTY_PLAN = """\
plans:
  p:
    description: Property
    placeholders: {a: A, b: B}
    steps:
      - kind: type_text
        text: "{a}"
      - kind: type_text
        text: "x{a}y{b}z"
      - kind: click
        target: "{b}"
      - kind: double_click
        target: "Ziel {a}"
"""


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=60)
@given(a=_VALUE_TEXT, b=_VALUE_TEXT)
def test_any_value_is_inserted_literally(tmp_path: Path, a: str, b: str) -> None:
    path = write_plan(tmp_path, _PROPERTY_PLAN)

    resolved = load_plan(path, "p", {"a": a, "b": b})

    assert resolved.steps == (
        TypeText(text=a),
        TypeText(text=f"x{a}y{b}z"),
        GroundStep(target=b, count=1),
        GroundStep(target=f"Ziel {a}", count=2),
    )


# --- Nachtests (Mutation Testing): genaue Meldungen, SPEC-PLANER 1.3 ----------------------------

_GOOD_STEP = "      - kind: key\n        keys: [Tab]\n"


def _steps_with_bad_at(position: int, bad: str) -> str:
    """Drei Schritte; an `position` (1-basiert) steht der fehlerhafte Schritt."""
    return "".join(bad if number == position else _GOOD_STEP for number in (1, 2, 3))


@pytest.mark.parametrize("position", [1, 3])
def test_undeclared_placeholder_message_names_one_based_step(tmp_path: Path, position: int) -> None:
    bad = '      - kind: type_text\n        text: "{unbekannt}"\n'
    path = write_plan(tmp_path, single_plan(_steps_with_bad_at(position, bad)))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert str(caught.value) == (
        f"Plan p, Schritt {position}: Platzhalter 'unbekannt' ist nicht deklariert"
    )


@pytest.mark.parametrize("position", [1, 3])
def test_stray_brace_message_names_one_based_step(tmp_path: Path, position: int) -> None:
    bad = '      - kind: click\n        target: "Konto {"\n'
    path = write_plan(tmp_path, single_plan(_steps_with_bad_at(position, bad)))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert str(caught.value) == (
        f"Plan p, Schritt {position}: einzelne, doppelte oder verschachtelte geschweifte Klammern"
    )


@pytest.mark.parametrize("position", [1, 3])
def test_invalid_name_in_braces_message_names_one_based_step(tmp_path: Path, position: int) -> None:
    bad = '      - kind: double_click\n        target: "Konto {Gross}"\n'
    path = write_plan(tmp_path, single_plan(_steps_with_bad_at(position, bad)))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert str(caught.value) == (
        f"Plan p, Schritt {position}: ungültiger Platzhaltername in Klammern "
        "(erlaubt: [a-z_][a-z0-9_]*)"
    )


def test_unknown_plan_message_is_exact(tmp_path: Path) -> None:
    path = write_plan(tmp_path, VALID_PLAN)
    with pytest.raises(PlanError) as caught:
        load_plan(path, "gibt_es_nicht", {})
    assert str(caught.value) == "Plan 'gibt_es_nicht' nicht in programm.yaml gefunden"


_THREE_PLACEHOLDERS = "{datum: Datum, betrag: Betrag, konto: Konto}"


def test_missing_values_message_lists_all_names_sorted_and_comma_separated(
    tmp_path: Path,
) -> None:
    path = write_plan(tmp_path, single_plan(_GOOD_STEP, _THREE_PLACEHOLDERS))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"konto": "4910"})
    assert str(caught.value) == "Plan p: Wert fehlt für betrag, datum"


def test_undeclared_values_message_lists_all_names_sorted_and_comma_separated(
    tmp_path: Path,
) -> None:
    path = write_plan(tmp_path, single_plan(_GOOD_STEP))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"zweit": "x", "erst": "y"})
    assert str(caught.value) == "Plan p: Wert für nicht deklarierten Platzhalter erst, zweit"


def test_empty_values_message_lists_all_names_sorted_and_comma_separated(
    tmp_path: Path,
) -> None:
    path = write_plan(tmp_path, single_plan(_GOOD_STEP, _THREE_PLACEHOLDERS))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"datum": "", "betrag": "", "konto": "4910"})
    assert str(caught.value) == "Plan p: leerer Wert für betrag, datum"


def test_validation_message_names_file_field_path_and_error_text(tmp_path: Path) -> None:
    path = write_plan(tmp_path, single_plan('      - kind: click\n        target: ""\n'))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    message = str(caught.value)
    assert message.startswith("Plandatei ungültig (programm.yaml): ")
    assert "plans.p.steps.0.click.target: String should have at least 1 character" in message


def test_validation_message_joins_several_problems_with_semicolon(tmp_path: Path) -> None:
    steps = (
        _GOOD_STEP
        + '      - kind: click\n        target: ""\n'
        + "      - kind: key\n        keys: [ctrl, ctrl]\n"
    )
    path = write_plan(tmp_path, single_plan(steps))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    message = str(caught.value)
    assert message.startswith("Plandatei ungültig (programm.yaml): ")
    problems = message.removeprefix("Plandatei ungültig (programm.yaml): ").split("; ")
    assert "plans.p.steps.1.click.target: String should have at least 1 character" in problems
    assert any(p.startswith("plans.p.steps.2.key.keys: Value error, ") for p in problems)


def test_validation_message_contains_no_input_values(tmp_path: Path) -> None:
    steps = f"      - kind: wait\n        seconds: {PRIVATE_VALUE}\n"
    path = write_plan(tmp_path, single_plan(steps))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    message = str(caught.value)
    assert "plans.p.steps.0.wait.seconds: " in message
    assert PRIVATE_VALUE not in message


def test_missing_file_message_names_file_and_error_kind(tmp_path: Path) -> None:
    with pytest.raises(PlanError) as caught:
        load_plan(tmp_path / "fehlt.yaml", "buchung", VALUES)
    assert str(caught.value) == "Plandatei nicht lesbar: fehlt.yaml (FileNotFoundError)"


def test_non_utf8_file_message_names_file_and_error_kind(tmp_path: Path) -> None:
    path = tmp_path / "kaputt.yaml"
    path.write_bytes(b"\xff\xfe plans: {}\n")
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert str(caught.value) == "Plandatei nicht lesbar: kaputt.yaml (UnicodeDecodeError)"


def test_invalid_yaml_message_names_file(tmp_path: Path) -> None:
    path = write_plan(tmp_path, "plans: [nicht geschlossen\n  - : :\n")
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {})
    assert str(caught.value) == "Plandatei ist kein gültiges YAML: programm.yaml"


# --- Nachtests aus Mutation Testing: genaue Klammer-Meldung in Schritten -------------------------

BRACE_MESSAGE = "einzelne, doppelte oder verschachtelte geschweifte Klammern"


@pytest.mark.parametrize(
    "text",
    ["{", "}", "}{", "Betrag {betrag", "betrag} EUR", "{{betrag}}", "{a{betrag}}", "{betrag} }"],
)
@pytest.mark.parametrize("kind", ["type_text", "click", "double_click"])
def test_brace_error_in_step_message_is_exact(tmp_path: Path, text: str, kind: str) -> None:
    path = write_plan(tmp_path, single_plan(_one_step(kind, text), "{betrag: Geldbetrag}"))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"betrag": "8,50"})
    assert str(caught.value) == f"Plan p, Schritt 1: {BRACE_MESSAGE}"
