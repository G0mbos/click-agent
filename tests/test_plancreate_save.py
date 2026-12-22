"""Plan erstellen: Speichern als Plan und Vorlage (SPEC-PLAN-ERSTELLEN, Abschnitt 7).

Festgelegt im Auftrag zu Baustein 18: Dateiname = Planname mit „-“ statt „_“; `<stem>.yaml` in
`plans/`, `<stem>.json` in `tasks/` (Inhalt wie `probe_files` mit `probe_id=stem`); gibt es eine der
Dateien schon oder den Plannamen in irgendeiner `plans/*.yaml`, dann `SaveError("Plan existiert
bereits")` und nichts wird geschrieben. Danach findet der Katalog des Zuordnens den Plan.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from plancreate_fakes import PROGRAM, make_draft

from click_agent.assign import build_catalog
from click_agent.plancreate import SaveError, probe_files, save_plan
from click_agent.planfile import load_plan_file
from click_agent.taskfile import load_task_file
from click_agent.ui.plan import load_templates

REPO = Path(__file__).resolve().parent.parent
EXISTS = "Plan existiert bereits"


@pytest.fixture
def dirs(tmp_path: Path) -> tuple[Path, Path]:
    """Kopie des echten Plans `gnucash.yaml` und einer Vorlage, die auf `barbuchung` verweist."""
    plans, tasks = tmp_path / "plans", tmp_path / "tasks"
    plans.mkdir()
    tasks.mkdir()
    shutil.copy(REPO / "sandbox" / "plans" / "gnucash.yaml", plans / "gnucash.yaml")
    shutil.copy(
        REPO / "sandbox" / "tasks" / "gnucash-porto-plan.json", tasks / "gnucash-porto-plan.json"
    )
    return plans, tasks


def snapshot(*folders: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(folder.parent)): path.read_bytes()
        for folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def test_save_writes_plan_and_template(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    draft = make_draft(name="bank_gebuehr")
    plan_path, task_path = save_plan(draft, PROGRAM, plans, tasks)
    assert plan_path == plans / "bank-gebuehr.yaml"
    assert task_path == tasks / "bank-gebuehr.json"
    assert load_plan_file(plan_path).plans == {"bank_gebuehr": draft.plan}
    expected, yaml_text = probe_files(draft, PROGRAM, "bank-gebuehr")
    assert load_task_file(task_path) == expected
    assert plan_path.read_text(encoding="utf-8") == yaml_text


def test_saved_template_targets_out_folder(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    _, task_path = save_plan(make_draft(), PROGRAM, plans, tasks)
    template = load_task_file(task_path)
    assert template.task.id == "bankgebuehr"
    assert template.launch == ("/app/sandbox/gnucash/start.sh", "bankgebuehr")
    assert template.plan is not None
    assert template.plan.file == "bankgebuehr.yaml"


def test_catalog_finds_saved_plan(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    draft = make_draft()
    save_plan(draft, PROGRAM, plans, tasks)
    catalog = build_catalog(load_templates(tasks), tasks)
    entries = {entry.name: entry for entry in catalog}
    assert set(entries) == {"barbuchung", "bankgebuehr"}
    assert entries["bankgebuehr"].plan == draft.plan
    assert entries["bankgebuehr"].template_name == "bankgebuehr"
    assert entries["bankgebuehr"].plan_file == "bankgebuehr.yaml"


def test_existing_plan_name_in_other_file_is_rejected(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    before = snapshot(plans, tasks)
    with pytest.raises(SaveError) as info:
        save_plan(make_draft(name="barbuchung"), PROGRAM, plans, tasks)
    assert str(info.value) == EXISTS
    assert snapshot(plans, tasks) == before


@pytest.mark.parametrize("existing", ["plans/bankgebuehr.yaml", "tasks/bankgebuehr.json"])
def test_existing_file_is_rejected_and_nothing_changes(
    dirs: tuple[Path, Path], existing: str
) -> None:
    plans, tasks = dirs
    (plans.parent / existing).write_text("alt", encoding="utf-8")
    before = snapshot(plans, tasks)
    with pytest.raises(SaveError) as info:
        save_plan(make_draft(), PROGRAM, plans, tasks)
    assert str(info.value) == EXISTS
    assert snapshot(plans, tasks) == before


def test_saving_twice_is_rejected(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    save_plan(make_draft(), PROGRAM, plans, tasks)
    before = snapshot(plans, tasks)
    with pytest.raises(SaveError):
        save_plan(make_draft(), PROGRAM, plans, tasks)
    assert snapshot(plans, tasks) == before


def test_name_collision_after_underscore_mapping_is_rejected(dirs: tuple[Path, Path]) -> None:
    """„bank_gebuehr“ und eine vorhandene Datei „bank-gebuehr.yaml“ belegen denselben Dateinamen."""
    plans, tasks = dirs
    save_plan(make_draft(name="bank_gebuehr"), PROGRAM, plans, tasks)
    before = snapshot(plans, tasks)
    with pytest.raises(SaveError):
        save_plan(make_draft(name="bank_gebuehr"), PROGRAM, plans, tasks)
    assert snapshot(plans, tasks) == before


def test_existing_files_are_not_modified(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    before = snapshot(plans, tasks)
    save_plan(make_draft(), PROGRAM, plans, tasks)
    after = snapshot(plans, tasks)
    assert {key: after[key] for key in before} == before
    assert set(after) - set(before) == {
        str(Path("plans") / "bankgebuehr.yaml"),
        str(Path("tasks") / "bankgebuehr.json"),
    }


def test_save_rejects_unknown_program(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    before = snapshot(plans, tasks)
    with pytest.raises(ValueError, match=r"."):
        save_plan(make_draft(), "excel", plans, tasks)
    assert snapshot(plans, tasks) == before


def test_saved_files_contain_no_sample_values_in_plan(dirs: tuple[Path, Path]) -> None:
    plans, tasks = dirs
    plan_path, _ = save_plan(make_draft(), PROGRAM, plans, tasks)
    assert "Testgebuehr" not in plan_path.read_text(encoding="utf-8")
