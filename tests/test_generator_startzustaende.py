"""Generator: Startzustände im Training (docs/SPEC-TRAININGSDATEN.md, Abschnitt 6, Block
„Startzustände im Training (2026-12-20)“; Zustände wie docs/SPEC-GNUCASH.md, Abschnitt 13).

Festgelegt:
- `erzeuge(..., startzustaende=...)`: nur mit `split="training"`; Werte aus `STARTZUSTAENDE`, keine
  Doppelten; sonst `GeneratorError`, und es wird nichts geschrieben. Leere Folge = bisherige
  Ausgabe byte-gleich.
- Reihum: Aufgabe n bekommt `startzustaende[(n-1) % len]`; als letztes launch-Argument und als
  `startzustand` in werte.jsonl.
- Plan je Aufgabe: Datei `<basisplan>-<zustand>.yaml` im Plan-Ordner der Vorlage
  (`barbuchung-nutzer-aufgeklappt.yaml` usw.), `plan.values` wie bisher; die Plandateien landen in
  `out/plans` (der Basisplan weiterhin auch). Fehlt die Datei oder der Plan darin → Fehler.
- Zielprüfungen und `forbidden_windows` kommen immer aus Basisplan bzw. Vorlage, unabhängig vom
  Inhalt der Zustandspläne (die Testpläne haben absichtlich abweichende `checks`).
- CLI `trainingsdaten erzeugen ... --startzustaende a,b` reicht durch; ungültig → Exit 2.

Planname (Spezifikation, Abschnitte 3 und 6): Basisplan-Name mit `_`, dann `_`, dann der Zustand
mit `_` statt `-` (`barbuchung_nutzer_kasse_offen`), Datei = Name mit `_` → `-`
(`barbuchung-nutzer-kasse-offen.yaml`). Plannamen enthalten keine Bindestriche.

Testdaten: Kopie der Vorlage im tmp-Ordner (`tasks/`, `plans/`); Zustandspläne sind mechanische
Kopien von barbuchung-nutzer.yaml mit umbenanntem Schlüssel (Herkunftsregel: keine neuen Ziel- oder
Action-Texte), nur die `checks` werden absichtlich verändert.

Typisierung: `erzeuge` und `STARTZUSTAENDE` werden über `Callable[..., ...]` bzw. das Modulobjekt
angesprochen, damit mypy schon vor der Erweiterung der Signatur sauber bleibt.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import shutil
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from click_agent import cli
from click_agent.generator import GeneratorError, Split, erzeuge
from click_agent.planfile import fill, load_plan, load_plan_file
from click_agent.taskfile import SqliteGoal, load_task_file

ROOT = Path(__file__).resolve().parents[1]
BASIS = ROOT / "sandbox" / "tasks" / "gnucash-porto-nutzer.json"
PLAN_DATEI = ROOT / "sandbox" / "plans" / "barbuchung-nutzer.yaml"
AUFTRAEGE = ROOT / "sandbox" / "plans" / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = ROOT / "sandbox" / "plans" / "vorlagen" / "barbuchung-konten.csv"
MAKE_GCM = ROOT / "sandbox" / "gnucash" / "make_gcm.py"
BASISPLAN_NAME = "barbuchung_nutzer"  # Schlüssel in barbuchung-nutzer.yaml
ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
SPLITS: tuple[Split, ...] = get_args(Split.__value__)
NICHT_TRAINING: tuple[Split, ...] = tuple(s for s in SPLITS if s != "training")

# Ohne Typprüfung der Schlüsselwörter, bis `startzustaende` Teil der Signatur ist.
_ERZEUGE: Callable[..., list[str]] = erzeuge


def _plan_datei(zustand: str) -> str:
    return f"barbuchung-nutzer-{zustand}.yaml"


def _plan_name(zustand: str) -> str:
    """`barbuchung_nutzer_kasse_offen` usw.: keine Bindestriche (wie `plan from-recording`)."""
    return f"{BASISPLAN_NAME}_{zustand.replace('-', '_')}"


# --- Testdaten ------------------------------------------------------------------------------------


def _vorlage(root: Path) -> Path:
    """Kopie der Vorlage: `<root>/tasks/gnucash-porto-nutzer.json`, `<root>/plans/<basisplan>`."""
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    aufgabe = root / "tasks" / BASIS.name
    shutil.copyfile(BASIS, aufgabe)
    shutil.copyfile(PLAN_DATEI, root / "plans" / PLAN_DATEI.name)
    return aufgabe


def _basisplan_daten() -> dict[str, Any]:
    daten = yaml.safe_load(PLAN_DATEI.read_text(encoding="utf-8"))
    assert isinstance(daten, dict)
    plan = daten["plans"][BASISPLAN_NAME]
    assert isinstance(plan, dict)
    return plan


def _zustandsplan(
    plans_dir: Path, zustand: str, *, schluessel: Sequence[str] | None = None
) -> Path:
    """Mechanische Kopie des Basisplans unter neuem Schlüssel, mit absichtlich anderen `checks`."""
    plan = _basisplan_daten()
    checks = [dict(c) for c in plan["checks"]][:2]
    checks[0]["equals"] = str(10 + ZUSTAENDE.index(zustand))  # weicht vom Basisplan ab
    plan["checks"] = checks
    namen = [_plan_name(zustand)] if schluessel is None else list(schluessel)
    path = plans_dir / _plan_datei(zustand)
    text = yaml.safe_dump(
        {"plans": {name: copy.deepcopy(plan) for name in namen}},
        sort_keys=False,
        allow_unicode=True,
    )
    path.write_text(text, encoding="utf-8")
    return path


def _vorlage_mit_plaenen(root: Path, zustaende: Sequence[str] = ZUSTAENDE) -> Path:
    aufgabe = _vorlage(root)
    for zustand in zustaende:
        _zustandsplan(root / "plans", zustand)
    return aufgabe


def _erzeuge(
    aufgabe: Path,
    out: Path,
    *,
    split: Split = "training",
    anzahl: int = 6,
    seed: int = 1,
    **extra: object,
) -> list[str]:
    return _ERZEUGE(
        aufgabe=aufgabe,
        auftraege=AUFTRAEGE,
        konten=KONTEN,
        split=split,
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


# --- gemeinsame Liste der Startzustände -----------------------------------------------------------


def _generator_modul() -> ModuleType:
    return importlib.import_module("click_agent.generator")


def _make_gcm() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sandbox_make_gcm_startzustaende", MAKE_GCM)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generator_exports_the_three_start_states_in_fixed_order() -> None:
    assert _generator_modul().STARTZUSTAENDE == ZUSTAENDE


def test_generator_start_states_equal_the_first_states_of_make_gcm() -> None:
    """make_gcm kennt seit Messung C2 weitere Zustände; die Trainingszustände stehen vorne."""
    alte = tuple(_generator_modul().STARTZUSTAENDE)
    assert tuple(_make_gcm().ZUSTAENDE)[: len(alte)] == alte


# --- leere Folge: bisheriges Verhalten byte-gleich ------------------------------------------------


@pytest.mark.parametrize("split", SPLITS)
def test_empty_start_states_give_byte_identical_output(tmp_path: Path, split: Split) -> None:
    ohne = tmp_path / "ohne"
    leer = tmp_path / "leer"
    ids_ohne = _erzeuge(BASIS, ohne, split=split, anzahl=5, seed=7)
    ids_leer = _erzeuge(BASIS, leer, split=split, anzahl=5, seed=7, startzustaende=())
    assert ids_leer == ids_ohne
    assert _snapshot(leer) == _snapshot(ohne)


# --- reihum: launch und werte.jsonl ---------------------------------------------------------------


def test_launch_is_base_launch_plus_state_in_round_robin(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    basis = load_task_file(BASIS)
    out = tmp_path / "out"
    zustaende = ("kasse-offen", "aufgeklappt")
    ids = _erzeuge(aufgabe, out, anzahl=5, seed=2, startzustaende=zustaende)
    assert ids == [f"bb-training-000{i}" for i in range(1, 6)]
    for nummer, task_id in enumerate(ids, start=1):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.launch == (basis.launch[0], task_id, zustaende[(nummer - 1) % 2])


def test_werte_line_records_the_state_of_each_task(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=7, seed=3, startzustaende=ZUSTAENDE)
    zeilen = _werte_zeilen(out)
    assert [z["id"] for z in zeilen] == ids
    for nummer, zeile in enumerate(zeilen, start=1):
        assert set(zeile) == {"id", "split", "auftrag", "werte", "startzustand"}
        assert zeile["split"] == "training"
        assert zeile["startzustand"] == ZUSTAENDE[(nummer - 1) % 3]
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.launch[-1] == zeile["startzustand"]


def test_single_state_is_used_for_every_task(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v", ("fremdes-konto",))
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=4, seed=4, startzustaende=["fremdes-konto"])
    assert [z["startzustand"] for z in _werte_zeilen(out)] == ["fremdes-konto"] * 4


def test_ninety_tasks_with_three_states_give_thirty_each(tmp_path: Path) -> None:
    """Sammlung 2: 90 Aufgaben, 30 je Startzustand (Spezifikation, Abschnitt 8)."""
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=90, seed=90, startzustaende=ZUSTAENDE)
    zustaende = [z["startzustand"] for z in _werte_zeilen(out)]
    assert {z: zustaende.count(z) for z in ZUSTAENDE} == dict.fromkeys(ZUSTAENDE, 30)


@settings(max_examples=15, deadline=None)
@given(
    zustaende=st.lists(st.sampled_from(ZUSTAENDE), min_size=1, max_size=3, unique=True),
    anzahl=st.integers(min_value=1, max_value=8),
    seed=st.integers(min_value=0, max_value=10_000),
)
def test_state_of_task_n_is_list_entry_n_minus_one_modulo_length(
    zustaende: list[str], anzahl: int, seed: int
) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        aufgabe = _vorlage_mit_plaenen(root / "v", zustaende)
        out = root / "out"
        ids = _erzeuge(aufgabe, out, anzahl=anzahl, seed=seed, startzustaende=zustaende)
        erwartet = [zustaende[(n - 1) % len(zustaende)] for n in range(1, anzahl + 1)]
        assert [z["startzustand"] for z in _werte_zeilen(out)] == erwartet
        for task_id, zustand in zip(ids, erwartet, strict=True):
            task = load_task_file(out / "tasks" / f"{task_id}.json")
            assert task.plan is not None
            assert task.plan.file == _plan_datei(zustand)


def test_same_inputs_with_states_give_identical_output(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    _erzeuge(aufgabe, tmp_path / "a", anzahl=6, seed=8, startzustaende=ZUSTAENDE)
    _erzeuge(aufgabe, tmp_path / "b", anzahl=6, seed=8, startzustaende=ZUSTAENDE)
    assert _snapshot(tmp_path / "a") == _snapshot(tmp_path / "b")


# --- Pläne je Zustand ---------------------------------------------------------------------------


def test_each_task_references_the_plan_of_its_state(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    ids = _erzeuge(aufgabe, out, anzahl=6, seed=5, startzustaende=ZUSTAENDE)
    for nummer, task_id in enumerate(ids, start=1):
        zustand = ZUSTAENDE[(nummer - 1) % 3]
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        assert task.plan.file == _plan_datei(zustand)
        assert task.plan.name == _plan_name(zustand)


def test_plan_values_are_the_drawn_values(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=4, seed=6, startzustaende=ZUSTAENDE)
    for zeile in _werte_zeilen(out):
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.plan is not None
        assert dict(task.plan.values) == zeile["werte"]
        assert set(task.plan.values) == {"datum", "beleg", "text", "gegenkonto", "betrag"}


def test_state_plan_files_and_base_plan_are_copied_byte_identical(tmp_path: Path) -> None:
    root = tmp_path / "v"
    aufgabe = _vorlage_mit_plaenen(root)
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=3, seed=1, startzustaende=ZUSTAENDE)
    erwartet = {PLAN_DATEI.name, *(_plan_datei(z) for z in ZUSTAENDE)}
    assert {p.name for p in (out / "plans").iterdir()} == erwartet
    for name in erwartet:
        assert (out / "plans" / name).read_bytes() == (root / "plans" / name).read_bytes()


def test_only_plans_of_requested_states_are_copied(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")  # alle drei Zustandspläne vorhanden
    out = tmp_path / "out"
    _erzeuge(aufgabe, out, anzahl=2, seed=1, startzustaende=["aufgeklappt", "fremdes-konto"])
    assert {p.name for p in (out / "plans").iterdir()} == {
        PLAN_DATEI.name,
        _plan_datei("aufgeklappt"),
        _plan_datei("fremdes-konto"),
    }


def test_generated_task_plan_resolves_from_the_output_folder(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    for task_id in _erzeuge(aufgabe, out, anzahl=3, seed=9, startzustaende=ZUSTAENDE):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        resolved = load_plan(out / "plans" / task.plan.file, task.plan.name, task.plan.values)
        texte = [getattr(step, "text", "") for step in resolved.steps]
        assert task.plan.values["beleg"] in texte


# --- Prüfungen kommen aus Basisplan und Vorlage ---------------------------------------------------


def test_goal_checks_come_from_base_plan_not_from_state_plan(tmp_path: Path) -> None:
    plan_checks = load_plan_file(PLAN_DATEI).plans[BASISPLAN_NAME].checks
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    for task_id in _erzeuge(aufgabe, out, anzahl=6, seed=10, startzustaende=ZUSTAENDE):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        werte = dict(task.plan.values)
        assert isinstance(task.goal, SqliteGoal)
        assert task.goal.path == f"/out/gnucash/{task_id}.gnucash"
        assert [c.query for c in task.goal.checks] == [c.query for c in plan_checks]
        assert [c.equals for c in task.goal.checks] == [fill(c.equals, werte) for c in plan_checks]
        for check in task.goal.checks:
            expected = {"beleg": werte["beleg"]} if ":beleg" in check.query else {}
            assert check.params == expected


def test_forbidden_windows_and_task_settings_come_from_template(tmp_path: Path) -> None:
    basis = load_task_file(BASIS)
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    for task_id in _erzeuge(aufgabe, out, anzahl=3, seed=12, startzustaende=ZUSTAENDE):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.task.forbidden_windows == basis.task.forbidden_windows
        assert task.task.allowed_kinds == basis.task.allowed_kinds
        assert task.task.confirm_rules == basis.task.confirm_rules
        assert task.task.screen == basis.task.screen
        assert task.budget == basis.budget
        assert task.startup_seconds == basis.startup_seconds


# --- Fehler: nichts wird geschrieben --------------------------------------------------------------


@pytest.mark.parametrize("split", NICHT_TRAINING)
def test_states_with_other_split_are_rejected_without_writing(tmp_path: Path, split: Split) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, split=split, anzahl=3, startzustaende=["aufgeklappt"])
    assert list(out.iterdir()) == []


@pytest.mark.parametrize(
    "zustaende",
    [
        ["zugeklappt"],
        ["Aufgeklappt"],
        ["kasse_offen"],
        ["aufgeklappt "],
        [""],
        ["../aufgeklappt"],
        ["aufgeklappt", "unbekannt"],
    ],
)
def test_unknown_state_is_rejected_without_writing(tmp_path: Path, zustaende: list[str]) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=3, startzustaende=zustaende)
    assert _leer_oder_fehlend(out)


@pytest.mark.parametrize(
    "zustaende",
    [["aufgeklappt", "aufgeklappt"], ["kasse-offen", "fremdes-konto", "kasse-offen"]],
)
def test_duplicate_states_are_rejected_without_writing(
    tmp_path: Path, zustaende: list[str]
) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=3, startzustaende=zustaende)
    assert _leer_oder_fehlend(out)


def test_missing_state_plan_file_is_rejected_without_writing(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v", ("aufgeklappt",))  # kasse-offen fehlt
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=4, startzustaende=["aufgeklappt", "kasse-offen"])
    assert _leer_oder_fehlend(out)


def test_missing_state_plan_file_is_rejected_even_if_never_reached(tmp_path: Path) -> None:
    """Auch der Plan eines Zustands, der bei kleiner Anzahl nicht vorkommt, muss vorhanden sein."""
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v", ("aufgeklappt",))
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=1, startzustaende=["aufgeklappt", "fremdes-konto"])
    assert _leer_oder_fehlend(out)


def test_state_plan_file_without_the_plan_is_rejected_without_writing(tmp_path: Path) -> None:
    root = tmp_path / "v"
    aufgabe = _vorlage(root)
    _zustandsplan(root / "plans", "aufgeklappt", schluessel=["anderer_plan"])
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=2, startzustaende=["aufgeklappt"])
    assert _leer_oder_fehlend(out)


def test_state_plan_file_with_only_base_plan_name_is_rejected(tmp_path: Path) -> None:
    """Der Zustandsplan muss unter seinem eigenen Namen stehen, nicht unter dem des Basisplans."""
    root = tmp_path / "v"
    aufgabe = _vorlage(root)
    _zustandsplan(root / "plans", "kasse-offen", schluessel=[BASISPLAN_NAME])
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=2, startzustaende=["kasse-offen"])
    assert _leer_oder_fehlend(out)


def test_state_plan_under_hyphenated_name_is_rejected(tmp_path: Path) -> None:
    """Nur der Unterstrich-Name zählt, `barbuchung-nutzer-kasse-offen` als Schlüssel nicht."""
    root = tmp_path / "v"
    aufgabe = _vorlage(root)
    _zustandsplan(root / "plans", "kasse-offen", schluessel=["barbuchung-nutzer-kasse-offen"])
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=2, startzustaende=["kasse-offen"])
    assert _leer_oder_fehlend(out)


def test_unreadable_state_plan_file_is_rejected_without_writing(tmp_path: Path) -> None:
    root = tmp_path / "v"
    aufgabe = _vorlage(root)
    (root / "plans" / _plan_datei("aufgeklappt")).write_text("plans: [kaputt", encoding="utf-8")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _erzeuge(aufgabe, out, anzahl=2, startzustaende=["aufgeklappt"])
    assert _leer_oder_fehlend(out)


# --- CLI ------------------------------------------------------------------------------------------


def _cli(aufgabe: Path, out: Path, *extra: str, split: str = "training") -> int:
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
        split,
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


def test_cli_passes_start_states_in_given_order(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    code = _cli(aufgabe, out, "--startzustaende", "kasse-offen,aufgeklappt")
    assert code == 0, capsys.readouterr().err
    assert [z["startzustand"] for z in _werte_zeilen(out)] == [
        "kasse-offen",
        "aufgeklappt",
        "kasse-offen",
        "aufgeklappt",
    ]


def test_cli_without_option_is_unchanged(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    assert _cli(aufgabe, out) == 0
    assert all("startzustand" not in z for z in _werte_zeilen(out))
    assert {p.name for p in (out / "plans").iterdir()} == {PLAN_DATEI.name}


@pytest.mark.parametrize(
    "wert", ["zugeklappt", "aufgeklappt,aufgeklappt", "aufgeklappt;kasse-offen", "Kasse-Offen"]
)
def test_cli_invalid_start_states_exit_2_without_writing(tmp_path: Path, wert: str) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    assert _cli(aufgabe, out, "--startzustaende", wert) == 2
    assert _leer_oder_fehlend(out)


@pytest.mark.parametrize("split", NICHT_TRAINING)
def test_cli_start_states_with_other_split_exit_2(tmp_path: Path, split: str) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    assert _cli(aufgabe, out, "--startzustaende", "aufgeklappt", split=split) == 2
    assert _leer_oder_fehlend(out)


def test_cli_missing_state_plan_exits_2_without_writing(tmp_path: Path) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v", ("aufgeklappt",))
    out = tmp_path / "out"
    assert _cli(aufgabe, out, "--startzustaende", "aufgeklappt,kasse-offen") == 2
    assert _leer_oder_fehlend(out)
