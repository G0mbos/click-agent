"""Plandatei: Format, Platzhalter und Laden (Spezifikation: docs/SPEC-PLANER.md, Abschnitt 6).

Der Plan wird sicher geladen (`yaml.safe_load`), mit Pydantic validiert und streng auf
Platzhalter geprüft (fail closed). Fehlermeldungen nennen Namen, nie Werte.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from click_agent.domain.actions import Key, TypeText, Wait, normalize_chord

PLACEHOLDER_NAME = r"[a-z_][a-z0-9_]*"
_NAME = re.compile(PLACEHOLDER_NAME)
BRACES = re.compile(r"\{([^{}]*)\}")
PARAMETER = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _ordered(bereich: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bereich
    if x1 > x2 or y1 > y2:
        raise ValueError("bereich: x1 <= x2 und y1 <= y2 erwartet")
    return bereich


Bereich = Annotated[
    tuple[
        Annotated[int, Field(strict=True, ge=0)],
        Annotated[int, Field(strict=True, ge=0)],
        Annotated[int, Field(strict=True, ge=0)],
        Annotated[int, Field(strict=True, ge=0)],
    ],
    AfterValidator(_ordered),
]


class ClickStep(_Model):
    kind: Literal["click"]
    target: str = Field(min_length=1)
    bereich: Bereich | None = None


class DoubleClickStep(_Model):
    kind: Literal["double_click"]
    target: str = Field(min_length=1)
    bereich: Bereich | None = None


class TypeTextStep(_Model):
    kind: Literal["type_text"]
    text: str = Field(min_length=1)


class KeyStep(_Model):
    kind: Literal["key"]
    keys: tuple[str, ...]

    @field_validator("keys")
    @classmethod
    def _valid_chord(cls, keys: tuple[str, ...]) -> tuple[str, ...]:
        normalize_chord(keys)  # wirft ValueError bei ungültigem Akkord
        return keys


class WaitStep(_Model):
    kind: Literal["wait"]
    seconds: float = Field(gt=0, allow_inf_nan=False)


class Placeholder(_Model):
    """Platzhalter mit Beschreibung und optional Format, Muster, Vorgabe (SPEC-ZUORDNEN, 4)."""

    beschreibung: str
    format: Literal["datum", "betrag"] | None = None
    muster: str | None = None
    vorgabe: str | None = None
    # SPEC-PLANER, 16; bei false nicht ausgegeben, damit geschriebene Pläne gleich bleiben.
    angleichen: bool = Field(default=False, exclude_if=lambda angleichen: not angleichen)

    @field_validator("muster")
    @classmethod
    def _muster_compiles(cls, muster: str | None) -> str | None:
        if muster is not None:
            try:
                re.compile(muster)
            except re.error:
                raise ValueError("muster ist kein gültiger regulärer Ausdruck") from None
        return muster

    @field_validator("vorgabe")
    @classmethod
    def _vorgabe_not_empty(cls, vorgabe: str | None) -> str | None:
        if vorgabe is not None and not vorgabe:
            raise ValueError("vorgabe darf nicht leer sein")
        return vorgabe

    @model_validator(mode="after")
    def _angleichen_only_free_text(self) -> Placeholder:
        if self.angleichen and self.format is not None:
            raise ValueError("angleichen ist nur ohne format erlaubt")
        return self


class PlanCheck(_Model):
    """Prüfabfrage eines Plans; Werte nur als gebundene Parameter `:name` (SPEC-ZUORDNEN, 5)."""

    query: str = Field(min_length=1)
    equals: str


type PlanStep = Annotated[
    ClickStep | DoubleClickStep | TypeTextStep | KeyStep | WaitStep,
    Field(discriminator="kind"),
]


def text_is_description(value: object) -> object:
    """Kurzform für Platzhalter: ein reiner Text ist die Beschreibung (SPEC-ZUORDNEN, 4)."""
    if isinstance(value, dict):
        return {
            key: {"beschreibung": item} if isinstance(item, str) else item
            for key, item in value.items()
        }
    return value


class Plan(_Model):
    description: str
    placeholders: dict[str, Placeholder]
    steps: tuple[PlanStep, ...] = Field(min_length=1)
    checks: tuple[PlanCheck, ...] = ()
    quelle: Literal["nutzer"] | None = None
    # SPEC-PLANER, 15; nicht gesetzt nicht ausgegeben, damit geschriebene Pläne gleich bleiben.
    auftrag: str | None = Field(default=None, exclude_if=lambda auftrag: auftrag is None)

    @field_validator("placeholders", mode="before")
    @classmethod
    def _text_is_description(cls, value: object) -> object:
        return text_is_description(value)

    @model_validator(mode="after")
    def _valid_placeholder_names(self) -> Plan:
        if any(_NAME.fullmatch(name) is None for name in self.placeholders):
            msg = "Ungültiger Platzhaltername in placeholders (erlaubt: [a-z_][a-z0-9_]*)."
            raise ValueError(msg)
        declared = set(self.placeholders)
        for number, check in enumerate(self.checks, start=1):
            where = f"checks[{number}]"
            for name in PARAMETER.findall(check.query):
                if _NAME.fullmatch(name) is None or name not in declared:
                    msg = f"{where}: Parameter in query ist kein deklarierter Platzhalter"
                    raise ValueError(msg)
            try:
                template_names(check.equals, declared, f"{where}.equals")
            except PlanError as error:
                raise ValueError(str(error)) from None
        if self.auftrag is not None:
            _valid_auftrag(self.auftrag, declared)
        return self


def _valid_auftrag(auftrag: str, declared: set[str]) -> None:
    """Fester Auftragssatz (SPEC-PLANER, 15): nicht leer, alle und nur deklarierte Platzhalter."""
    if not auftrag.strip():
        raise ValueError("auftrag darf nicht leer sein")
    try:
        template_names(auftrag, declared, "auftrag")
    except PlanError as error:
        raise ValueError(str(error)) from None
    missing = sorted(declared - set(BRACES.findall(auftrag)))
    if missing:
        raise ValueError(f"auftrag: Platzhalter fehlt: {', '.join(missing)}")


class PlanFile(_Model):
    plans: dict[str, Plan]


class GroundStep(_Model):
    """Klick-Schritt, den der Ausführer verortet; `target` ist schon ersetzt."""

    target: str
    count: Literal[1, 2]
    bereich: tuple[int, int, int, int] | None = None


class ResolvedPlan(_Model):
    name: str
    steps: tuple[TypeText | Key | Wait | GroundStep, ...]
    auftrag: str | None = None
    angleichen: tuple[str, ...] = ()


class PlanError(ValueError):
    """Plan nicht ladbar oder Werte passen nicht (fail closed); die Meldung nennt nie Werte."""


def template_names(template: str, declared: set[str], where: str) -> None:
    """Prüft jeden Klammerausdruck; Klammern außerhalb gültiger `{name}` sind ein Fehler."""
    for match in BRACES.finditer(template):
        name = match.group(1)
        if _NAME.fullmatch(name) is None:
            msg = f"{where}: ungültiger Platzhaltername in Klammern (erlaubt: [a-z_][a-z0-9_]*)"
            raise PlanError(msg)
        if name not in declared:
            raise PlanError(f"{where}: Platzhalter {name!r} ist nicht deklariert")
    if "{" in BRACES.sub("", template) or "}" in BRACES.sub("", template):
        raise PlanError(f"{where}: einzelne, doppelte oder verschachtelte geschweifte Klammern")


def fill(template: str, values: Mapping[str, str]) -> str:
    """Genau eine Ersetzung; Werte werden wörtlich eingesetzt."""
    return BRACES.sub(lambda match: values[match.group(1)], template)


def _read_plan_file(path: Path) -> PlanFile:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise PlanError(f"Plandatei nicht lesbar: {path.name} ({type(error).__name__})") from error
    except yaml.YAMLError as error:
        raise PlanError(f"Plandatei ist kein gültiges YAML: {path.name}") from error
    try:
        return PlanFile.model_validate(raw)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
        )
        raise PlanError(f"Plandatei ungültig ({path.name}): {problems}") from error


def load_plan_file(path: Path) -> PlanFile:
    """Lädt die ganze Plandatei (SPEC-ZUORDNEN, 4 und 5); Fehler wie `load_plan`."""
    return _read_plan_file(path)


def load_plan(path: Path, name: str, values: Mapping[str, str]) -> ResolvedPlan:
    plan_file = _read_plan_file(path)
    plan = plan_file.plans.get(name)
    if plan is None:
        raise PlanError(f"Plan {name!r} nicht in {path.name} gefunden")
    declared = set(plan.placeholders)
    missing = sorted(declared - set(values))
    if missing:
        raise PlanError(f"Plan {name}: Wert fehlt für {', '.join(missing)}")
    extra = sorted(set(values) - declared)
    if extra:
        raise PlanError(f"Plan {name}: Wert für nicht deklarierten Platzhalter {', '.join(extra)}")
    empty = sorted(key for key, value in values.items() if not value)
    if empty:
        raise PlanError(f"Plan {name}: leerer Wert für {', '.join(empty)}")
    steps: list[TypeText | Key | Wait | GroundStep] = []
    for number, step in enumerate(plan.steps, start=1):
        where = f"Plan {name}, Schritt {number}"
        match step:
            case TypeTextStep():
                template_names(step.text, declared, where)
                steps.append(TypeText(text=fill(step.text, values)))
            case KeyStep():
                steps.append(Key(keys=step.keys))
            case WaitStep():
                steps.append(Wait(seconds=step.seconds))
            case ClickStep() | DoubleClickStep():
                template_names(step.target, declared, where)
                count: Literal[1, 2] = 1 if isinstance(step, ClickStep) else 2
                steps.append(
                    GroundStep(target=fill(step.target, values), count=count, bereich=step.bereich)
                )
    auftrag = None if plan.auftrag is None else fill(plan.auftrag, values)
    angleichen = tuple(values[key] for key, item in plan.placeholders.items() if item.angleichen)
    return ResolvedPlan(name=name, steps=tuple(steps), auftrag=auftrag, angleichen=angleichen)
