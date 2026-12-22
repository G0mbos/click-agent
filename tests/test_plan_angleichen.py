"""Platzhalter mit `angleichen` im Plan (docs/SPEC-PLANER.md, Abschnitt 16): Feld, Laden, Schreiben.

Dazu Contract: In `sandbox/plans/` ist es genau beim Platzhalter `text` der vier Pläne
`barbuchung-nutzer*.yaml` gesetzt.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest
import yaml
from plancreate_fakes import PROGRAM, make_draft
from pydantic import ValidationError

from click_agent.fromrecording import save_recorded_plan
from click_agent.plancreate import probe_files, save_plan
from click_agent.planfile import (
    Placeholder,
    Plan,
    PlanError,
    ResolvedPlan,
    load_plan,
    load_plan_file,
)

PLANS = Path(__file__).resolve().parents[1] / "sandbox" / "plans"
PRIVATE_VALUE = "geheimwert-geheimwert"  # erfundener „echter“ Wert; darf in keiner Meldung stehen


def plan_data(placeholders: Mapping[str, object]) -> dict[str, object]:
    return {
        "description": "Testplan",
        "placeholders": dict(placeholders),
        "steps": [{"kind": "type_text", "text": f"{{{name}}}"} for name in placeholders],
    }


def write(directory: Path, placeholders: Mapping[str, object]) -> Path:
    path = directory / "programm.yaml"
    content = yaml.safe_dump(
        {"plans": {"p": plan_data(placeholders)}}, allow_unicode=True, sort_keys=False
    )
    path.write_text(content, encoding="utf-8")
    return path


def aligned(beschreibung: str = "Freitext") -> dict[str, object]:
    return {"beschreibung": beschreibung, "angleichen": True}


# --- Feld -----------------------------------------------------------------------------------------


def test_default_is_off() -> None:
    assert Placeholder(beschreibung="x").angleichen is False
    assert ResolvedPlan(name="p", steps=()).angleichen == ()


def test_placeholder_without_format_accepts_angleichen() -> None:
    assert Placeholder.model_validate(aligned()).angleichen is True


@pytest.mark.parametrize("fmt", ["datum", "betrag"])
def test_angleichen_with_format_is_rejected(fmt: str) -> None:
    with pytest.raises(ValidationError) as caught:
        Placeholder.model_validate({**aligned(), "format": fmt})
    assert "angleichen" in str(caught.value)
    assert "extra_forbidden" not in [error["type"] for error in caught.value.errors()]


@pytest.mark.parametrize("fmt", ["datum", "betrag"])
def test_format_with_angleichen_switched_off_is_valid(fmt: str) -> None:
    data = {"beschreibung": "x", "format": fmt, "angleichen": False}
    assert Placeholder.model_validate(data).angleichen is False


def test_plan_file_with_angleichen_and_format_is_rejected_without_values(tmp_path: Path) -> None:
    path = write(tmp_path, {"betrag": {**aligned(), "format": "betrag"}})
    with pytest.raises(PlanError) as caught:
        load_plan(path, "p", {"betrag": PRIVATE_VALUE})
    assert "betrag" in str(caught.value)
    assert "Extra inputs" not in str(caught.value)
    assert PRIVATE_VALUE not in str(caught.value)


# --- load_plan -----------------------------------------------------------------------------------


def test_load_plan_collects_values_in_placeholder_order(tmp_path: Path) -> None:
    path = write(tmp_path, {"zweck": aligned(), "beleg": "Belegnummer", "anmerkung": aligned()})
    values = {"anmerkung": "Büromat.", "beleg": "K-0815", "zweck": "Porto u. Telefon"}
    assert load_plan(path, "p", values).angleichen == ("Porto u. Telefon", "Büromat.")


def test_load_plan_keeps_values_with_braces_literally(tmp_path: Path) -> None:
    path = write(tmp_path, {"zweck": aligned(), "beleg": "Belegnummer"})
    assert load_plan(path, "p", {"zweck": "{beleg}", "beleg": "1"}).angleichen == ("{beleg}",)


def test_load_plan_without_angleichen_gives_no_values(tmp_path: Path) -> None:
    path = write(tmp_path, {"beleg": "Belegnummer"})
    assert load_plan(path, "p", {"beleg": "K-0815"}).angleichen == ()


# --- Geschriebene Plandateien --------------------------------------------------------------------


def test_recorded_plan_writes_the_field_only_when_true(tmp_path: Path) -> None:
    plan = Plan.model_validate(plan_data({"zweck": aligned(), "beleg": "Belegnummer"}))
    path = save_recorded_plan("aufnahme", plan, tmp_path)
    written = yaml.safe_load(path.read_text(encoding="utf-8"))["plans"]["aufnahme"]["placeholders"]
    assert written == {
        "zweck": {"beschreibung": "Freitext", "angleichen": True},
        "beleg": {"beschreibung": "Belegnummer"},
    }
    assert load_plan_file(path).plans["aufnahme"] == plan


def test_created_plan_files_do_not_contain_the_field(tmp_path: Path) -> None:
    plans, tasks = tmp_path / "plans", tmp_path / "tasks"
    plans.mkdir()
    tasks.mkdir()
    draft = make_draft()
    plan_path, _ = save_plan(draft, PROGRAM, plans, tasks)
    _, probe_yaml = probe_files(draft, PROGRAM, "probe")
    assert "angleichen" not in plan_path.read_text(encoding="utf-8")
    assert "angleichen" not in probe_yaml


# --- Pläne in sandbox/plans ----------------------------------------------------------------------


def test_only_the_text_of_the_user_plans_is_aligned() -> None:
    marked = {
        (path.name, name)
        for path in PLANS.glob("*.yaml")
        for plan in load_plan_file(path).plans.values()
        for name, placeholder in plan.placeholders.items()
        if placeholder.angleichen
    }
    assert marked == {
        ("barbuchung-nutzer.yaml", "text"),
        ("barbuchung-nutzer-aufgeklappt.yaml", "text"),
        ("barbuchung-nutzer-fremdes-konto.yaml", "text"),
        ("barbuchung-nutzer-kasse-offen.yaml", "text"),
    }
