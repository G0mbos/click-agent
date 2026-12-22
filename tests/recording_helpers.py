"""Hilfen für die Tests zum Aufzeichnen einer Vorführung (click_agent.recording).

Keine Domänenobjekte auf Modulebene (mutmut-Regel, docs/TEST-STRATEGIE.md), nur Funktionen.
"""

from __future__ import annotations

from click_agent.recording import RawEvent, Step


def key(t: float, keysym: str, *modifiers: str) -> RawEvent:
    return RawEvent(t=t, kind="key", keysym=keysym, modifiers=frozenset(modifiers))


def press(t: float, x: int, y: int, button: int = 1, bild: str | None = None) -> RawEvent:
    return RawEvent(t=t, kind="press", x=x, y=y, button=button, bild=bild)


def keys_at(start: float, *keysyms: str) -> list[RawEvent]:
    """Tasten ohne Modifier im Abstand von 0,1 s ab `start`."""
    return [key(start + 0.1 * i, name) for i, name in enumerate(keysyms)]


def typed(text: str) -> Step:
    return Step(kind="type", text=text)


def keystep(keys: str) -> Step:
    return Step(kind="key", keys=keys)


def click(x: int, y: int, bild: str | None = None) -> Step:
    return Step(kind="click", x=x, y=y, bild=bild)
