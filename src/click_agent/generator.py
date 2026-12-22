"""Generator für Trainingsaufgaben `barbuchung` (Spezifikation: docs/SPEC-TRAININGSDATEN.md, 6/7).

Lädt Aufgabentexte und Konten, erzeugt Zufallswerte und schreibt Aufgaben, Plan und Werte
(alles im Speicher vorbereitet, erst am Ende geschrieben: fail closed).
"""

from __future__ import annotations

import csv
import datetime
import json
import random
import re
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from click_agent.plancreate import query_params
from click_agent.planfile import BRACES, PlanError, fill, load_plan_file
from click_agent.taskfile import (
    SqliteCheck,
    SqliteGoal,
    TaskFile,
    TaskPlan,
    load_task_file,
)
from click_agent.trace import one_line

type Split = Literal["training", "messung-a", "messung-b", "messung-c", "messung-c2", "messung-d"]


class GeneratorError(ValueError):
    """Eingaben für den Generator ungültig oder Ausgabeordner nicht leer."""


class Auftraege(BaseModel):
    """Aufgabentexte mit den Platzhaltern {datum} {beleg} {text} {gegenkonto} {betrag}."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    quelle: Literal["nutzer"]
    training: tuple[str, ...] = Field(min_length=1)
    zurueckgehalten: tuple[str, ...] = Field(min_length=1)


class Konto(BaseModel):
    """Gegenkonto aus der Konten-CSV; `zurueckgehalten` = nur für Messung B."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    text: str
    zurueckgehalten: bool


_PLATZHALTER = frozenset({"datum", "beleg", "text", "gegenkonto", "betrag"})
_CODE = re.compile(r"[0-9]{4}")
_KOPF = ["code", "text", "zurueckgehalten"]
STARTZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")  # reihum bei messung-c
# Nur für messung-c2: nie im Training (Aufnahme und `startzustaende` lehnen sie ab).
STARTZUSTAENDE_C2 = ("bank-offen", "zwei-register", "kasse-journal", "teilweise-aufgeklappt")
_MAX_ANZAHL = 9999  # so viele verschiedene Belegnummern K-0001..K-9999 gibt es


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise GeneratorError(f"Datei nicht lesbar: {path.name} ({type(error).__name__})") from error


def _check_text(text: str, where: str) -> None:
    names = [match.group(1) for match in BRACES.finditer(text)]
    rest = BRACES.sub("", text)
    if "{" in rest or "}" in rest or not _PLATZHALTER.issuperset(names):
        raise GeneratorError(f"{where}: ungültige oder unbekannte Platzhalter in Klammern")
    if set(names) != _PLATZHALTER:
        raise GeneratorError(f"{where}: es fehlen Platzhalter")


def load_auftraege(path: Path) -> Auftraege:
    try:
        raw = yaml.safe_load(_read(path))
    except yaml.YAMLError as error:
        raise GeneratorError(f"Aufträge sind kein gültiges YAML: {path.name}") from error
    try:
        auftraege = Auftraege.model_validate(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise GeneratorError(f"Aufträge ungültig ({path.name}): {problems}") from error
    for gruppe, texte in (
        ("training", auftraege.training),
        ("zurueckgehalten", auftraege.zurueckgehalten),
    ):
        for number, text in enumerate(texte, start=1):
            _check_text(text, f"{gruppe} {number}")
    return auftraege


def _konto(row: list[str], number: int) -> Konto:
    where = f"Konten, Zeile {number}"
    if len(row) != len(_KOPF):
        raise GeneratorError(f"{where}: falsche Spaltenzahl")
    code, text, flag = row
    if _CODE.fullmatch(code) is None or code <= "1000":
        raise GeneratorError(f"{where}: ungültiger Kontocode")
    if not text or any(char in text for char in "{}|"):
        raise GeneratorError(f"{where}: ungültiger Text")
    if flag not in ("ja", "nein"):
        raise GeneratorError(f"{where}: zurueckgehalten muss ja oder nein sein")
    return Konto(code=code, text=text, zurueckgehalten=flag == "ja")


def load_konten(path: Path) -> tuple[Konto, ...]:
    lines = [line for line in _read(path).splitlines() if not line.startswith("#")]
    rows = list(csv.reader(lines, delimiter=";"))
    if not rows or rows[0] != _KOPF:
        raise GeneratorError("Konten: Kopfzeile muss code;text;zurueckgehalten lauten")
    konten = tuple(_konto(row, number) for number, row in enumerate(rows[1:], start=2))
    if len({k.code for k in konten}) != len(konten):
        raise GeneratorError("Konten: doppelter Kontocode")
    if len({k.zurueckgehalten for k in konten}) != 2:
        raise GeneratorError("Konten: beide Gruppen (ja und nein) müssen vorkommen")
    return konten


def erzeuge_werte(rng: random.Random, konten: Sequence[Konto], split: Split) -> dict[str, str]:
    """Ein Wertesatz; Konten mit `zurueckgehalten` nur für `messung-b`, alle anderen Splits ohne."""
    pool = [k for k in konten if k.zurueckgehalten is (split == "messung-b")]
    konto = pool[rng.randrange(len(pool))]
    tag = datetime.date(2026, 1, 1) + datetime.timedelta(days=rng.randrange(365))
    cents = rng.randint(50, 50000)
    return {
        "datum": tag.strftime("%d.%m.%Y"),
        "beleg": f"K-{rng.randint(1, _MAX_ANZAHL):04d}",
        "text": konto.text,
        "gegenkonto": konto.code,
        "betrag": f"{cents // 100},{cents % 100:02d}",
    }


def _base(aufgabe: Path) -> tuple[TaskFile, TaskPlan, str, Path, list[tuple[str, str]]]:
    try:
        base = load_task_file(aufgabe)
    except ValueError as error:
        raise GeneratorError(f"Basisaufgabe ungültig: {error}") from error
    if base.plan is None or not isinstance(base.goal, SqliteGoal):
        raise GeneratorError("Basisaufgabe braucht einen Plan und ein SQLite-Ziel")
    plan_path = aufgabe.parent.parent / "plans" / base.plan.file
    try:
        plan = load_plan_file(plan_path).plans[base.plan.name]
    except (PlanError, KeyError) as error:
        raise GeneratorError("Plan der Basisaufgabe nicht ladbar") from error
    checks = [(c.query, c.equals) for c in plan.checks]
    return base, base.plan, base.goal.path, plan_path, checks


def _zustandsplaene(
    startzustaende: Sequence[str], base_plan: TaskPlan, plans_dir: Path
) -> dict[str, tuple[TaskPlan, bytes]]:
    """Plan je Startzustand laden und prüfen (Datei, Planname); Fehler vor jedem Schreiben."""
    stamm = base_plan.file.removesuffix(".yaml")
    ergebnis: dict[str, tuple[TaskPlan, bytes]] = {}
    for zustand in startzustaende:
        datei = f"{stamm}-{zustand}.yaml"
        name = f"{base_plan.name.replace('-', '_')}_{zustand.replace('-', '_')}"
        pfad = plans_dir / datei
        try:
            raw = pfad.read_bytes()
            load_plan_file(pfad).plans[name]
        except (OSError, PlanError, KeyError) as error:
            raise GeneratorError(f"Plan für Startzustand {zustand} nicht ladbar") from error
        ergebnis[zustand] = (TaskPlan(file=datei, name=name, values={}), raw)
    return ergebnis


def _check_out(out: Path) -> None:
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise GeneratorError("Ausgabeordner existiert und ist nicht leer")


def _task_json(
    base: TaskFile,
    plan_ref: TaskPlan,
    goal_path: str,
    checks: Sequence[tuple[str, str]],
    task_id: str,
    goal_text: str,
    werte: dict[str, str],
    startzustand: str | None,
) -> str:
    task = base.task.model_copy(update={"id": task_id, "goal": goal_text})
    goal = SqliteGoal(
        kind="sqlite",
        path=str(PurePosixPath(goal_path).with_name(f"{task_id}.gnucash")),
        checks=tuple(
            SqliteCheck(query=query, equals=fill(equals, werte), params=query_params(query, werte))
            for query, equals in checks
        ),
    )
    taskfile = base.model_copy(
        update={
            "title": f"Barbuchung {task_id}",
            "task": task,
            "goal": goal,
            "launch": (
                (base.launch[0], task_id)
                if startzustand is None
                else (base.launch[0], task_id, startzustand)
            ),
            "plan": TaskPlan(file=plan_ref.file, name=plan_ref.name, values=werte),
        }
    )
    data = taskfile.model_dump(mode="json")
    data["task"]["allowed_kinds"] = sorted(data["task"]["allowed_kinds"])
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def erzeuge(
    *,
    aufgabe: Path,
    auftraege: Path,
    konten: Path,
    split: Split,
    anzahl: int,
    seed: int,
    out: Path,
    startzustaende: Sequence[str] = (),
    ein_plan: bool = False,
) -> list[str]:
    """Erzeugt `anzahl` Aufgaben des Splits in `out` (leer oder neu); schreibt erst nach Prüfung."""
    if not 1 <= anzahl <= _MAX_ANZAHL:
        raise GeneratorError(f"anzahl muss zwischen 1 und {_MAX_ANZAHL} liegen")
    if ein_plan and not startzustaende:
        raise GeneratorError("ein_plan braucht Startzustände")
    if startzustaende:
        if split != "training":
            raise GeneratorError("Startzustände nur mit split training")
        if any(z not in STARTZUSTAENDE for z in startzustaende):
            raise GeneratorError("Unbekannter Startzustand")
        if len(set(startzustaende)) != len(startzustaende):
            raise GeneratorError("Startzustände doppelt angegeben")
    _check_out(out)
    texte = load_auftraege(auftraege)
    kontenliste = load_konten(konten)
    base, base_plan, goal_path, plan_path, checks = _base(aufgabe)
    plan_bytes = plan_path.read_bytes()
    zustandsplaene = _zustandsplaene(
        () if ein_plan else startzustaende, base_plan, plan_path.parent
    )
    pool = texte.zurueckgehalten if split == "messung-d" else texte.training
    rng = random.Random(seed)  # noqa: S311  (reproduzierbare Testdaten, keine Kryptografie)
    belege: set[str] = set()
    tasks: dict[str, str] = {}
    zeilen: list[str] = []
    for number in range(1, anzahl + 1):
        task_id = f"bb-{split}-{number:04d}"
        werte = erzeuge_werte(rng, kontenliste, split)
        while werte["beleg"] in belege:
            werte = erzeuge_werte(rng, kontenliste, split)
        belege.add(werte["beleg"])
        index = rng.randrange(len(pool))
        if startzustaende:
            zustand: str | None = startzustaende[(number - 1) % len(startzustaende)]
        elif split == "messung-c":
            zustand = STARTZUSTAENDE[(number - 1) % len(STARTZUSTAENDE)]
        elif split == "messung-c2":
            zustand = STARTZUSTAENDE_C2[(number - 1) % len(STARTZUSTAENDE_C2)]
        else:
            zustand = None
        plan_ref = zustandsplaene[zustand][0] if zustand in zustandsplaene else base_plan
        tasks[task_id] = _task_json(
            base, plan_ref, goal_path, checks, task_id, fill(pool[index], werte), werte, zustand
        )
        line: dict[str, object] = {"id": task_id, "split": split, "auftrag": index, "werte": werte}
        if zustand is not None:
            line["startzustand"] = zustand
        zeilen.append(one_line(json.dumps(line, ensure_ascii=False)) + "\n")
    try:
        (out / "tasks").mkdir(parents=True, exist_ok=True)
        (out / "plans").mkdir()
        for task_id, text in tasks.items():
            (out / "tasks" / f"{task_id}.json").write_text(text, encoding="utf-8", newline="\n")
        (out / "plans" / base_plan.file).write_bytes(plan_bytes)
        for plan_ref, raw in zustandsplaene.values():
            (out / "plans" / plan_ref.file).write_bytes(raw)
        (out / "werte.jsonl").write_text("".join(zeilen), encoding="utf-8", newline="\n")
    except OSError as error:
        raise GeneratorError(f"Ausgabe nicht schreibbar ({type(error).__name__})") from error
    return list(tasks)
