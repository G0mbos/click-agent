"""Plan aus einer korrigierten Vorführung (`schritte.txt`) erzeugen (Baustein 20).

Spezifikation: docs/SPEC-TRAININGSDATEN.md. Die Schritte stammen vom Nutzer, darum trägt
der Plan `quelle: nutzer`. Fehlermeldungen nennen Zeilennummer bzw. „Schritt N“, nie
Inhalte aus Text-Schritten (könnten echte Werte sein).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from click_agent.plancreate import NAME_PATTERN
from click_agent.planfile import (
    BRACES,
    PARAMETER,
    ClickStep,
    DoubleClickStep,
    KeyStep,
    Placeholder,
    Plan,
    PlanCheck,
    PlanError,
    PlanStep,
    TypeTextStep,
    WaitStep,
    load_plan_file,
    template_names,
    text_is_description,
)

_PLAN_NAME = re.compile(NAME_PATTERN)
_HEADER = re.compile(r"(\d{1,9})\. Aktion:(.*)")
_ZIEL = re.compile(r"\s+Ziel:(.*)")
_ACTION = re.compile(r"\s+Action:.*")
_BILD = re.compile(r"\s*\u2013\s*Bild\s+\S+\s*$")
_MARKER = re.compile(r"\[GUI-Owl\]")
_COORDS = re.compile(r"\(x=\d+,\s*y=\d+\)")
_HINT = "BITTE SELBST BENENNEN"
_UNSUPPORTED = ("Rechtsklick", "Scrollen")
_SECONDS = re.compile(r"[0-9]+(?:[.,][0-9]+)?", re.ASCII)
MAX_WAIT_SECONDS = 30.0


class SchritteError(ValueError):
    """`schritte.txt` oder Vorlage ungültig; die Meldung nennt nie Inhalte aus Text-Schritten."""


class PlanSpeicherError(ValueError):
    """Plan nicht gespeichert: ungültiger Name, existiert bereits oder Plandatei unlesbar."""


class PlanVorlage(BaseModel):
    """Beschreibung, Platzhalter und Prüfungen für einen aufgezeichneten Plan (ohne Schritte)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    description: str
    placeholders: dict[str, Placeholder]
    checks: tuple[PlanCheck, ...] = ()

    @field_validator("placeholders", mode="before")
    @classmethod
    def _text_is_description(cls, value: object) -> object:
        return text_is_description(value)


_NEL_LIKE = re.compile("[\x85\u2028\u2029]")


class _PlanDumper(yaml.SafeDumper):
    """SafeDumper, der NEL, LS und PS immer escaped (PyYAML liest rohes NEL als Zeilenumbruch)."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = '"' if _NEL_LIKE.search(value) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_PlanDumper.add_representer(str, _represent_str)


def _clean_target(raw: str) -> str:
    text = _COORDS.sub(" ", _MARKER.sub(" ", _BILD.sub("", raw)))
    return " ".join(text.split())


def _make_step(number: int, kind: str, raw: str) -> PlanStep:
    where = f"Schritt {number}"
    if kind in _UNSUPPORTED:
        raise SchritteError(f"{where}: Aktion {kind} nicht unterstützt")
    if kind in ("Klick", "Doppelklick"):
        target = _clean_target(raw)
        if not target or _HINT in target:
            raise SchritteError(f"{where}: Ziel nicht benannt")
        if kind == "Klick":
            return ClickStep(kind="click", target=target)
        return DoubleClickStep(kind="double_click", target=target)
    if kind == "Text":
        try:
            text = json.loads(raw.strip())
        except (ValueError, RecursionError):
            raise SchritteError(f"{where}: Text ist kein gültiger JSON-String") from None
        if not isinstance(text, str) or not text:
            raise SchritteError(f"{where}: Text muss ein nicht leerer JSON-String sein")
        return TypeTextStep(kind="type_text", text=text)
    if kind == "Taste":
        try:
            return KeyStep(kind="key", keys=tuple(raw.strip().split("+")))
        except ValidationError:
            raise SchritteError(f"{where}: ungültige Taste oder Tastenkombination") from None
    if kind == "Warten":
        value = raw.strip()
        if not _SECONDS.fullmatch(value):
            raise SchritteError(f"{where}: Wartezeit ungültig")
        seconds = float(value.replace(",", "."))
        if not 0 < seconds <= MAX_WAIT_SECONDS:
            raise SchritteError(f"{where}: Wartezeit ungültig")
        return WaitStep(kind="wait", seconds=seconds)
    raise SchritteError(f"{where}: Aktion unbekannt")


def parse_schritte(text: str) -> tuple[PlanStep, ...]:
    """Wandelt eine korrigierte `schritte.txt` mechanisch in Planschritte um."""
    steps: list[PlanStep] = []
    expect = "aktion"  # danach "ziel", "action"
    kind = raw_target = ""
    for line_number, line in enumerate(text.split("\n"), start=1):
        line = line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        where = f"Zeile {line_number}"
        number = len(steps) + 1
        if expect == "aktion":
            header = _HEADER.fullmatch(line)
            if header is None:
                raise SchritteError(f"{where}: Zeile „N. Aktion: …“ erwartet")
            if int(header.group(1)) != number:
                raise SchritteError(f"{where}: Schritt {header.group(1)}, erwartet {number}")
            kind = header.group(2).strip()
            expect = "ziel"
        elif expect == "ziel":
            ziel = _ZIEL.fullmatch(line)
            if ziel is None:
                raise SchritteError(f"{where}: Schritt {number}: Zeile „Ziel: …“ erwartet")
            raw_target = ziel.group(1)
            expect = "action"
        else:
            if _ACTION.fullmatch(line) is None:
                raise SchritteError(f"{where}: Schritt {number}: Zeile „Action:“ erwartet")
            steps.append(_make_step(number, kind, raw_target))
            expect = "aktion"
    if expect != "aktion":
        raise SchritteError(f"Schritt {len(steps) + 1}: unvollständig am Dateiende")
    if not steps:
        raise SchritteError("Keine Schritte gefunden")
    return tuple(steps)


def load_vorlage(path: Path) -> PlanVorlage:
    """Liest die Vorlage (YAML); Fehler nennen nie den Rohinhalt."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SchritteError(f"Vorlage nicht lesbar: {path.name}") from None
    except yaml.YAMLError:
        raise SchritteError(f"Vorlage ist kein gültiges YAML: {path.name}") from None
    try:
        return PlanVorlage.model_validate(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise SchritteError(f"Vorlage ungültig ({path.name}): {problems}") from None


def build_plan(steps: Sequence[PlanStep], vorlage: PlanVorlage) -> Plan:
    """Verbindet Schritte und Vorlage; jeder Platzhalter muss deklariert und benutzt sein."""
    declared = set(vorlage.placeholders)
    used: set[str] = set()
    for number, step in enumerate(steps, start=1):
        template = step.text if isinstance(step, TypeTextStep) else None
        if isinstance(step, ClickStep | DoubleClickStep):
            template = step.target
        if template is None:
            continue
        try:
            template_names(template, declared, f"Schritt {number}")
        except PlanError as error:
            raise SchritteError(str(error)) from None
        used.update(BRACES.findall(template))
    for check in vorlage.checks:
        used.update(PARAMETER.findall(check.query))
        used.update(BRACES.findall(check.equals))
    unused = sorted(declared - used)
    if unused:
        raise SchritteError(f"Platzhalter nirgends verwendet: {', '.join(unused)}")
    try:
        return Plan(
            description=vorlage.description,
            placeholders=vorlage.placeholders,
            steps=tuple(steps),
            checks=vorlage.checks,
            quelle="nutzer",
        )
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise SchritteError(f"Plan ungültig: {problems}") from None


def save_recorded_plan(name: str, plan: Plan, plans_dir: Path) -> Path:
    """Speichert den Plan als neue Datei, ohne etwas zu überschreiben (fail closed)."""
    if _PLAN_NAME.fullmatch(name) is None:
        raise PlanSpeicherError("Ungültiger Plan-Name")
    path = plans_dir / f"{name.replace('_', '-')}.yaml"
    if path.exists():
        raise PlanSpeicherError("Plan existiert bereits")
    if plans_dir.is_dir():
        for other in sorted(plans_dir.glob("*.yaml")):
            try:
                taken = name in load_plan_file(other).plans
            except PlanError:
                raise PlanSpeicherError("Plandatei nicht lesbar") from None
            if taken:
                raise PlanSpeicherError("Plan existiert bereits")
    yaml_text = yaml.dump(
        {"plans": {name: plan.model_dump(mode="json", exclude_none=True)}},
        Dumper=_PlanDumper,
        allow_unicode=True,
        sort_keys=False,
    )
    plans_dir.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(yaml_text)
    except FileExistsError:  # pragma: no cover  (Wettlauf zwischen Prüfung und Anlegen)
        raise PlanSpeicherError("Plan existiert bereits") from None
    return path
