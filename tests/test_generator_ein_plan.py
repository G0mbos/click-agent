"""Generator: Option `--ein-plan` / `erzeuge(..., ein_plan=True)` (docs/SPEC-TRAININGSDATEN.md,
Abschnitt 6, Block „Startzustände im Training (2026-12-20)“; Einsatz im Probelauf, Abschnitt 7a).

Festgelegt:
- Nur zusammen mit `startzustaende`; sonst `GeneratorError` (CLI: Exit 2) und nichts geschrieben.
- Alle Aufgaben verweisen auf den Basisplan der Vorlage (`plan.file`/`plan.name` wie ohne
  Startzustand), `plan.values` wie sonst.
- Zustandspläne werden weder verlangt noch kopiert: `out/plans` enthält nur den Basisplan.
- Startzustand weiterhin reihum als letztes launch-Argument und als `startzustand` in werte.jsonl.
- Zielprüfungen und `forbidden_windows` unverändert aus Basisplan bzw. Vorlage.
- `ein_plan=False` = bisheriges Verhalten (abgedeckt in tests/test_generator_startzustaende.py).

Testdaten: Kopie der Vorlage im tmp-Ordner (Herkunftsregel: keine neuen Plan-, Action- oder
Zieltexte). Wo Zustandspläne vorhanden sein sollen, sind es mechanische Kopien des Basisplans
unter neuem Schlüssel mit absichtlich anderen `checks` (wie in test_generator_startzustaende.py),
damit eine versehentliche Verwendung auffällt.

Typisierung: `erzeuge` über `Callable[..., ...]`, damit mypy vor der Signaturerweiterung sauber ist.
"""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent import cli
from click_agent.generator import GeneratorError, erzeuge
from click_agent.planfile import fill, load_plan, load_plan_file
from click_agent.taskfile import SqliteGoal, load_task_file

ROOT = Path(__file__).resolve().parents[1]
BASIS = ROOT / "sandbox" / "tasks" / "gnucash-porto-nutzer.json"
PLAN_DATEI = ROOT / "sandbox" / "plans" / "barbuchung-nutzer.yaml"
AUFTRAEGE = ROOT / "sandbox" / "plans" / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = ROOT / "sandbox" / "plans" / "vorlagen" / "barbuchung-konten.csv"
BASISPLAN_NAME = "barbuchung_nutzer"
ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")

_ERZEUGE: Callable[..., list[str]] = erzeuge


# --- Testdaten ------------------------------------------------------------------------------------


def _vorlage(root: Path) -> Path:
    """Kopie der Vorlage ohne Zustandspläne: `<root>/tasks/...json`, `<root>/plans/<basisplan>`."""
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    aufgabe = root / "tasks" / BASIS.name
    shutil.copyfile(BASIS, aufgabe)
    shutil.copyfile(PLAN_DATEI, root / "plans" / PLAN_DATEI.name)
    return aufgabe


def _vorlage_mit_zustandsplaenen(root: Path) -> Path:
    """Vorlage plus Zustandspläne (mechanische Kopien mit abweichenden `checks`)."""
    aufgabe = _vorlage(root)
    daten = yaml.safe_load(PLAN_DATEI.read_text(encoding="utf-8"))
    assert isinstance(daten, dict)
    basis = daten["plans"][BASISPLAN_NAME]
    for nummer, zustand in enumerate(ZUSTAENDE):
        plan = copy.deepcopy(basis)
        checks = [dict(c) for c in plan["checks"]][:2]
        checks[0]["equals"] = str(10 + nummer)
        plan["checks"] = checks
        name = f"{BASISPLAN_NAME}_{zustand.replace('-', '_')}"
        text = yaml.safe_dump({"plans": {name: plan}}, sort_keys=False, allow_unicode=True)
        (root / "plans" / f"barbuchung-nutzer-{zustand}.yaml").write_text(text, encoding="utf-8")
    return aufgabe


def _erzeuge(
    aufgabe: Path,
    out: Path,
    *,
    anzahl: int = 6,
    seed: int = 1,
    **extra: object,
) -> list[str]:
    return _ERZEUGE(
        aufgabe=aufgabe,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split="training",
        anzahl=anzahl,
        seed=seed,
        out=out,
        **extra,
    )


def _werte_zeilen(out: Path) -> list[dict[str, Any]]:
    lines = (out / "werte.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def _snapshot(directory: Path) -> dict[str, bytes]:
    return {
        p.relative_to(directory).as_posix(): p.read_bytes()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def _leer_oder_fehlend(out: Path) -> bool:
    return not out.exists() or list(out.iterdir()) == []


def _task_json(out: Path, task_id: str) -> dict[str, Any]:
    daten = json.loads((out / "tasks" / f"{task_id}.json").read_text(encoding="utf-8"))
    assert isinstance(daten, dict)
    return daten


# --- Plan: immer der Basisplan --------------------------------------------------------------------


def test_every_task_references_the_base_plan(tmp_path: Path) -> None:
    basis = load_task_file(BASIS)
    assert basis.plan is not None
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=6, seed=5, startzustaende=ZUSTAENDE, ein_plan=True)
    assert len(ids) == 6
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        assert task.plan.file == basis.plan.file
        assert task.plan.name == basis.plan.name


def test_base_plan_reference_equals_run_without_states(tmp_path: Path) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    ohne = tmp_path / "ohne"
    ein = tmp_path / "ein"
    ids_ohne = _erzeuge(aufgabe, ohne, anzahl=4, seed=3)
    ids_ein = _erzeuge(aufgabe, ein, anzahl=4, seed=3, startzustaende=ZUSTAENDE, ein_plan=True)
    for id_ohne, id_ein in zip(ids_ohne, ids_ein, strict=True):
        plan_ohne = load_task_file(ohne / "tasks" / f"{id_ohne}.json").plan
        plan_ein = load_task_file(ein / "tasks" / f"{id_ein}.json").plan
        assert plan_ohne is not None
        assert plan_ein is not None
        assert (plan_ein.file, plan_ein.name) == (plan_ohne.file, plan_ohne.name)


def test_plan_values_are_the_drawn_values(tmp_path: Path) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=4, seed=6, startzustaende=ZUSTAENDE, ein_plan=True)
    for zeile in _werte_zeilen(out):
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.plan is not None
        assert dict(task.plan.values) == zeile["werte"]
        assert set(task.plan.values) == {"datum", "beleg", "text", "gegenkonto", "betrag"}


def test_template_without_state_plans_is_accepted(tmp_path: Path) -> None:
    """Zustandspläne werden nicht verlangt (ohne ein_plan wäre das ein GeneratorError)."""
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=3, seed=1, startzustaende=ZUSTAENDE, ein_plan=True)
    assert len(ids) == 3


@pytest.mark.parametrize("mit_zustandsplaenen", [False, True])
def test_only_the_base_plan_is_copied_byte_identical(
    tmp_path: Path, mit_zustandsplaenen: bool
) -> None:
    root = tmp_path / "v"
    aufgabe = _vorlage_mit_zustandsplaenen(root) if mit_zustandsplaenen else _vorlage(root)
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=3, seed=1, startzustaende=ZUSTAENDE, ein_plan=True)
    assert {p.name for p in (out / "plans").iterdir()} == {PLAN_DATEI.name}
    assert (out / "plans" / PLAN_DATEI.name).read_bytes() == PLAN_DATEI.read_bytes()


def test_generated_task_plan_resolves_from_the_output_folder(tmp_path: Path) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=3, seed=9, startzustaende=ZUSTAENDE, ein_plan=True)
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        resolved = load_plan(out / "plans" / task.plan.file, task.plan.name, task.plan.values)
        texte = [getattr(step, "text", "") for step in resolved.steps]
        assert task.plan.values["beleg"] in texte


# --- Startzustand: reihum in launch und werte.jsonl -----------------------------------------------


def test_state_is_round_robin_in_launch_and_werte(tmp_path: Path) -> None:
    basis = load_task_file(BASIS)
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    zustaende = ("kasse-offen", "aufgeklappt")
    ids = _erzeuge(aufgabe, out, anzahl=5, seed=2, startzustaende=zustaende, ein_plan=True)
    zeilen = _werte_zeilen(out)
    assert [z["id"] for z in zeilen] == ids
    for nummer, (task_id, zeile) in enumerate(zip(ids, zeilen, strict=True), start=1):
        erwartet = zustaende[(nummer - 1) % 2]
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.launch == (basis.launch[0], task_id, erwartet)
        assert set(zeile) == {"id", "split", "auftrag", "werte", "startzustand"}
        assert zeile["startzustand"] == erwartet


def test_ninety_tasks_with_three_states_give_thirty_each(tmp_path: Path) -> None:
    """Probelauf und Sammlung 2 nutzen dieselbe Reihum-Verteilung (Abschnitt 7a)."""
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=90, seed=90, startzustaende=ZUSTAENDE, ein_plan=True)
    zustaende = [z["startzustand"] for z in _werte_zeilen(out)]
    assert {z: zustaende.count(z) for z in ZUSTAENDE} == dict.fromkeys(ZUSTAENDE, 30)


# --- Prüfungen aus Basisplan und Vorlage ----------------------------------------------------------


def test_goal_checks_come_from_base_plan_even_if_state_plans_exist(tmp_path: Path) -> None:
    plan_checks = load_plan_file(PLAN_DATEI).plans[BASISPLAN_NAME].checks
    aufgabe = _vorlage_mit_zustandsplaenen(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=6, seed=10, startzustaende=ZUSTAENDE, ein_plan=True)
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        werte = dict(task.plan.values)
        assert isinstance(task.goal, SqliteGoal)
        assert task.goal.path == f"/out/gnucash/{task_id}.gnucash"
        assert [c.query for c in task.goal.checks] == [c.query for c in plan_checks]
        assert [c.equals for c in task.goal.checks] == [fill(c.equals, werte) for c in plan_checks]


def test_forbidden_windows_and_task_settings_come_from_template(tmp_path: Path) -> None:
    basis = load_task_file(BASIS)
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=3, seed=12, startzustaende=ZUSTAENDE, ein_plan=True)
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.task.forbidden_windows == basis.task.forbidden_windows
        assert task.task.allowed_kinds == basis.task.allowed_kinds
        assert task.task.confirm_rules == basis.task.confirm_rules
        assert task.budget == basis.budget


# --- Reproduzierbarkeit und Abgrenzung zum Lauf ohne Startzustände --------------------------------


def test_same_inputs_give_identical_output(tmp_path: Path) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    _erzeuge(aufgabe, tmp_path / "a", anzahl=6, seed=8, startzustaende=ZUSTAENDE, ein_plan=True)
    _erzeuge(aufgabe, tmp_path / "b", anzahl=6, seed=8, startzustaende=ZUSTAENDE, ein_plan=True)
    assert _snapshot(tmp_path / "a") == _snapshot(tmp_path / "b")


def _vergleiche_mit_lauf_ohne_zustaende(
    root: Path, zustaende: Sequence[str], anzahl: int, seed: int
) -> None:
    aufgabe = _vorlage(root / "v")
    ohne = root / "ohne"
    ein = root / "ein"
    ids_ohne = _erzeuge(aufgabe, ohne, anzahl=anzahl, seed=seed)
    ids_ein = _erzeuge(
        aufgabe, ein, anzahl=anzahl, seed=seed, startzustaende=zustaende, ein_plan=True
    )
    assert ids_ein == ids_ohne
    # Pläne: identisch (nur der Basisplan).
    assert _snapshot(ein / "plans") == _snapshot(ohne / "plans")
    # Aufgaben: alles außer dem zusätzlichen letzten launch-Argument identisch.
    for nummer, task_id in enumerate(ids_ein, start=1):
        zustand = zustaende[(nummer - 1) % len(zustaende)]
        t_ohne = _task_json(ohne, task_id)
        t_ein = _task_json(ein, task_id)
        assert t_ein.pop("launch") == [*t_ohne.pop("launch"), zustand]
        assert t_ein == t_ohne
    # werte.jsonl: alles außer dem zusätzlichen Feld `startzustand` identisch.
    zeilen_ohne = _werte_zeilen(ohne)
    zeilen_ein = _werte_zeilen(ein)
    assert len(zeilen_ein) == len(zeilen_ohne)
    for zeile_ein, zeile_ohne in zip(zeilen_ein, zeilen_ohne, strict=True):
        zeile_ein.pop("startzustand")
        assert zeile_ein == zeile_ohne


def test_output_differs_from_run_without_states_only_in_launch_and_state(tmp_path: Path) -> None:
    _vergleiche_mit_lauf_ohne_zustaende(tmp_path, ZUSTAENDE, anzahl=6, seed=4)


@settings(max_examples=10, deadline=None)
@given(
    zustaende=st.lists(st.sampled_from(ZUSTAENDE), min_size=1, max_size=3, unique=True),
    anzahl=st.integers(min_value=1, max_value=7),
    seed=st.integers(min_value=0, max_value=10_000),
)
def test_values_and_texts_do_not_depend_on_the_states(
    zustaende: list[str], anzahl: int, seed: int
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        _vergleiche_mit_lauf_ohne_zustaende(Path(tmp), zustaende, anzahl, seed)


# --- Fehler ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("startzustaende", [(), []])
def test_one_plan_with_empty_states_is_rejected_without_writing(
    tmp_path: Path, startzustaende: Sequence[str]
) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=3, startzustaende=startzustaende, ein_plan=True)
    assert _leer_oder_fehlend(out)


def test_one_plan_without_states_argument_is_rejected_without_writing(tmp_path: Path) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=3, ein_plan=True)
    assert list(out.iterdir()) == []


# --- CLI ------------------------------------------------------------------------------------------


def _cli(aufgabe: Path, out: Path, *extra: str) -> int:
    argv = [
        "trainingsdaten",
        "erzeugen",
        "--aufgabe",
        str(aufgabe),
        "--auftraege",
        str(AUFTRAEGE),
        "--konten",
        str(KONTEN),
        "--split",
        "training",
        "--anzahl",
        "4",
        "--seed",
        "5",
        "--out",
        str(out),
        *extra,
    ]
    try:
        return cli.main(argv)
    except SystemExit as stop:  # argparse beendet bei ungültigen Argumenten mit SystemExit(2)
        return int(stop.code or 0)


def test_cli_one_plan_uses_base_plan_and_keeps_states(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    basis = load_task_file(BASIS)
    assert basis.plan is not None
    aufgabe = _vorlage(tmp_path / "v")  # ohne Zustandspläne
    out = tmp_path / "out"
    code = _cli(aufgabe, out, "--startzustaende", "kasse-offen,aufgeklappt", "--ein-plan")
    assert code == 0, capsys.readouterr().err
    zeilen = _werte_zeilen(out)
    assert [z["startzustand"] for z in zeilen] == [
        "kasse-offen",
        "aufgeklappt",
        "kasse-offen",
        "aufgeklappt",
    ]
    for zeile in zeilen:
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.plan is not None
        assert (task.plan.file, task.plan.name) == (basis.plan.file, basis.plan.name)
        assert task.launch[-1] == zeile["startzustand"]
    assert {p.name for p in (out / "plans").iterdir()} == {PLAN_DATEI.name}


def test_cli_one_plan_without_states_exits_2_without_writing(tmp_path: Path) -> None:
    aufgabe = _vorlage(tmp_path / "v")
    out = tmp_path / "out"
    assert _cli(aufgabe, out, "--ein-plan") == 2
    assert _leer_oder_fehlend(out)
