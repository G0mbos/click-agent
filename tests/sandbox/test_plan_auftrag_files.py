"""Contract: Die Pläne `barbuchung-nutzer*.yaml` tragen den ersten Trainingssatz als `auftrag`.

docs/SPEC-PLANER.md, Abschnitt 15: wörtlich aus `sandbox/plans/vorlagen/barbuchung-auftraege.yaml`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from click_agent.planfile import load_plan, load_plan_file

PLANS = Path(__file__).resolve().parents[2] / "sandbox" / "plans"
FILES = (
    "barbuchung-nutzer.yaml",
    "barbuchung-nutzer-aufgeklappt.yaml",
    "barbuchung-nutzer-fremdes-konto.yaml",
    "barbuchung-nutzer-kasse-offen.yaml",
)
VALUES = {
    "datum": "03.11.2026",
    "beleg": "K-0815",
    "text": "Briefmarken",
    "gegenkonto": "4910",
    "betrag": "8,50",
}


def first_training_sentence() -> str:
    raw = yaml.safe_load(
        (PLANS / "vorlagen" / "barbuchung-auftraege.yaml").read_text(encoding="utf-8")
    )
    sentence = raw["training"][0]
    assert isinstance(sentence, str)
    return sentence


def test_file_list_covers_all_user_plans() -> None:
    assert sorted(p.name for p in PLANS.glob("barbuchung-nutzer*.yaml")) == sorted(FILES)


@pytest.mark.parametrize("file", FILES)
def test_plan_has_first_training_sentence_as_auftrag(file: str) -> None:
    plans = load_plan_file(PLANS / file).plans
    assert [plan.auftrag for plan in plans.values()] == [first_training_sentence()]


@pytest.mark.parametrize("file", FILES)
def test_loaded_plan_has_the_filled_sentence(file: str) -> None:
    (name,) = load_plan_file(PLANS / file).plans
    assert load_plan(PLANS / file, name, VALUES).auftrag == (
        "Erfasse eine Barzahlung aus der Kasse (1000) über 8,50 € mit dem Belegdatum 03.11.2026 "
        "und der Belegnummer K-0815. Verwende Briefmarken als Buchungstext und buche auf das "
        "Aufwandskonto 4910."
    )
