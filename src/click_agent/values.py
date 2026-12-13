"""Lokale Normalisierung von Platzhalterwerten (Spezifikation: docs/SPEC-ZUORDNEN.md, Abschnitt 4).

`datum` → TT.MM.JJJJ, `betrag` → Komma mit zwei Nachkommastellen, danach `muster` per
`re.fullmatch`. Fehler sind `ValueFormatError`; die Meldung nennt nie den Wert.
"""

from __future__ import annotations

from click_agent.planfile import Placeholder


class ValueFormatError(ValueError):
    """Wert passt nicht zu Format oder Muster; die Meldung nennt nie den Wert."""


def normalize_date(raw: str) -> str:
    raise NotImplementedError


def normalize_amount(raw: str) -> str:
    raise NotImplementedError


def normalize(placeholder: Placeholder, raw: str) -> str:
    raise NotImplementedError
