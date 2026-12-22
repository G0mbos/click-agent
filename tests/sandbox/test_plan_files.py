"""Contract: Plandatei `sandbox/plans/gnucash.yaml` und Aufgabe `gnucash-porto-plan.json`.

docs/SPEC-PLANER.md 1.1, Abschnitte 7 und 8. Die Datendateien legt der developer an.
Festgelegt:
- Plan `barbuchung` mit den Platzhaltern kasse, kasse_nr, datum, beleg, text, konto,
  betrag; er lädt, enthält keinen `click`/`double_click` und nutzt alle sieben Platzhalter.
- Die Folge der `key`- und `type_text`-Schritte ist genau EXPECTED (Wartepausen dazwischen erlaubt).
- Die Aufgabe gleicht `gnucash-porto.json` bis auf id, Startargument und Pfad der Buchdatei,
  dazu der Planverweis mit den Werten der Porto-Buchung.
Werte erscheinen in Fehlermeldungen nicht (Vergleich über `bool`, Meldung nennt nur Namen).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from click_agent.domain.actions import Key, TypeText, Wait
from click_agent.planfile import GroundStep, ResolvedPlan, load_plan
from click_agent.taskfile import load_task_file, plan_for

SANDBOX = Path(__file__).resolve().parents[2] / "sandbox"
PLAN_FILE = SANDBOX / "plans" / "gnucash.yaml"
PORTO = SANDBOX / "tasks" / "gnucash-porto.json"
PORTO_PLAN = SANDBOX / "tasks" / "gnucash-porto-plan.json"
NAMES = ("kasse", "kasse_nr", "datum", "beleg", "text", "konto", "betrag")
VALUES = {
    "kasse": "1000 Kasse",
    "kasse_nr": "1000",
    "datum": "03.11.2026",
    "beleg": "K-0815",
    "text": "Briefmarken",
    "konto": "4910",
    "betrag": "8,50",
}

type Expected = Key | str  # str: Name des Platzhalters, dessen Wert getippt wird

EXPECTED: tuple[Expected, ...] = (
    Key(keys=("ctrl", "i")),
    "kasse",
    Key(keys=("Return",)),
    Key(keys=("shift", "Tab")),
    Key(keys=("Return",)),
    "kasse_nr",
    Key(keys=("Return",)),
    "datum",
    Key(keys=("Tab",)),
    "beleg",
    Key(keys=("Tab",)),
    "text",
    Key(keys=("Tab",)),
    "konto",
    Key(keys=("Tab",)),
    Key(keys=("Tab",)),
    "betrag",
    Key(keys=("Return",)),
)


def markers() -> dict[str, str]:
    """Erkennbare Ersatzwerte: zeigen, welcher Platzhalter wo steht, ohne echte Werte."""
    return {name: f"<{name}>" for name in NAMES}


def expected_steps(values: dict[str, str]) -> list[Key | TypeText]:
    return [TypeText(text=values[item]) if isinstance(item, str) else item for item in EXPECTED]


def direct_steps(plan: ResolvedPlan) -> list[object]:
    return [step for step in plan.steps if not isinstance(step, Wait)]


def describe(steps: list[object]) -> list[str]:
    """Nur Art und Tasten, nie getippte Werte."""
    return [f"key {'+'.join(s.keys)}" if isinstance(s, Key) else type(s).__name__ for s in steps]


def load_marked() -> ResolvedPlan:
    return load_plan(PLAN_FILE, "barbuchung", markers())


def raw_json(path: Path) -> dict[str, object]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


# --- Plandatei -----------------------------------------------------------------------------------


def test_plan_file_exists() -> None:
    assert PLAN_FILE.is_file(), "sandbox/plans/gnucash.yaml fehlt"


def test_barbuchung_loads_with_exactly_the_seven_placeholders() -> None:
    """Lädt mit genau den sieben Namen; fehlende oder fremde Namen würden `PlanError` geben."""
    plan = load_marked()
    assert plan.name == "barbuchung"


def test_barbuchung_has_no_click_steps() -> None:
    plan = load_marked()
    assert not [s for s in plan.steps if isinstance(s, GroundStep)]


def test_barbuchung_uses_every_placeholder() -> None:
    typed = " ".join(s.text for s in load_marked().steps if isinstance(s, TypeText))
    unused = [name for name in NAMES if f"<{name}>" not in typed]
    assert unused == []


def test_barbuchung_key_and_text_sequence_matches_spec() -> None:
    steps = direct_steps(load_marked())
    assert steps == expected_steps(markers()), describe(steps)


def test_barbuchung_waits_are_positive() -> None:
    waits = [s for s in load_marked().steps if isinstance(s, Wait)]
    assert all(w.seconds > 0 for w in waits)


# --- Aufgabe mit Plan ----------------------------------------------------------------------------


def test_porto_plan_task_loads() -> None:
    taskfile = load_task_file(PORTO_PLAN)
    assert taskfile.task.id == "gnucash-porto-plan"
    assert taskfile.plan is not None
    assert taskfile.plan.file == "gnucash.yaml"
    assert taskfile.plan.name == "barbuchung"


def test_porto_plan_task_has_its_own_title() -> None:
    """Pflicht: eigener Anzeigename, damit die Demo-Oberfläche beide Vorlagen unterscheidet."""
    assert raw_json(PORTO_PLAN).get("title") == "GnuCash: Porto bar buchen (Plan)"
    assert load_task_file(PORTO_PLAN).title == "GnuCash: Porto bar buchen (Plan)"


def test_porto_plan_task_has_the_porto_values() -> None:
    taskfile = load_task_file(PORTO_PLAN)
    assert taskfile.plan is not None
    assert sorted(taskfile.plan.values) == sorted(NAMES)
    wrong = [name for name in NAMES if taskfile.plan.values[name] != VALUES[name]]
    assert wrong == [], "falsche Werte für diese Platzhalter"


def test_porto_plan_resolves_to_eighteen_direct_steps_with_values() -> None:
    plan = plan_for(load_task_file(PORTO_PLAN), PORTO_PLAN)
    assert plan is not None
    steps = direct_steps(plan)
    assert len(steps) == 18, describe(steps)
    matches = steps == expected_steps(VALUES)
    assert matches, f"Schrittfolge weicht ab: {describe(steps)}"


def test_porto_plan_matches_porto_except_id_launch_path_and_plan() -> None:
    porto = raw_json(PORTO)
    with_plan = raw_json(PORTO_PLAN)
    assert set(with_plan) - set(porto) == {"plan"}

    task = with_plan["task"]
    goal = with_plan["goal"]
    assert isinstance(task, dict)
    assert isinstance(goal, dict)
    assert task["id"] == "gnucash-porto-plan"
    assert with_plan["launch"] == ["/app/sandbox/gnucash/start.sh", "gnucash-porto-plan"]
    assert goal["path"] == "/out/gnucash/gnucash-porto-plan.gnucash"

    normalized = copy.deepcopy(with_plan)
    del normalized["plan"]
    normalized_task = normalized["task"]
    normalized_goal = normalized["goal"]
    assert isinstance(normalized_task, dict)
    assert isinstance(normalized_goal, dict)
    normalized_task["id"] = "gnucash-porto"
    normalized_goal["path"] = "/out/gnucash/gnucash-porto.gnucash"
    normalized["launch"] = porto["launch"]
    normalized.pop("title", None)
    porto.pop("title", None)
    different = sorted(k for k in porto if normalized.get(k) != porto[k])
    assert different == []


def test_porto_plan_checks_are_identical_to_porto() -> None:
    porto = load_task_file(PORTO)
    with_plan = load_task_file(PORTO_PLAN)
    assert type(with_plan.goal) is type(porto.goal)
    assert with_plan.goal.model_dump(exclude={"path"}) == porto.goal.model_dump(exclude={"path"})


@pytest.mark.parametrize("path", sorted((SANDBOX / "tasks").glob("*.json")), ids=lambda p: p.stem)
def test_every_sandbox_task_with_plan_resolves(path: Path) -> None:
    taskfile = load_task_file(path)
    resolved = plan_for(taskfile, path)
    assert (resolved is None) == (taskfile.plan is None)
