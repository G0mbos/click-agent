"""Generator `erzeuge` und CLI `trainingsdaten erzeugen` (docs/SPEC-TRAININGSDATEN.md, 6/7).

Integration mit den echten Repo-Dateien (Basisaufgabe gnucash-porto-nutzer, Plan
barbuchung-nutzer.yaml, Aufträge und Konten aus sandbox/plans/vorlagen/), Fehlerpfade und CLI.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import get_args

import pytest

from click_agent import cli
from click_agent.generator import (
    STARTZUSTAENDE,
    STARTZUSTAENDE_C2,
    GeneratorError,
    Split,
    erzeuge,
    load_auftraege,
    load_konten,
)
from click_agent.planfile import fill, load_plan, load_plan_file
from click_agent.taskfile import SqliteGoal, load_task_file, plan_for

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "sandbox" / "tasks"
PLANS = ROOT / "sandbox" / "plans"
BASIS = TASKS / "gnucash-porto-nutzer.json"
PLAN_DATEI = PLANS / "barbuchung-nutzer.yaml"
AUFTRAEGE = PLANS / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = PLANS / "vorlagen" / "barbuchung-konten.csv"
SPLITS: tuple[Split, ...] = get_args(Split.__value__)
PLATZHALTER = ("datum", "beleg", "text", "gegenkonto", "betrag")


def _erzeuge(out: Path, split: Split = "training", anzahl: int = 5, seed: int = 1) -> list[str]:
    return erzeuge(
        aufgabe=BASIS,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split=split,
        anzahl=anzahl,
        seed=seed,
        out=out,
    )


def _startzustaende(split: str) -> tuple[str, ...]:
    """Erlaubte Startzustände des Splits; leer, wenn der Split keinen vorgibt.

    `messung-c` (docs/SPEC-MESSREIHE.md, Abschnitt 8) und `messung-c2` geben einen Startzustand vor.
    """
    return {"messung-c": STARTZUSTAENDE, "messung-c2": STARTZUSTAENDE_C2}.get(split, ())


def _werte_zeilen(out: Path) -> list[dict[str, object]]:
    lines = (out / "werte.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def _einsetzen(text: str, werte: dict[str, str]) -> str:
    for name, wert in werte.items():
        text = text.replace("{" + name + "}", wert)
    return text


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        p.relative_to(directory).as_posix(): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


# --- Ergebnis von erzeuge ------------------------------------------------------------------------


@pytest.mark.parametrize("split", SPLITS)
def test_erzeuge_returns_ids_and_writes_exactly_the_expected_files(
    tmp_path: Path, split: Split
) -> None:
    out = tmp_path / "out"
    ids = _erzeuge(out, split=split, anzahl=3)
    assert ids == [f"bb-{split}-0001", f"bb-{split}-0002", f"bb-{split}-0003"]
    assert sorted(p.name for p in out.iterdir()) == ["plans", "tasks", "werte.jsonl"]
    assert sorted(p.name for p in (out / "tasks").iterdir()) == [f"{i}.json" for i in ids]
    assert [p.name for p in (out / "plans").iterdir()] == ["barbuchung-nutzer.yaml"]


def test_erzeuge_accepts_existing_empty_out_directory(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    assert _erzeuge(out, anzahl=1) == ["bb-training-0001"]


def test_plan_file_is_byte_identical_copy(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _erzeuge(out)
    assert (out / "plans" / "barbuchung-nutzer.yaml").read_bytes() == PLAN_DATEI.read_bytes()


@pytest.mark.parametrize("split", SPLITS)
def test_generated_tasks_load_and_keep_base_settings(tmp_path: Path, split: Split) -> None:
    basis = load_task_file(BASIS)
    assert basis.plan is not None
    out = tmp_path / "out"
    ids = _erzeuge(out, split=split, anzahl=4, seed=11)
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.task.id == task_id
        assert task.title == f"Barbuchung {task_id}"
        # messung-c/-c2 hängen den Startzustand an (eigene Tests: test_generator_messung_c*.py).
        zustaende = _startzustaende(split)
        extra = (task.launch[-1],) if zustaende else ()
        if zustaende:
            assert task.launch[-1] in zustaende
        assert task.launch == (basis.launch[0], task_id, *extra)
        assert task.task.screen == basis.task.screen
        assert task.task.allowed_kinds == basis.task.allowed_kinds
        assert task.task.confirm_rules == basis.task.confirm_rules
        assert task.budget == basis.budget
        assert task.startup_seconds == basis.startup_seconds
        assert task.toolset == basis.toolset
        assert task.plan is not None
        assert task.plan.file == basis.plan.file
        assert task.plan.name == basis.plan.name
        assert set(task.plan.values) == set(PLATZHALTER)


def test_goal_is_sqlite_with_checks_filled_from_values(tmp_path: Path) -> None:
    plan_checks = load_plan_file(PLAN_DATEI).plans["barbuchung_nutzer"].checks
    out = tmp_path / "out"
    for task_id in _erzeuge(out, anzahl=5, seed=5):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        werte = task.plan.values
        assert isinstance(task.goal, SqliteGoal)
        assert task.goal.path == f"/out/gnucash/{task_id}.gnucash"
        assert [c.query for c in task.goal.checks] == [c.query for c in plan_checks]
        # Soll der Buchungsprüfung = Plan-Soll mit eingesetzten Werten; wie das Vorzeichen der
        # Buchungsrichtung ausgedrückt wird, legt der Plan fest (Verhalten:
        # tests/test_plan_barbuchung_richtung.py).
        assert [c.equals for c in task.goal.checks] == [
            "1",
            fill(plan_checks[1].equals, werte),
            "1",  # Nebenwirkungen: genau eine Buchung im Buch
            "102",  # Nebenwirkungen: kein Konto neu angelegt
        ]
        assert werte["betrag"] in task.goal.checks[1].equals
        for check in task.goal.checks:
            expected = {"beleg": werte["beleg"]} if ":beleg" in check.query else {}
            assert check.params == expected
            assert "{" not in check.equals


def test_generated_plan_resolves_with_values(tmp_path: Path) -> None:
    out = tmp_path / "out"
    for task_id in _erzeuge(out, anzahl=3, seed=9):
        path = out / "tasks" / f"{task_id}.json"
        task = load_task_file(path)
        assert task.plan is not None
        resolved = plan_for(task, path)
        assert resolved is not None
        direkt = load_plan(out / "plans" / task.plan.file, task.plan.name, task.plan.values)
        assert resolved == direkt
        texte = [getattr(step, "text", "") for step in direkt.steps]
        assert task.plan.values["beleg"] in texte
        assert task.plan.values["betrag"] in texte


@pytest.mark.parametrize("split", SPLITS)
def test_werte_jsonl_matches_tasks_and_split_pools(tmp_path: Path, split: Split) -> None:
    auftraege = load_auftraege(AUFTRAEGE)
    konten = {k.code: k for k in load_konten(KONTEN)}
    pool = auftraege.zurueckgehalten if split == "messung-d" else auftraege.training
    out = tmp_path / "out"
    ids = _erzeuge(out, split=split, anzahl=40, seed=3)
    zeilen = _werte_zeilen(out)
    assert [z["id"] for z in zeilen] == ids
    for zeile in zeilen:
        zustaende = _startzustaende(split)
        extra = {"startzustand"} if zustaende else set()
        assert set(zeile) == {"id", "split", "auftrag", "werte"} | extra
        if zustaende:
            assert zeile["startzustand"] in zustaende
        assert zeile["split"] == split
        auftrag = zeile["auftrag"]
        werte = zeile["werte"]
        assert isinstance(auftrag, int)
        assert isinstance(werte, dict)
        assert 0 <= auftrag < len(pool)
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.plan is not None
        assert task.plan.values == werte
        assert task.task.goal == _einsetzen(pool[auftrag], werte)
        assert "{" not in task.task.goal
        konto = konten[werte["gegenkonto"]]
        assert konto.text == werte["text"]
        assert konto.zurueckgehalten is (split == "messung-b")


def test_training_never_uses_held_out_text_and_messung_d_only_uses_it(tmp_path: Path) -> None:
    auftraege = load_auftraege(AUFTRAEGE)
    (zurueck,) = auftraege.zurueckgehalten
    for split in SPLITS:
        out = tmp_path / split
        ids = _erzeuge(out, split=split, anzahl=30, seed=4)
        zeilen = _werte_zeilen(out)
        for task_id, zeile in zip(ids, zeilen, strict=True):
            goal = load_task_file(out / "tasks" / f"{task_id}.json").task.goal
            werte = zeile["werte"]
            assert isinstance(werte, dict)
            ist_zurueck = goal == _einsetzen(zurueck, werte)
            assert ist_zurueck is (split == "messung-d"), (split, task_id)


def test_training_uses_all_training_texts_and_several_accounts(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _erzeuge(out, anzahl=60, seed=8)
    zeilen = _werte_zeilen(out)
    assert {z["auftrag"] for z in zeilen} == {0, 1, 2}
    konten = {z["werte"]["gegenkonto"] for z in zeilen}  # type: ignore[index]  # JSON-Objekt
    assert len(konten) > 5


def test_receipt_numbers_are_unique_within_one_call(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _erzeuge(out, anzahl=300, seed=2)
    belege = [z["werte"]["beleg"] for z in _werte_zeilen(out)]  # type: ignore[index]  # JSON-Objekt
    assert len(set(belege)) == 300
    assert all(re.fullmatch(r"K-[0-9]{4}", str(b)) for b in belege)


def test_same_inputs_give_byte_identical_output(tmp_path: Path) -> None:
    _erzeuge(tmp_path / "a", split="messung-b", anzahl=8, seed=123)
    _erzeuge(tmp_path / "b", split="messung-b", anzahl=8, seed=123)
    assert _snapshot(tmp_path / "a") == _snapshot(tmp_path / "b")


def test_different_seed_gives_different_values(tmp_path: Path) -> None:
    _erzeuge(tmp_path / "a", anzahl=8, seed=1)
    _erzeuge(tmp_path / "b", anzahl=8, seed=2)
    assert (tmp_path / "a" / "werte.jsonl").read_bytes() != (
        tmp_path / "b" / "werte.jsonl"
    ).read_bytes()


# --- Fehlerpfade ---------------------------------------------------------------------------------


def test_non_empty_out_is_rejected_and_left_untouched(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "alt.txt").write_text("bleibt", encoding="utf-8")
    with pytest.raises(GeneratorError):
        _erzeuge(out)
    assert _snapshot(out) == {"alt.txt": b"bleibt"}


def test_second_run_into_same_out_is_rejected_and_keeps_first_result(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _erzeuge(out, anzahl=2, seed=1)
    vorher = _snapshot(out)
    with pytest.raises(GeneratorError):
        _erzeuge(out, anzahl=2, seed=99)
    assert _snapshot(out) == vorher


def test_out_that_is_a_file_is_rejected(tmp_path: Path) -> None:
    out = tmp_path / "out"
    out.write_text("datei", encoding="utf-8")
    with pytest.raises(GeneratorError):
        _erzeuge(out)
    assert out.read_text(encoding="utf-8") == "datei"


@pytest.mark.parametrize("anzahl", [0, -1])
def test_anzahl_below_one_is_rejected_without_writing(tmp_path: Path, anzahl: int) -> None:
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(GeneratorError):
        _erzeuge(out, anzahl=anzahl)
    assert list(out.iterdir()) == []


def _basis_kopie(tmp_path: Path, change: dict[str, object]) -> Path:
    """Basisaufgabe mit geänderten Feldern in `<tmp>/sandbox/tasks`, Plan in `.../plans`."""
    root = tmp_path / "sandbox"
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    shutil.copyfile(PLAN_DATEI, root / "plans" / PLAN_DATEI.name)
    data = json.loads(BASIS.read_text(encoding="utf-8"))
    for key, value in change.items():
        if value is None:
            del data[key]
        else:
            data[key] = value
    path = root / "tasks" / "basis.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _erzeuge_aus(aufgabe: Path, out: Path) -> list[str]:
    return erzeuge(
        aufgabe=aufgabe,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split="training",
        anzahl=2,
        seed=1,
        out=out,
    )


def test_base_task_from_copy_works_with_plans_next_to_tasks(tmp_path: Path) -> None:
    aufgabe = _basis_kopie(tmp_path, {})
    out = tmp_path / "out"
    assert _erzeuge_aus(aufgabe, out) == ["bb-training-0001", "bb-training-0002"]
    assert (out / "plans" / PLAN_DATEI.name).read_bytes() == PLAN_DATEI.read_bytes()


def test_base_task_without_plan_is_rejected(tmp_path: Path) -> None:
    aufgabe = _basis_kopie(tmp_path, {"plan": None})
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge_aus(aufgabe, out)
    assert not out.exists() or list(out.iterdir()) == []


def test_base_task_without_sqlite_goal_is_rejected(tmp_path: Path) -> None:
    goal = {"kind": "file", "path": "/out/x.txt", "contains": ["x"]}
    aufgabe = _basis_kopie(tmp_path, {"goal": goal})
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge_aus(aufgabe, out)
    assert not out.exists() or list(out.iterdir()) == []


def test_missing_base_task_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(GeneratorError):
        _erzeuge_aus(tmp_path / "fehlt.json", tmp_path / "out")


def test_invalid_auftraege_are_rejected_before_writing(tmp_path: Path) -> None:
    auftraege = tmp_path / "a.yaml"
    auftraege.write_text("quelle: modell\ntraining: []\nzurueckgehalten: []\n", encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        erzeuge(
            aufgabe=BASIS,
            auftraege=auftraege,
            konten=KONTEN,
            split="training",
            anzahl=1,
            seed=1,
            out=out,
        )
    assert not out.exists() or list(out.iterdir()) == []


def test_invalid_konten_are_rejected_before_writing(tmp_path: Path) -> None:
    konten = tmp_path / "k.csv"
    konten.write_text("code;text;zurueckgehalten\n4120;Gehälter;nein\n", encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        erzeuge(
            aufgabe=BASIS,
            auftraege=AUFTRAEGE,
            konten=konten,
            split="messung-b",
            anzahl=1,
            seed=1,
            out=out,
        )
    assert not out.exists() or list(out.iterdir()) == []


# --- CLI -----------------------------------------------------------------------------------------


def _argv(ziel: Path, **override: str) -> list[str]:
    args = {
        "--aufgabe": str(BASIS),
        "--auftraege": str(AUFTRAEGE),
        "--konten": str(KONTEN),
        "--split": "training",
        "--anzahl": "3",
        "--seed": "5",
        "--out": str(ziel),
    }
    args.update({f"--{k}": v for k, v in override.items()})
    argv = ["trainingsdaten", "erzeugen"]
    for key, value in args.items():
        if value != "":
            argv += [key, value]
    return argv


def _exit_code(argv: list[str]) -> int:
    try:
        return cli.main(argv)
    except SystemExit as stop:  # argparse beendet bei ungültigen Argumenten mit SystemExit(2)
        return int(stop.code or 0)


def test_cli_generates_tasks_and_prints_out_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    assert _exit_code(_argv(out)) == 0
    assert str(out) in capsys.readouterr().out
    assert sorted(p.name for p in (out / "tasks").iterdir()) == [
        "bb-training-0001.json",
        "bb-training-0002.json",
        "bb-training-0003.json",
    ]


def test_cli_matches_library_output(tmp_path: Path) -> None:
    assert _exit_code(_argv(tmp_path / "cli", split="messung-d", anzahl="4", seed="77")) == 0
    _erzeuge(tmp_path / "lib", split="messung-d", anzahl=4, seed=77)
    assert _snapshot(tmp_path / "cli") == _snapshot(tmp_path / "lib")


def test_cli_non_empty_out_exits_2_with_message_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "alt.txt").write_text("bleibt", encoding="utf-8")
    assert _exit_code(_argv(out)) == 2
    assert capsys.readouterr().err.strip()
    assert _snapshot(out) == {"alt.txt": b"bleibt"}


def test_cli_invalid_input_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _exit_code(_argv(tmp_path / "out", konten=str(tmp_path / "fehlt.csv"))) == 2
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize(
    "override",
    [
        {"split": "messung-e"},
        {"anzahl": "0"},
        {"anzahl": "abc"},
        {"seed": "x"},
        {"seed": ""},
        {"out": ""},
        {"aufgabe": ""},
    ],
    ids=[
        "split_e",
        "anzahl_0",
        "anzahl_text",
        "seed_text",
        "ohne_seed",
        "ohne_out",
        "ohne_aufgabe",
    ],
)
def test_cli_invalid_arguments_exit_2_without_writing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], override: dict[str, str]
) -> None:
    out = tmp_path / "out"
    assert _exit_code(_argv(out, **override)) == 2
    assert capsys.readouterr().err.strip()
    assert not out.exists()
