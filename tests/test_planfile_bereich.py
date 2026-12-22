"""Planformat: optionaler Trefferbereich `bereich` an Klick-Schritten (Treffer-Wächter).

Festgelegt im Auftrag „Treffer-Wächter“ (nur zum Sammeln von Trainingsdaten):
- `ClickStep` und `DoubleClickStep` haben optional `bereich` = (x1, y1, x2, y2) in Display-Pixeln.
  Gültig nur mit genau 4 ganzen Zahlen (kein bool, kein float), alle >= 0, x1 <= x2, y1 <= y2;
  sonst werfen `load_plan` und `load_plan_file` einen `PlanError` (fail closed).
- `GroundStep.bereich` übernimmt den Wert unverändert; ohne `bereich` ist er `None`.
- Andere Schritte (type_text, key, wait) mit `bereich` sind ungültig (extra=forbid bleibt).
- `plan from-recording` schreibt weiterhin kein Feld `bereich` (Regression).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import pytest
from fromrecording_helpers import corrected_barbuchung
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from click_agent.fromrecording import build_plan, load_vorlage, parse_schritte, save_recorded_plan
from click_agent.planfile import (
    ClickStep,
    DoubleClickStep,
    GroundStep,
    PlanError,
    load_plan,
    load_plan_file,
)

REPO = Path(__file__).resolve().parents[1]
VORLAGE_BARBUCHUNG = REPO / "sandbox" / "plans" / "vorlagen" / "barbuchung.yaml"


def _write(tmp_path: Path, step_yaml: str, name: str = "p.yaml") -> Path:
    """Plan `probe` mit einem Text-Schritt und dem gegebenen Schritt (YAML-Zeilen, eingerückt)."""
    path = tmp_path / name
    path.write_text(
        "plans:\n"
        "  probe:\n"
        "    description: Probe\n"
        "    placeholders: {}\n"
        "    steps:\n"
        "      - kind: type_text\n"
        '        text: "x"\n'
        f"{step_yaml}",
        encoding="utf-8",
    )
    return path


def _click(kind: str, bereich: str | None) -> str:
    line = f"      - kind: {kind}\n        target: ziel-a\n"
    if bereich is not None:
        line += f"        bereich: {bereich}\n"
    return line


def _ground(path: Path) -> GroundStep:
    plan = load_plan(path, "probe", {})
    step = plan.steps[1]
    assert isinstance(step, GroundStep)
    return step


# --- Gültige Bereiche ----------------------------------------------------------------------------


@pytest.mark.parametrize(("kind", "count"), [("click", 1), ("double_click", 2)])
def test_bereich_is_passed_through_to_ground_step(
    tmp_path: Path, kind: str, count: Literal[1, 2]
) -> None:
    path = _write(tmp_path, _click(kind, "[10, 20, 30, 40]"))

    step = _ground(path)

    assert step == GroundStep(target="ziel-a", count=count, bereich=(10, 20, 30, 40))


@pytest.mark.parametrize("kind", ["click", "double_click"])
def test_step_without_bereich_has_none(tmp_path: Path, kind: str) -> None:
    step = _ground(_write(tmp_path, _click(kind, None)))
    assert step.bereich is None


def test_plan_without_bereich_resolves_exactly_as_before(tmp_path: Path) -> None:
    step = _ground(_write(tmp_path, _click("click", None)))
    assert step == GroundStep(target="ziel-a", count=1)


@pytest.mark.parametrize(
    "bereich",
    [
        pytest.param("[0, 0, 0, 0]", id="null-punkt"),
        pytest.param("[5, 7, 5, 7]", id="x1=x2-y1=y2"),
        pytest.param("[0, 0, 1279, 799]", id="ganzer-bildschirm"),
    ],
)
def test_degenerate_and_full_bereich_are_valid(tmp_path: Path, bereich: str) -> None:
    step = _ground(_write(tmp_path, _click("click", bereich)))
    assert step.bereich is not None
    assert list(step.bereich) == [int(v) for v in bereich.strip("[]").split(",")]


def test_load_plan_file_keeps_bereich_on_click_steps(tmp_path: Path) -> None:
    path = _write(
        tmp_path, _click("click", "[1, 2, 3, 4]") + _click("double_click", "[5, 6, 7, 8]")
    )

    steps = load_plan_file(path).plans["probe"].steps

    click, double = steps[1], steps[2]
    assert isinstance(click, ClickStep)
    assert isinstance(double, DoubleClickStep)
    assert click.bereich == (1, 2, 3, 4)
    assert double.bereich == (5, 6, 7, 8)


def test_bereich_works_together_with_placeholder_target(tmp_path: Path) -> None:
    path = tmp_path / "p.yaml"
    path.write_text(
        "plans:\n"
        "  probe:\n"
        "    description: Probe\n"
        "    placeholders: {konto: Konto}\n"
        "    steps:\n"
        "      - kind: click\n"
        '        target: "Zeile {konto}"\n'
        "        bereich: [1, 2, 3, 4]\n",
        encoding="utf-8",
    )

    plan = load_plan(path, "probe", {"konto": "ziel-b"})

    assert plan.steps == (GroundStep(target="Zeile ziel-b", count=1, bereich=(1, 2, 3, 4)),)


# --- Ungültige Bereiche (fail closed) ------------------------------------------------------------

INVALID = [
    pytest.param("[-1, 0, 5, 5]", id="x1-negativ"),
    pytest.param("[0, -1, 5, 5]", id="y1-negativ"),
    pytest.param("[0, 0, -1, 5]", id="x2-negativ"),
    pytest.param("[0, 0, 5, -1]", id="y2-negativ"),
    pytest.param("[10, 0, 5, 5]", id="x1-groesser-x2"),
    pytest.param("[0, 10, 5, 5]", id="y1-groesser-y2"),
    pytest.param("[6, 0, 5, 5]", id="x1-knapp-groesser-x2"),
    pytest.param("[1, 2, 3]", id="drei-werte"),
    pytest.param("[1, 2, 3, 4, 5]", id="fuenf-werte"),
    pytest.param("[]", id="leer"),
    pytest.param("[1.5, 2, 3, 4]", id="float"),
    pytest.param("[1.0, 2, 3, 4]", id="float-ganzzahlig"),
    pytest.param("[0, 0, 5.0, 5]", id="float-x2"),
    pytest.param("[true, 2, 3, 4]", id="bool"),
    pytest.param("[0, 0, true, true]", id="bool-x2-y2"),
    pytest.param('["1", 2, 3, 4]', id="text-zahl"),
    pytest.param('"1, 2, 3, 4"', id="text"),
    pytest.param("{x1: 1, y1: 2, x2: 3, y2: 4}", id="mapping"),
    pytest.param("7", id="einzelne-zahl"),
]


@pytest.mark.parametrize("bereich", INVALID)
@pytest.mark.parametrize("kind", ["click", "double_click"])
def test_invalid_bereich_is_rejected_by_load_plan(tmp_path: Path, kind: str, bereich: str) -> None:
    path = _write(tmp_path, _click(kind, bereich))
    with pytest.raises(PlanError):
        load_plan(path, "probe", {})


@pytest.mark.parametrize("bereich", INVALID)
def test_invalid_bereich_is_rejected_by_load_plan_file(tmp_path: Path, bereich: str) -> None:
    path = _write(tmp_path, _click("click", bereich))
    with pytest.raises(PlanError):
        load_plan_file(path)


@pytest.mark.parametrize(
    "step_yaml",
    [
        pytest.param('      - kind: type_text\n        text: "y"\n', id="type_text"),
        pytest.param("      - kind: key\n        keys: [tab]\n", id="key"),
        pytest.param("      - kind: wait\n        seconds: 1\n", id="wait"),
    ],
)
def test_bereich_on_non_click_steps_is_rejected(tmp_path: Path, step_yaml: str) -> None:
    path = _write(tmp_path, step_yaml + "        bereich: [1, 2, 3, 4]\n")
    with pytest.raises(PlanError):
        load_plan(path, "probe", {})


def test_invalid_bereich_in_other_plan_of_same_file_is_rejected(tmp_path: Path) -> None:
    """Die ganze Datei wird validiert: Ein kaputter Bereich in einem anderen Plan genügt."""
    path = tmp_path / "p.yaml"
    path.write_text(
        "plans:\n"
        "  gut:\n"
        "    description: g\n"
        "    placeholders: {}\n"
        "    steps: [{kind: click, target: ziel-a, bereich: [1, 2, 3, 4]}]\n"
        "  kaputt:\n"
        "    description: k\n"
        "    placeholders: {}\n"
        "    steps: [{kind: click, target: ziel-b, bereich: [4, 3, 2, 1]}]\n",
        encoding="utf-8",
    )
    with pytest.raises(PlanError):
        load_plan(path, "gut", {})


# --- Property-based ------------------------------------------------------------------------------

coordinate = st.integers(min_value=0, max_value=5000)


@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(a=coordinate, b=coordinate, c=coordinate, d=coordinate)
def test_any_ordered_non_negative_bereich_round_trips(
    tmp_path_factory: pytest.TempPathFactory, a: int, b: int, c: int, d: int
) -> None:
    x1, x2 = sorted((a, c))
    y1, y2 = sorted((b, d))
    tmp = tmp_path_factory.mktemp("rt")

    step = _ground(_write(tmp, _click("click", f"[{x1}, {y1}, {x2}, {y2}]")))

    assert step.bereich == (x1, y1, x2, y2)


@settings(max_examples=100, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    values=st.tuples(
        st.integers(min_value=-5000, max_value=5000),
        st.integers(min_value=-5000, max_value=5000),
        st.integers(min_value=-5000, max_value=5000),
        st.integers(min_value=-5000, max_value=5000),
    )
)
def test_bereich_is_accepted_exactly_when_valid(
    tmp_path_factory: pytest.TempPathFactory, values: tuple[int, int, int, int]
) -> None:
    x1, y1, x2, y2 = values
    valid = min(values) >= 0 and x1 <= x2 and y1 <= y2
    path = _write(tmp_path_factory.mktemp("v"), _click("click", f"[{x1}, {y1}, {x2}, {y2}]"))

    if valid:
        assert _ground(path).bereich == values
    else:
        with pytest.raises(PlanError):
            load_plan(path, "probe", {})


# --- Regression: plan from-recording schreibt kein bereich ---------------------------------------


def test_plan_from_recording_writes_no_bereich_field(tmp_path: Path) -> None:
    plan = build_plan(parse_schritte(corrected_barbuchung()), load_vorlage(VORLAGE_BARBUCHUNG))

    path = save_recorded_plan("barbuchung_vorgefuehrt", plan, tmp_path)

    text = path.read_text(encoding="utf-8")
    assert "bereich" not in text
    for step in load_plan_file(path).plans["barbuchung_vorgefuehrt"].steps:
        if isinstance(step, ClickStep | DoubleClickStep):
            assert step.bereich is None
