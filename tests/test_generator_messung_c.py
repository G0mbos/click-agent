"""Generator-Split `messung-c`: anderer Startzustand (docs/SPEC-MESSREIHE.md, Abschnitt 8;
Mechanik docs/SPEC-GNUCASH.md, Abschnitt 13).

Erwartung: Konten wie im Training (ohne zurückgehaltene), Texte aus dem Trainingspool; der
Startzustand wechselt reihum nach der Aufgabennummer (aufgeklappt, kasse-offen, fremdes-konto) und
steht als letztes Argument im `launch`-Befehl und als `startzustand` in der werte.jsonl-Zeile.
Andere Splits bleiben unverändert (kein Startzustand). Integration mit den echten Repo-Dateien.

`messung-c` kommt über `parametrize` in die Tests, damit die Typprüfung schon vor der
Erweiterung des Literal-Typs `Split` sauber bleibt.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import get_args

import pytest

from click_agent import cli
from click_agent.generator import Split, erzeuge, load_auftraege, load_konten
from click_agent.taskfile import SqliteGoal, load_task_file

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "sandbox" / "tasks"
PLANS = ROOT / "sandbox" / "plans"
BASIS = TASKS / "gnucash-porto-nutzer.json"
AUFTRAEGE = PLANS / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = PLANS / "vorlagen" / "barbuchung-konten.csv"
ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
C = pytest.mark.parametrize("split", ["messung-c"])
ANDERE = pytest.mark.parametrize("split", ["training", "messung-a", "messung-b", "messung-d"])


def _erzeuge(out: Path, split: Split, anzahl: int = 6, seed: int = 1) -> list[str]:
    return erzeuge(
        aufgabe=BASIS,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split=split,
        anzahl=anzahl,
        seed=seed,
        out=out,
    )


def _werte_zeilen(out: Path) -> list[dict[str, object]]:
    lines = (out / "werte.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def _erwarteter_zustand(nummer: int) -> str:
    """Aufgabe 1 → aufgeklappt, 2 → kasse-offen, 3 → fremdes-konto, 4 → aufgeklappt …"""
    return ZUSTAENDE[(nummer - 1) % len(ZUSTAENDE)]


# --- Split-Typ -----------------------------------------------------------------------------------


def test_split_literal_contains_messung_c() -> None:
    assert "messung-c" in get_args(Split.__value__)


# --- Ergebnis ------------------------------------------------------------------------------------


@C
def test_messung_c_ids_follow_the_usual_scheme(tmp_path: Path, split: Split) -> None:
    assert _erzeuge(tmp_path / "out", split, anzahl=3) == [
        "bb-messung-c-0001",
        "bb-messung-c-0002",
        "bb-messung-c-0003",
    ]


@C
def test_messung_c_launch_is_base_launch_plus_state_in_round_robin(
    tmp_path: Path, split: Split
) -> None:
    basis = load_task_file(BASIS)
    out = tmp_path / "out"
    ids = _erzeuge(out, split, anzahl=7, seed=2)
    for nummer, task_id in enumerate(ids, start=1):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.launch == (basis.launch[0], task_id, _erwarteter_zustand(nummer))


@C
def test_messung_c_werte_line_records_the_state_of_the_task(tmp_path: Path, split: Split) -> None:
    out = tmp_path / "out"
    ids = _erzeuge(out, split, anzahl=5, seed=3)
    zeilen = _werte_zeilen(out)
    assert [z["id"] for z in zeilen] == ids
    for nummer, zeile in enumerate(zeilen, start=1):
        assert set(zeile) == {"id", "split", "auftrag", "werte", "startzustand"}
        assert zeile["split"] == "messung-c"
        assert zeile["startzustand"] == _erwarteter_zustand(nummer)
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.launch[-1] == zeile["startzustand"]


@C
def test_messung_c_with_20_tasks_splits_states_7_7_6(tmp_path: Path, split: Split) -> None:
    out = tmp_path / "out"
    _erzeuge(out, split, anzahl=20, seed=20)
    zaehler = Counter(str(z["startzustand"]) for z in _werte_zeilen(out))
    assert zaehler == {"aufgeklappt": 7, "kasse-offen": 7, "fremdes-konto": 6}


@C
def test_messung_c_state_order_does_not_depend_on_seed(tmp_path: Path, split: Split) -> None:
    for seed in (1, 99, 12345):
        out = tmp_path / f"s{seed}"
        _erzeuge(out, split, anzahl=4, seed=seed)
        assert [z["startzustand"] for z in _werte_zeilen(out)] == [
            "aufgeklappt",
            "kasse-offen",
            "fremdes-konto",
            "aufgeklappt",
        ]


@C
def test_messung_c_uses_training_texts_and_non_held_out_accounts(
    tmp_path: Path, split: Split
) -> None:
    auftraege = load_auftraege(AUFTRAEGE)
    konten = {k.code: k for k in load_konten(KONTEN)}
    out = tmp_path / "out"
    _erzeuge(out, split, anzahl=40, seed=4)
    for zeile in _werte_zeilen(out):
        auftrag = zeile["auftrag"]
        werte = zeile["werte"]
        assert isinstance(auftrag, int)
        assert isinstance(werte, dict)
        assert 0 <= auftrag < len(auftraege.training)
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        text = auftraege.training[auftrag]
        for name, wert in werte.items():
            text = text.replace("{" + name + "}", wert)
        assert task.task.goal == text
        assert konten[werte["gegenkonto"]].zurueckgehalten is False


@C
def test_messung_c_keeps_forbidden_windows_and_count_checks(tmp_path: Path, split: Split) -> None:
    basis = load_task_file(BASIS)
    out = tmp_path / "out"
    training = _erzeuge(tmp_path / "training", "training", anzahl=1, seed=5)
    ids = _erzeuge(out, split, anzahl=3, seed=5)
    referenz = load_task_file(tmp_path / "training" / "tasks" / f"{training[0]}.json")
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.task.forbidden_windows == basis.task.forbidden_windows
        assert task.task.allowed_kinds == basis.task.allowed_kinds
        assert isinstance(task.goal, SqliteGoal)
        assert isinstance(referenz.goal, SqliteGoal)
        assert [c.query for c in task.goal.checks] == [c.query for c in referenz.goal.checks]


@C
def test_messung_c_same_inputs_give_identical_output(tmp_path: Path, split: Split) -> None:
    _erzeuge(tmp_path / "a", split, anzahl=6, seed=8)
    _erzeuge(tmp_path / "b", split, anzahl=6, seed=8)
    for name in ("werte.jsonl", *(f"tasks/bb-messung-c-000{i}.json" for i in range(1, 7))):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


# --- andere Splits unverändert -------------------------------------------------------------------


@ANDERE
def test_other_splits_have_no_state_in_launch_or_werte_line(tmp_path: Path, split: Split) -> None:
    basis = load_task_file(BASIS)
    out = tmp_path / "out"
    ids = _erzeuge(out, split, anzahl=4, seed=6)
    for zeile in _werte_zeilen(out):
        assert "startzustand" not in zeile
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.launch == (basis.launch[0], task_id)


# --- CLI -----------------------------------------------------------------------------------------


def test_cli_accepts_split_messung_c(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    argv = [
        "trainingsdaten",
        "erzeugen",
        "--aufgabe",
        str(BASIS),
        "--auftraege",
        str(AUFTRAEGE),
        "--konten",
        str(KONTEN),
        "--split",
        "messung-c",
        "--anzahl",
        "3",
        "--seed",
        "5",
        "--out",
        str(out),
    ]
    try:
        code = cli.main(argv)
    except SystemExit as stop:  # argparse beendet bei ungültigen Argumenten mit SystemExit(2)
        code = int(stop.code or 0)
    assert code == 0, capsys.readouterr().err
    assert [z["startzustand"] for z in _werte_zeilen(out)] == list(ZUSTAENDE)
