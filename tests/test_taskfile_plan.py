"""Plan in der Aufgabendatei (docs/SPEC-PLANER.md 1.1, Abschnitt 6).

Festgelegt im Auftrag zu Baustein 17:
- `TaskPlan(file, name, values)`, frozen, `extra="forbid"`; `file` nur ein Dateiname nach
  `^[a-z0-9-]+\\.yaml$` (kein Pfad, kein `..`).
- `TaskFile.plan: TaskPlan | None = None`.
- `plan_for(taskfile, task_path)`: `None` ohne Plan, sonst
  `load_plan(task_path.parent.parent / "plans" / file, name, values)`.
- `load_task_file` prüft einen genannten Plan schon beim Laden und wirft dann `ValueError`
  (derselbe Typ wie bisher bei ungültigen Aufgabendateien).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from click_agent.domain.actions import Key, TypeText
from click_agent.planfile import GroundStep, ResolvedPlan
from click_agent.taskfile import TaskFile, TaskPlan, load_task_file, plan_for

PRIVATE_VALUE = "geheimwert-geheimwert"  # erfundener „echter“ Wert; darf in keiner Meldung stehen

PLAN_YAML = """\
plans:
  buchung:
    description: Testplan
    placeholders:
      konto: Kontonummer
      betrag: Geldbetrag
    steps:
      - kind: double_click
        target: "Konto {konto}"
      - kind: type_text
        text: "{betrag}"
      - kind: key
        keys: [Return]
"""

EXPECTED = ResolvedPlan(
    name="buchung",
    steps=(
        GroundStep(target="Konto 4910", count=2),
        TypeText(text="8,50"),
        Key(keys=("enter",)),
    ),
)


def task_data(plan: dict[str, object] | None = None) -> dict[str, object]:
    data: dict[str, object] = {
        "task": {
            "id": "gnucash-test",
            "goal": "Buche etwas.",
            "screen": {"width": 1280, "height": 800},
            "allowed_kinds": ["click", "type_text", "key", "wait"],
            "confirm_rules": [],
        },
        "goal": {"kind": "file", "path": "/out/x.txt", "contains": ["x"]},
        "launch": ["/app/sandbox/gnucash/start.sh", "gnucash-test"],
    }
    if plan is not None:
        data["plan"] = plan
    return data


def plan_ref(
    file: str = "programm.yaml",
    name: str = "buchung",
    values: dict[str, str] | None = None,
) -> dict[str, object]:
    return {
        "file": file,
        "name": name,
        "values": values if values is not None else {"konto": "4910", "betrag": "8,50"},
    }


def make_tree(
    root: Path, plan: dict[str, object] | None, plan_yaml: str | None = PLAN_YAML
) -> Path:
    """Legt `root/tasks/gnucash-test.json` und `root/plans/programm.yaml` an; gibt Aufgabenpfad."""
    tasks = root / "tasks"
    tasks.mkdir(parents=True)
    if plan_yaml is not None:
        plans = root / "plans"
        plans.mkdir()
        (plans / "programm.yaml").write_text(plan_yaml, encoding="utf-8")
    task_path = tasks / "gnucash-test.json"
    task_path.write_text(json.dumps(task_data(plan)), encoding="utf-8")
    return task_path


# --- Ohne Plan: alles wie bisher -----------------------------------------------------------------


def test_task_file_without_plan_has_no_plan(tmp_path: Path) -> None:
    task_path = make_tree(tmp_path, None, plan_yaml=None)
    assert load_task_file(task_path).plan is None


def test_plan_for_without_plan_returns_none(tmp_path: Path) -> None:
    task_path = make_tree(tmp_path, None, plan_yaml=None)
    assert plan_for(load_task_file(task_path), task_path) is None


# --- Mit Plan ------------------------------------------------------------------------------------


def test_task_file_with_plan_keeps_reference(tmp_path: Path) -> None:
    task_path = make_tree(tmp_path, plan_ref())

    loaded = load_task_file(task_path)

    assert loaded.plan == TaskPlan(
        file="programm.yaml", name="buchung", values={"konto": "4910", "betrag": "8,50"}
    )


def test_plan_for_resolves_plan_from_plans_folder_next_to_tasks(tmp_path: Path) -> None:
    task_path = make_tree(tmp_path, plan_ref())
    assert plan_for(load_task_file(task_path), task_path) == EXPECTED


def test_plan_for_does_not_look_in_tasks_folder(tmp_path: Path) -> None:
    """Liegt die Plandatei nur neben der Aufgabe (in `tasks/`), wird sie nicht gefunden."""
    task_path = make_tree(tmp_path, None, plan_yaml=None)
    (task_path.parent / "programm.yaml").write_text(PLAN_YAML, encoding="utf-8")
    taskfile = TaskFile.model_validate(task_data(plan_ref()))

    with pytest.raises(ValueError, match=r"\S"):
        plan_for(taskfile, task_path)


def test_task_plan_is_frozen_and_forbids_extra_fields() -> None:
    plan = TaskPlan(file="programm.yaml", name="buchung", values={})
    with pytest.raises(ValidationError):
        plan.name = "anders"  # type: ignore[misc]  # frozen: Zuweisung muss scheitern
    with pytest.raises(ValidationError):
        TaskPlan.model_validate({"file": "programm.yaml", "name": "b", "values": {}, "x": 1})


@pytest.mark.parametrize("file", ["gnucash.yaml", "a-1.yaml", "0.yaml"])
def test_task_plan_accepts_plain_file_names(file: str) -> None:
    assert TaskPlan(file=file, name="b", values={}).file == file


# --- Ablehnung beim Laden (fail closed) ---------------------------------------------------------


@pytest.mark.parametrize(
    ("plan", "plan_yaml"),
    [
        pytest.param(plan_ref(), None, id="plandatei-fehlt"),
        pytest.param(plan_ref(name="unbekannt"), PLAN_YAML, id="planname-unbekannt"),
        pytest.param(plan_ref(values={"konto": "4910"}), PLAN_YAML, id="wert-fehlt"),
        pytest.param(
            plan_ref(values={"konto": "4910", "betrag": "8,50", "zusatz": "x"}),
            PLAN_YAML,
            id="wert-nicht-deklariert",
        ),
        pytest.param(plan_ref(), "plans: [kaputt\n", id="yaml-kaputt"),
        pytest.param(plan_ref(), "plans: {}\n", id="plan-fehlt-in-datei"),
    ],
)
def test_broken_plan_rejects_task_file_on_load(
    tmp_path: Path, plan: dict[str, object], plan_yaml: str | None
) -> None:
    task_path = make_tree(tmp_path, plan, plan_yaml=plan_yaml)
    with pytest.raises(ValueError, match=r"\S"):
        load_task_file(task_path)


def test_rejection_on_load_names_no_values(tmp_path: Path) -> None:
    values = {
        "konto": f"{PRIVATE_VALUE}-konto",
        "betrag": f"{PRIVATE_VALUE}-betrag",
        "zusatz": f"{PRIVATE_VALUE}-z",
    }
    task_path = make_tree(tmp_path, plan_ref(values=values))

    with pytest.raises(ValueError, match="zusatz") as caught:
        load_task_file(task_path)
    assert PRIVATE_VALUE not in str(caught.value)


def test_rejection_on_load_for_missing_value_names_the_placeholder(tmp_path: Path) -> None:
    task_path = make_tree(tmp_path, plan_ref(values={"konto": f"{PRIVATE_VALUE}-konto"}))

    with pytest.raises(ValueError, match="betrag") as caught:
        load_task_file(task_path)
    assert PRIVATE_VALUE not in str(caught.value)


# --- Sicherheit: kein Pfad-Ausbruch über `file` -------------------------------------------------

ESCAPES = [
    "../programm.yaml",
    "../plans/programm.yaml",
    "..",
    "a/b.yaml",
    "plans/programm.yaml",
    "a\\b.yaml",
    "..\\programm.yaml",
    "/etc/programm.yaml",
    "C:/programm.yaml",
    "C:\\programm.yaml",
    "\\\\server\\share\\programm.yaml",
    "programm.yml",
    "programm.yaml.txt",
    "Programm.yaml",
    ".yaml",
    "programm.yaml\n",
    "programm .yaml",
    "",
]


@pytest.mark.parametrize("file", ESCAPES)
def test_task_plan_rejects_path_like_file(file: str) -> None:
    with pytest.raises(ValidationError):
        TaskPlan(file=file, name="buchung", values={})


@pytest.mark.parametrize("file", ["../programm.yaml", "../plans/programm.yaml", "a/b.yaml"])
def test_path_escape_rejects_task_file_even_if_target_exists(tmp_path: Path, file: str) -> None:
    """Die Zieldatei existiert jeweils; abgelehnt wird trotzdem, schon am Dateinamen."""
    task_path = make_tree(tmp_path, plan_ref(file=file))
    (tmp_path / "programm.yaml").write_text(PLAN_YAML, encoding="utf-8")
    (tmp_path / "tasks" / "a").mkdir()
    (tmp_path / "tasks" / "a" / "b.yaml").write_text(PLAN_YAML, encoding="utf-8")
    (tmp_path / "plans" / "a").mkdir()
    (tmp_path / "plans" / "a" / "b.yaml").write_text(PLAN_YAML, encoding="utf-8")

    with pytest.raises(ValueError, match=r"\S"):
        load_task_file(task_path)
