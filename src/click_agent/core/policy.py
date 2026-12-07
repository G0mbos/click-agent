"""Policy zwischen Modell und Ausführung (Spezifikation: docs/SPEC-LAUFKERN.md, Abschnitt 5)."""

from __future__ import annotations

import unicodedata

from pydantic import BaseModel, ConfigDict

from click_agent.domain.actions import (
    KNOWN_KEYS,
    Click,
    ClickRef,
    Drag,
    ExecutableAction,
    FillRef,
    Key,
    Point,
    Scroll,
    TypeText,
    Wait,
    normalize_element_name,
)
from click_agent.domain.task import (
    ConfirmElement,
    ConfirmKind,
    ConfirmRegion,
    ConfirmRule,
    Region,
    ScreenSize,
    Task,
)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PolicyLimits(_Model):
    max_wait_seconds: float = 10.0
    max_text_length: int = 500
    max_scroll: int = 20
    max_keys: int = 4


class Allow(_Model):
    pass


class Confirm(_Model):
    reason: str


class Deny(_Model):
    reason: str


type PolicyVerdict = Allow | Confirm | Deny


_ALLOWED_CONTROL_CHARS = frozenset("\n\r\t")
_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Zl", "Zp"})


def _points(action: ExecutableAction) -> tuple[Point, ...]:
    """Alle Bildschirmpunkte, die eine Aktion berührt."""
    if isinstance(action, Click | Scroll):
        return (action.point,)
    if isinstance(action, Drag):
        return (action.start, action.end)
    return ()


def _on_screen(point: Point, screen: ScreenSize) -> bool:
    return 0 <= point.x < screen.width and 0 <= point.y < screen.height


def _in_region(point: Point, region: Region) -> bool:
    return (
        region.x <= point.x < region.x + region.width
        and region.y <= point.y < region.y + region.height
    )


def _has_forbidden_control_char(text: str) -> bool:
    return any(
        unicodedata.category(ch) in _FORBIDDEN_CATEGORIES and ch not in _ALLOWED_CONTROL_CHARS
        for ch in text
    )


def _text_of(action: ExecutableAction) -> str | None:
    """Der Text, den eine Aktion eintippt (`TypeText` und `FillRef` mit Text), sonst `None`."""
    if isinstance(action, TypeText):
        return action.text
    if isinstance(action, FillRef) and isinstance(action.value, str):
        return action.value
    return None


def _deny_reason(task: Task, action: ExecutableAction, limits: PolicyLimits) -> str | None:
    """Gibt den Grund für ein Deny zurück oder `None`; die Reihenfolge ist die der Spezifikation."""
    if action.kind not in task.allowed_kinds:
        return f"Die Aktionsart {action.kind.value} ist für diese Aufgabe nicht erlaubt."
    if not all(_on_screen(point, task.screen) for point in _points(action)):
        return "Die Aktion zielt außerhalb des Bildschirms."
    if isinstance(action, Key) and not set(action.keys) <= KNOWN_KEYS:
        return "Die Tastenkombination enthält eine unbekannte Taste."
    text = _text_of(action)
    if text is not None and _has_forbidden_control_char(text):
        return "Der Text enthält ein verbotenes Steuerzeichen."
    return _limit_violation(action, limits)


def _limit_violation(action: ExecutableAction, limits: PolicyLimits) -> str | None:
    """Wertgrenzen (Regel 4)."""
    if isinstance(action, Wait) and action.seconds > limits.max_wait_seconds:
        return "Die Wartezeit ist zu lang."
    text = _text_of(action)
    if text is not None and len(text) > limits.max_text_length:
        return "Der Text ist zu lang."
    if isinstance(action, Scroll) and max(abs(action.dx), abs(action.dy)) > limits.max_scroll:
        return "Die Scroll-Bewegung ist zu groß."
    if isinstance(action, Key) and len(action.keys) > limits.max_keys:
        return "Der Tasten-Akkord hat zu viele Tasten."
    return None


def _pressed_keys(action: Key | TypeText | FillRef) -> frozenset[str]:
    """Tasten, die eine Aktion drückt; Text zählt als Folge einzelner Tastendrücke."""
    if isinstance(action, Key):
        return frozenset(action.keys)
    text = _text_of(action)
    if text is None:
        return frozenset()
    pressed: set[str] = set()
    if "\n" in text or "\r" in text:
        pressed.add("enter")
    if "\t" in text:
        pressed.add("tab")
    return frozenset(pressed)


def _rule_matches(rule: ConfirmRule, action: ExecutableAction) -> bool:
    if isinstance(rule, ConfirmKind):
        return action.kind == rule.kind
    if isinstance(rule, ConfirmRegion):
        return any(_in_region(point, rule.region) for point in _points(action))
    if isinstance(rule, ConfirmElement):
        return (
            isinstance(action, ClickRef | FillRef)
            and action.role == rule.role
            and normalize_element_name(action.name) == rule.name
        )
    # ConfirmKey: nur Key-, TypeText- und FillRef-Aktionen drücken Tasten.
    if not isinstance(action, Key | TypeText | FillRef):
        return False
    if not isinstance(action, Key) and len(rule.keys) != 1:
        return False
    return set(rule.keys) <= _pressed_keys(action)


def check(task: Task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict:
    """Prüft eine Aktion gegen die Aufgabe; die erste zutreffende Regel gewinnt."""
    reason = _deny_reason(task, action, limits)
    if reason is not None:
        return Deny(reason=reason)
    if any(_rule_matches(rule, action) for rule in task.confirm_rules):
        return Confirm(reason="Diese Aktion braucht laut Aufgabe eine Bestätigung.")
    return Allow()
