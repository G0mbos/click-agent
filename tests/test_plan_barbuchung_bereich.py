"""Ausgelieferter Plan `barbuchung_nutzer`: jeder Klick-Schritt hat einen Trefferbereich.

Festgelegt (Auftrag „Trefferbereiche im ausgelieferten Plan“):
- `sandbox/plans/barbuchung-nutzer.yaml` lädt mit gültigen Beispielwerten fehlerfrei.
- Jeder click- und double_click-Schritt (im geladenen Plan: `GroundStep`) hat `bereich`.
- Der Plan hat genau 8 Klick-Schritte.
Die Bereichswerte selbst sind Daten und werden hier bewusst nicht festgeschrieben.
"""

from __future__ import annotations

from pathlib import Path

from click_agent.planfile import GroundStep, ResolvedPlan, load_plan

ROOT = Path(__file__).resolve().parents[1]
PLAN_DATEI = ROOT / "sandbox" / "plans" / "barbuchung-nutzer.yaml"

BEISPIELWERTE = {
    "datum": "15.03.2026",
    "beleg": "K-0001",
    "text": "Büromaterial",
    "gegenkonto": "7600",
    "betrag": "12,50",
}


def _plan() -> ResolvedPlan:
    return load_plan(PLAN_DATEI, "barbuchung_nutzer", BEISPIELWERTE)


def _klicks() -> list[GroundStep]:
    return [step for step in _plan().steps if isinstance(step, GroundStep)]


def test_shipped_plan_loads_with_example_values() -> None:
    assert _plan().name == "barbuchung_nutzer"


def test_shipped_plan_has_eight_click_steps() -> None:
    assert len(_klicks()) == 8


def test_every_click_step_of_shipped_plan_has_a_bereich() -> None:
    ohne = [k + 1 for k, step in enumerate(_klicks()) if step.bereich is None]

    assert ohne == [], f"Klick-Schritte ohne bereich (Nr. unter den Klicks): {ohne}"


def test_every_bereich_of_shipped_plan_is_ordered() -> None:
    for step in _klicks():
        assert step.bereich is not None
        x1, y1, x2, y2 = step.bereich
        assert 0 <= x1 <= x2
        assert 0 <= y1 <= y2
