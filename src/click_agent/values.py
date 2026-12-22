"""Lokale Normalisierung von Platzhalterwerten (Spezifikation: docs/SPEC-ZUORDNEN.md, Abschnitt 4).

`datum` → TT.MM.JJJJ, `betrag` → Komma mit zwei Nachkommastellen, danach `muster` per
`re.fullmatch`. Fehler sind `ValueFormatError`; die Meldung nennt nie den Wert.
"""

from __future__ import annotations

import datetime
import re
from decimal import Decimal

from click_agent.planfile import Placeholder

_MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "januar",
            "februar",
            "märz",
            "april",
            "mai",
            "juni",
            "juli",
            "august",
            "september",
            "oktober",
            "november",
            "dezember",
        ),
        start=1,
    )
}
_DATE_NUMERIC = re.compile(r"([0-9]{1,2})\.([0-9]{1,2})\.([0-9]{4})")
_DATE_NAMED = re.compile(r"([0-9]{1,2})\.\s*(\S+)\s+([0-9]{4})")
_CURRENCY = r"(?:€|EUR|Euro)"
_AMOUNT = re.compile(
    rf"(?:{_CURRENCY}\s*)?"
    r"([0-9]{1,3}(?:\.[0-9]{3})+,[0-9]{1,2}|[0-9]+(?:[.,][0-9]{1,2})?)"
    rf"(?:\s*{_CURRENCY})?",
    re.IGNORECASE,
)


class ValueFormatError(ValueError):
    """Wert passt nicht zu Format oder Muster; die Meldung nennt nie den Wert."""


def normalize_date(raw: str) -> str:
    text = raw.strip()
    if match := _DATE_NUMERIC.fullmatch(text):
        day, month, year = (int(part) for part in match.groups())
    elif match := _DATE_NAMED.fullmatch(text):
        day, year = int(match.group(1)), int(match.group(3))
        month = _MONTHS.get(match.group(2).casefold(), 0)
    else:
        raise ValueFormatError("Datum hat kein gültiges Format (erwartet: TT.MM.JJJJ)")
    try:
        return datetime.date(year, month, day).strftime("%d.%m.%Y")
    except ValueError:
        raise ValueFormatError("Datum ist kein gültiges Kalenderdatum") from None


def normalize_amount(raw: str) -> str:
    match = _AMOUNT.fullmatch(raw.strip())
    if match is None:
        raise ValueFormatError("Betrag hat kein gültiges Format (erwartet: z. B. 12,30)")
    number = match.group(1).replace(".", "") if "," in match.group(1) else match.group(1)
    amount = Decimal(number.replace(",", "."))
    if amount <= 0:
        raise ValueFormatError("Betrag muss größer 0 sein")
    return f"{amount:.2f}".replace(".", ",")


def normalize(placeholder: Placeholder, raw: str) -> str:
    if placeholder.format == "datum":
        value = normalize_date(raw)
    elif placeholder.format == "betrag":
        value = normalize_amount(raw)
    else:
        value = raw.strip()
        if not value:
            raise ValueFormatError("Wert ist leer")
    if placeholder.muster is not None and re.fullmatch(placeholder.muster, value) is None:
        raise ValueFormatError("Wert passt nicht zum Muster")
    return value
