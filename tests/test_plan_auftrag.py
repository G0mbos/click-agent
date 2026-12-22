"""Fester Auftragssatz im Plan (docs/SPEC-PLANER.md, Abschnitt 15): Feld, Prüfung, Laden, Schreiben.

- `Plan.auftrag: str | None = None`: nicht leer, Platzhalterregeln wie `checks.equals`, dazu müssen
  alle deklarierten Platzhalter vorkommen. Meldungen nennen Namen, nie Werte.
- `load_plan` füllt den Satz mit genau einer Ersetzung in `ResolvedPlan.auftrag`.
- Geschriebene Plandateien enthalten kein `auftrag`, wenn keiner gesetzt ist.
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from plancreate_fakes import PROGRAM, make_draft
from pydantic import ValidationError

from click_agent.fromrecording import save_recorded_plan
from click_agent.plancreate import probe_files, save_plan
from click_agent.planfile import Plan, PlanError, ResolvedPlan, load_plan, load_plan_file

SATZ = "Buche {betrag} € auf das Konto {konto}."
VALUES = {"konto": "4910", "betrag": "8,50"}
PRIVATE_VALUE = "geheimwert-geheimwert"  # erfundener „echter“ Wert; darf in keiner Meldung stehen


def plan_data(**overrides: object) -> dict[str, object]:
    return {
        "description": "Testplan",
        "placeholders": {"konto": "Kontonummer", "betrag": "Geldbetrag"},
        "steps": [
            {"kind": "double_click", "target": "Konto {konto}"},
            {"kind": "type_text", "text": "{betrag}"},
        ],
        **overrides,
    }


def write(directory: Path, data: Mapping[str, object]) -> Path:
    path = directory / "programm.yaml"
    path.write_text(yaml.safe_dump({"plans": {"p": data}}, allow_unicode=True), encoding="utf-8")
    return path


def load_error(directory: Path, auftrag: object, values: Mapping[str, str] = VALUES) -> str:
    path = write(directory, plan_data(auftrag=auftrag))
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", values)
    return str(caught.value)


# --- Gültig -----------------------------------------------------------------------------------


def test_plan_accepts_auftrag_and_keeps_the_template() -> None:
    assert Plan.model_validate(plan_data(auftrag=SATZ)).auftrag == SATZ


def test_auftrag_defaults_to_none() -> None:
    assert Plan.model_validate(plan_data()).auftrag is None
    assert ResolvedPlan(name="p", steps=()).auftrag is None


def test_auftrag_without_placeholders_is_valid_if_none_are_declared() -> None:
    data = plan_data(
        auftrag="Speichere die Datei.", placeholders={}, steps=[{"kind": "key", "keys": ["Tab"]}]
    )
    assert Plan.model_validate(data).auftrag == "Speichere die Datei."


# --- Ungültig ---------------------------------------------------------------------------------


@pytest.mark.parametrize("auftrag", ["", " ", "\t\n  "])
def test_blank_auftrag_is_rejected_even_without_placeholders(auftrag: str) -> None:
    steps = [{"kind": "key", "keys": ["Tab"]}]
    with pytest.raises(ValidationError) as caught:
        Plan.model_validate(plan_data(auftrag=auftrag, placeholders={}, steps=steps))
    assert [error["type"] for error in caught.value.errors()] != ["extra_forbidden"]


def test_undeclared_placeholder_is_rejected_and_named(tmp_path: Path) -> None:
    message = load_error(tmp_path, SATZ + " Beleg {belegnummer}.")
    assert "auftrag" in message
    assert "belegnummer" in message


@pytest.mark.parametrize(
    ("auftrag", "missing", "present"),
    [
        ("Buche auf das Konto {konto}.", "betrag", "konto"),
        ("Buche {betrag} €.", "konto", "betrag"),
    ],
)
def test_missing_declared_placeholder_is_rejected_and_named(
    tmp_path: Path, auftrag: str, missing: str, present: str
) -> None:
    message = load_error(tmp_path, auftrag)
    assert missing in message
    assert present not in message


def test_sentence_without_any_declared_placeholder_names_all(tmp_path: Path) -> None:
    message = load_error(tmp_path, "Buche etwas.")
    assert "konto" in message
    assert "betrag" in message


def test_placeholder_only_in_steps_does_not_count_as_in_the_sentence(tmp_path: Path) -> None:
    """Der Name ohne Klammern im Satz ist kein Platzhalter; der Wert ginge still verloren."""
    assert "konto" in load_error(tmp_path, "Buche {betrag} € auf das konto.")


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param(" {", id="einzeln-auf"),
        pytest.param(" }", id="einzeln-zu"),
        pytest.param(" {{konto}}", id="doppelt"),
        pytest.param(" {a{konto}}", id="verschachtelt"),
        pytest.param(" {}", id="leer"),
        pytest.param(" {Konto}", id="grossbuchstabe"),
        pytest.param(" { konto }", id="leerzeichen"),
    ],
)
def test_loose_braces_or_bad_names_are_rejected(tmp_path: Path, extra: str) -> None:
    message = load_error(tmp_path, SATZ + extra)
    assert "Extra inputs" not in message
    assert "auftrag" in message


@pytest.mark.parametrize(
    "auftrag",
    ["Buche {betrag} €.", SATZ + " {fremd}", SATZ + " {", "  "],
    ids=["fehlt", "fremd", "klammer", "leer"],
)
def test_error_messages_never_contain_values(tmp_path: Path, auftrag: str) -> None:
    values = {"konto": PRIVATE_VALUE, "betrag": PRIVATE_VALUE}
    message = load_error(tmp_path, auftrag, values)
    assert "Extra inputs" not in message
    assert PRIVATE_VALUE not in message


# --- load_plan füllt den Satz -------------------------------------------------------------------


def test_load_plan_fills_the_sentence(tmp_path: Path) -> None:
    path = write(tmp_path, plan_data(auftrag=SATZ))
    assert load_plan(path, "p", VALUES).auftrag == "Buche 8,50 € auf das Konto 4910."


def test_repeated_placeholder_is_filled_everywhere(tmp_path: Path) -> None:
    path = write(tmp_path, plan_data(auftrag=SATZ + " Konto: {konto}"))
    filled = load_plan(path, "p", VALUES).auftrag
    assert filled == "Buche 8,50 € auf das Konto 4910. Konto: 4910"


def test_values_with_braces_are_inserted_literally_and_only_once(tmp_path: Path) -> None:
    path = write(tmp_path, plan_data(auftrag=SATZ))
    values = {"konto": "{betrag}", "betrag": "{konto}"}
    assert load_plan(path, "p", values).auftrag == "Buche {konto} € auf das Konto {betrag}."


def test_values_with_regex_replacement_syntax_stay_literal(tmp_path: Path) -> None:
    path = write(tmp_path, plan_data(auftrag=SATZ))
    values = {"konto": r"\1 \g<0>", "betrag": "\\n"}
    assert load_plan(path, "p", values).auftrag == r"Buche \n € auf das Konto \1 \g<0>."


def test_auftrag_does_not_change_name_and_steps(tmp_path: Path) -> None:
    without = load_plan(write(tmp_path, plan_data()), "p", VALUES)
    with_sentence = load_plan(write(tmp_path, plan_data(auftrag=SATZ)), "p", VALUES)
    assert without.auftrag is None
    assert with_sentence.steps == without.steps
    assert with_sentence.name == without.name


@settings(deadline=None, max_examples=60)
@given(konto=st.text(min_size=1, max_size=20), betrag=st.text(min_size=1, max_size=20))
def test_any_values_appear_literally_in_the_filled_sentence(konto: str, betrag: str) -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = write(Path(directory), plan_data(auftrag=SATZ))
        resolved = load_plan(path, "p", {"konto": konto, "betrag": betrag})
    assert resolved.auftrag == "Buche " + betrag + " € auf das Konto " + konto + "."


# --- Geschriebene Plandateien --------------------------------------------------------------------

RECORDED_YAML = """\
plans:
  aufnahme:
    description: Testplan
    placeholders:
      beleg:
        beschreibung: Belegnummer
    steps:
    - kind: type_text
      text: '{beleg}'
    checks: []
    quelle: nutzer
"""


def recorded_plan(**overrides: object) -> Plan:
    return Plan.model_validate(
        {
            "description": "Testplan",
            "placeholders": {"beleg": "Belegnummer"},
            "steps": [{"kind": "type_text", "text": "{beleg}"}],
            "quelle": "nutzer",
            **overrides,
        }
    )


def test_recorded_plan_file_without_auftrag_is_unchanged(tmp_path: Path) -> None:
    path = save_recorded_plan("aufnahme", recorded_plan(), tmp_path)
    assert path.read_text(encoding="utf-8") == RECORDED_YAML


def test_recorded_plan_file_keeps_a_set_auftrag(tmp_path: Path) -> None:
    plan = recorded_plan(auftrag="Erfasse den Beleg {beleg} über 5 €.")
    path = save_recorded_plan("aufnahme", plan, tmp_path)
    assert load_plan_file(path).plans["aufnahme"].auftrag == "Erfasse den Beleg {beleg} über 5 €."


def test_created_plan_files_contain_no_auftrag(tmp_path: Path) -> None:
    plans, tasks = tmp_path / "plans", tmp_path / "tasks"
    plans.mkdir()
    tasks.mkdir()
    draft = make_draft()
    plan_path, task_path = save_plan(draft, PROGRAM, plans, tasks)
    _, probe_yaml = probe_files(draft, PROGRAM, "probe")
    for text in (plan_path.read_text(encoding="utf-8"), probe_yaml):
        assert "auftrag" not in yaml.safe_load(text)["plans"][draft.name]
    assert '"auftrag"' not in task_path.read_text(encoding="utf-8")
