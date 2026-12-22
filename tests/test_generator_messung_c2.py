"""Generator-Split `messung-c2`: Startzustände, die nie im Training vorkamen (Auftrag Messung C2
vom 2026-12-21; Mechanik docs/SPEC-GNUCASH.md, Abschnitt 13; Vorbild Split `messung-c`).

Festgelegt:
- `Split` enthält `"messung-c2"`; `STARTZUSTAENDE_C2 = ("bank-offen", "zwei-register",
  "kasse-journal", "teilweise-aufgeklappt")`, reihum nach Aufgabennummer, unabhängig vom Seed.
- IDs `bb-messung-c2-0001` …; Konten ohne zurückgehaltene, Texte aus dem Trainingspool.
- Plan = Basisplan (keine Zustandspläne); `launch` = Basis-launch + ID + Startzustand;
  `werte.jsonl` hat `startzustand`.
- `startzustaende` (nur Split training) lehnt die neuen Zustände ab („Unbekannter Startzustand“),
  auch wenn passende Plandateien vorlägen: sie dürfen nie in Trainingsdaten landen.
- `STARTZUSTAENDE` (alt) bleibt unverändert; zusammen ergeben beide die Liste von make_gcm.
- CLI `trainingsdaten erzeugen --split messung-c2` funktioniert.

`messung-c2` und `STARTZUSTAENDE_C2` werden über `parametrize` bzw. das Modulobjekt angesprochen,
damit die Typprüfung schon vor der Erweiterung sauber bleibt.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import shutil
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any, get_args

import pytest
import yaml

from click_agent import cli
from click_agent.generator import GeneratorError, Split, erzeuge, load_auftraege, load_konten
from click_agent.taskfile import SqliteGoal, load_task_file

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "sandbox" / "tasks"
PLANS = ROOT / "sandbox" / "plans"
BASIS = TASKS / "gnucash-porto-nutzer.json"
PLAN_DATEI = PLANS / "barbuchung-nutzer.yaml"
AUFTRAEGE = PLANS / "vorlagen" / "barbuchung-auftraege.yaml"
KONTEN = PLANS / "vorlagen" / "barbuchung-konten.csv"
MAKE_GCM = ROOT / "sandbox" / "gnucash" / "make_gcm.py"
ALTE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
NEUE = ("bank-offen", "zwei-register", "kasse-journal", "teilweise-aufgeklappt")
C2 = pytest.mark.parametrize("split", ["messung-c2"])

_ERZEUGE: Callable[..., list[str]] = erzeuge  # `startzustaende` ohne Typprüfung durchreichen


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


def _werte_zeilen(out: Path) -> list[dict[str, Any]]:
    lines = (out / "werte.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def _erwarteter_zustand(nummer: int) -> str:
    """Aufgabe 1 → bank-offen, 2 → zwei-register, 3 → kasse-journal, 4 → teilweise-aufgeklappt."""
    return NEUE[(nummer - 1) % len(NEUE)]


def _generator_modul() -> ModuleType:
    return importlib.import_module("click_agent.generator")


def _make_gcm() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sandbox_make_gcm_messung_c2", MAKE_GCM)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- Typ und Konstanten --------------------------------------------------------------------------
def test_split_literal_contains_messung_c2() -> None:
    assert "messung-c2" in get_args(Split.__value__)


def test_split_literal_keeps_all_previous_splits() -> None:
    splits = get_args(Split.__value__)
    for split in ("training", "messung-a", "messung-b", "messung-c", "messung-d"):
        assert split in splits


def test_generator_exports_the_four_c2_states_in_fixed_order() -> None:
    assert _generator_modul().STARTZUSTAENDE_C2 == NEUE


def test_training_start_states_are_unchanged() -> None:
    assert _generator_modul().STARTZUSTAENDE == ALTE


def test_c2_states_are_disjoint_from_training_states() -> None:
    modul = _generator_modul()
    assert set(modul.STARTZUSTAENDE_C2).isdisjoint(modul.STARTZUSTAENDE)


def test_old_and_c2_states_together_equal_the_states_of_make_gcm() -> None:
    modul = _generator_modul()
    assert (*modul.STARTZUSTAENDE, *modul.STARTZUSTAENDE_C2) == tuple(_make_gcm().ZUSTAENDE)


# --- Ergebnis ------------------------------------------------------------------------------------
@C2
def test_messung_c2_ids_follow_the_usual_scheme(tmp_path: Path, split: Split) -> None:
    assert _erzeuge(tmp_path / "out", split, anzahl=3) == [
        "bb-messung-c2-0001",
        "bb-messung-c2-0002",
        "bb-messung-c2-0003",
    ]


@C2
def test_messung_c2_launch_is_base_launch_plus_state_in_round_robin(
    tmp_path: Path, split: Split
) -> None:
    basis = load_task_file(BASIS)
    out = tmp_path / "out"
    ids = _erzeuge(out, split, anzahl=9, seed=2)
    for nummer, task_id in enumerate(ids, start=1):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.launch == (basis.launch[0], task_id, _erwarteter_zustand(nummer))


@C2
def test_messung_c2_fifth_task_starts_again_with_bank_offen(tmp_path: Path, split: Split) -> None:
    out = tmp_path / "out"
    _erzeuge(out, split, anzahl=5, seed=11)
    assert [z["startzustand"] for z in _werte_zeilen(out)] == [*NEUE, "bank-offen"]


@C2
def test_messung_c2_werte_line_records_split_and_state(tmp_path: Path, split: Split) -> None:
    out = tmp_path / "out"
    ids = _erzeuge(out, split, anzahl=6, seed=3)
    zeilen = _werte_zeilen(out)
    assert [z["id"] for z in zeilen] == ids
    for nummer, zeile in enumerate(zeilen, start=1):
        assert set(zeile) == {"id", "split", "auftrag", "werte", "startzustand"}
        assert zeile["split"] == "messung-c2"
        assert zeile["startzustand"] == _erwarteter_zustand(nummer)
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert task.launch[-1] == zeile["startzustand"]


@C2
def test_messung_c2_with_20_tasks_gives_five_per_state(tmp_path: Path, split: Split) -> None:
    out = tmp_path / "out"
    _erzeuge(out, split, anzahl=20, seed=20)
    zaehler = Counter(str(z["startzustand"]) for z in _werte_zeilen(out))
    assert zaehler == dict.fromkeys(NEUE, 5)


@C2
def test_messung_c2_never_uses_a_training_state(tmp_path: Path, split: Split) -> None:
    out = tmp_path / "out"
    _erzeuge(out, split, anzahl=13, seed=13)
    for zeile in _werte_zeilen(out):
        assert zeile["startzustand"] not in ALTE
        task = load_task_file(out / "tasks" / f"{zeile['id']}.json")
        assert not set(task.launch) & set(ALTE)


@C2
def test_messung_c2_state_order_does_not_depend_on_seed(tmp_path: Path, split: Split) -> None:
    for seed in (1, 99, 12345):
        out = tmp_path / f"s{seed}"
        _erzeuge(out, split, anzahl=4, seed=seed)
        assert [z["startzustand"] for z in _werte_zeilen(out)] == list(NEUE)


@C2
def test_messung_c2_states_are_known_to_make_gcm(tmp_path: Path, split: Split) -> None:
    """Jeder launch-Zustand muss von make_gcm (und damit start.sh) verstanden werden."""
    bekannt = set(_make_gcm().ZUSTAENDE)
    out = tmp_path / "out"
    _erzeuge(out, split, anzahl=4, seed=4)
    assert {z["startzustand"] for z in _werte_zeilen(out)} <= bekannt


@C2
def test_messung_c2_uses_training_texts_and_non_held_out_accounts(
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


@C2
def test_messung_c2_uses_the_base_plan_only(tmp_path: Path, split: Split) -> None:
    basis = load_task_file(BASIS)
    assert basis.plan is not None
    out = tmp_path / "out"
    ids = _erzeuge(out, split, anzahl=4, seed=5)
    assert sorted(p.name for p in (out / "plans").iterdir()) == [PLAN_DATEI.name]
    assert (out / "plans" / PLAN_DATEI.name).read_bytes() == PLAN_DATEI.read_bytes()
    for task_id in ids:
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.plan is not None
        assert task.plan.file == basis.plan.file
        assert task.plan.name == basis.plan.name


@C2
def test_messung_c2_keeps_forbidden_windows_and_count_checks(tmp_path: Path, split: Split) -> None:
    basis = load_task_file(BASIS)
    training = _erzeuge(tmp_path / "training", "training", anzahl=1, seed=5)
    referenz = load_task_file(tmp_path / "training" / "tasks" / f"{training[0]}.json")
    out = tmp_path / "out"
    for task_id in _erzeuge(out, split, anzahl=4, seed=5):
        task = load_task_file(out / "tasks" / f"{task_id}.json")
        assert task.task.forbidden_windows == basis.task.forbidden_windows
        assert task.task.allowed_kinds == basis.task.allowed_kinds
        assert isinstance(task.goal, SqliteGoal)
        assert isinstance(referenz.goal, SqliteGoal)
        assert [c.query for c in task.goal.checks] == [c.query for c in referenz.goal.checks]


@C2
def test_messung_c2_same_inputs_give_identical_output(tmp_path: Path, split: Split) -> None:
    _erzeuge(tmp_path / "a", split, anzahl=6, seed=8)
    _erzeuge(tmp_path / "b", split, anzahl=6, seed=8)
    for name in ("werte.jsonl", *(f"tasks/bb-messung-c2-000{i}.json" for i in range(1, 7))):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_messung_c_still_uses_the_training_states(tmp_path: Path) -> None:
    out = tmp_path / "out"
    _erzeuge(out, "messung-c", anzahl=4, seed=1)
    assert [z["startzustand"] for z in _werte_zeilen(out)] == [*ALTE, "aufgeklappt"]


# --- Option startzustaende: neue Zustände nie im Training ----------------------------------------
def _vorlage_mit_plaenen(root: Path) -> Path:
    """Vorlage im tmp-Ordner mit Zustandsplänen auch für die neuen Zustände (mechanische Kopien)."""
    (root / "tasks").mkdir(parents=True)
    (root / "plans").mkdir()
    aufgabe = root / "tasks" / BASIS.name
    shutil.copyfile(BASIS, aufgabe)
    shutil.copyfile(PLAN_DATEI, root / "plans" / PLAN_DATEI.name)
    daten = yaml.safe_load(PLAN_DATEI.read_text(encoding="utf-8"))
    plan = daten["plans"]["barbuchung_nutzer"]
    for zustand in (*ALTE, *NEUE):
        name = f"barbuchung_nutzer_{zustand.replace('-', '_')}"
        text = yaml.safe_dump(
            {"plans": {name: copy.deepcopy(plan)}}, sort_keys=False, allow_unicode=True
        )
        (root / "plans" / f"barbuchung-nutzer-{zustand}.yaml").write_text(text, encoding="utf-8")
    return aufgabe


@pytest.mark.parametrize(
    "zustaende",
    [[z] for z in NEUE] + [["aufgeklappt", "bank-offen"], list(NEUE)],
)
def test_training_option_rejects_c2_states_without_writing(
    tmp_path: Path, zustaende: list[str]
) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError, match="Unbekannter Startzustand"):
        _ERZEUGE(
            aufgabe=aufgabe,
            auftraege=AUFTRAEGE,
            konten=KONTEN,
            split="training",
            anzahl=4,
            seed=1,
            out=out,
            startzustaende=zustaende,
        )
    assert not out.exists() or list(out.iterdir()) == []


@C2
def test_start_state_option_with_split_messung_c2_is_rejected(tmp_path: Path, split: Split) -> None:
    aufgabe = _vorlage_mit_plaenen(tmp_path / "v")
    out = tmp_path / "out"
    with pytest.raises(GeneratorError):
        _ERZEUGE(
            aufgabe=aufgabe,
            auftraege=AUFTRAEGE,
            konten=KONTEN,
            split=split,
            anzahl=4,
            seed=1,
            out=out,
            startzustaende=["aufgeklappt"],
        )
    assert not out.exists() or list(out.iterdir()) == []


# --- CLI -----------------------------------------------------------------------------------------
def _cli(argv: list[str]) -> int:
    try:
        return cli.main(argv)
    except SystemExit as stop:  # argparse beendet bei ungültigen Argumenten mit SystemExit(2)
        return int(stop.code or 0)


def _erzeugen_argv(out: Path, split: str, *extra: str) -> list[str]:
    return [
        "trainingsdaten",
        "erzeugen",
        "--aufgabe",
        str(BASIS),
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
        *extra,
        "--out",
        str(out),
    ]


def test_cli_accepts_split_messung_c2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    code = _cli(_erzeugen_argv(out, "messung-c2"))
    assert code == 0, capsys.readouterr().err
    assert [z["startzustand"] for z in _werte_zeilen(out)] == list(NEUE)
    assert _werte_zeilen(out)[0]["id"] == "bb-messung-c2-0001"


@pytest.mark.parametrize(
    "wert", ["bank-offen", "aufgeklappt,zwei-register", "teilweise-aufgeklappt"]
)
def test_cli_training_with_c2_state_exits_2_without_writing(tmp_path: Path, wert: str) -> None:
    out = tmp_path / "out"
    assert _cli(_erzeugen_argv(out, "training", "--startzustaende", wert)) == 2
    assert not out.exists() or list(out.iterdir()) == []
