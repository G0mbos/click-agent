"""Lokale Normalisierung von Platzhalterwerten (docs/SPEC-ZUORDNEN.md, Abschnitte 4 und 7).

Festgelegt im Auftrag zu Baustein 19:
- `normalize_date(raw)` → TT.MM.JJJJ, nur gültige Kalenderdaten. Akzeptiert „T.M.JJJJ“, „TT.MM.JJJJ“
  und „T. Monatsname JJJJ“ (deutsche Monatsnamen ausgeschrieben, ohne Rücksicht auf
  Groß-/Kleinschreibung, Leerraum flexibel), umgebender Leerraum wird ignoriert. Entscheidung
  des Nutzers (2026-12-13): Abkürzungen („Dez.“, „Dez“), zweistellige Jahre, ISO-Daten und ein
  Datum mitten in einem längeren Satz sind ungültig. Relative Angaben („heute“) sind ungültig.
- `normalize_amount(raw)` → Komma mit genau zwei Nachkommastellen, größer 0. Währung (€, EUR,
  Euro) vor oder nach der Zahl ist erlaubt. Komma oder Punkt als Dezimaltrenner bei höchstens zwei
  Nachkommastellen. Tausenderpunkte nur, wenn eindeutig: „1.234,56“ → „1234,56“. Mehrdeutiges
  wird abgelehnt (fail closed): „1,234.56“, „1.234“, „1,234“ (drei Nachkommastellen oder
  Tausendertrenner? nicht entscheidbar).
- `normalize(placeholder, raw)`: erst `format`, dann `muster` per `re.fullmatch` auf den
  normalisierten Wert; ohne `format` wird nur gestrippt, leer ist ungültig.
- Jeder Fehler ist `ValueFormatError` (ein `ValueError`); die Meldung nennt nie den Wert.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.planfile import Placeholder
from click_agent.values import ValueFormatError, normalize, normalize_amount, normalize_date

MONTHS = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)


def test_value_format_error_is_a_value_error() -> None:
    assert issubclass(ValueFormatError, ValueError)


# --- datum ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("4.12.2026", "04.12.2026"),
        ("04.12.2026", "04.12.2026"),
        ("4.1.2026", "04.01.2026"),
        ("31.12.2026", "31.12.2026"),
        ("3. Dezember 2026", "03.12.2026"),
        ("3. dezember 2026", "03.12.2026"),
        ("1. März 2026", "01.03.2026"),
        ("29.02.2028", "29.02.2028"),  # Schaltjahr
        ("  04.12.2026  ", "04.12.2026"),
        ("\t3. Dezember 2026\n", "03.12.2026"),
        ("03.1.2026", "03.01.2026"),  # gemischt
        ("3.11.2026", "03.11.2026"),
        ("3.  Dezember   2026", "03.12.2026"),  # Leerraum flexibel
        ("3. DEZEMBER 2026", "03.12.2026"),
    ],
)
def test_valid_dates_are_normalized(raw: str, expected: str) -> None:
    assert normalize_date(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "31.02.2026",  # kein Kalenderdatum (Spezifikation, Abschnitt 7)
        "29.02.2026",  # kein Schaltjahr
        "32.01.2026",
        "00.01.2026",
        "04.13.2026",
        "04.00.2026",
        "heute",  # relative Angaben werden nicht aufgelöst (Abschnitt 4)
        "gestern",
        "Heute",
        "",
        "   ",
        "Dezember 2026",  # Tag fehlt
        "4.12.",  # Jahr fehlt
        "31. Februar 2026",
        "3. Brumaire 2026",  # kein deutscher Monatsname
        "abc",
        "4.12.2026 5.12.2026",  # zwei Daten
        "3. Dez. 2026",  # Abkürzungen (Entscheidung des Nutzers)
        "3. Dez 2026",
        "3.11.26",  # zweistelliges Jahr
        "3. Dezember 26",
        "2026-11-03",  # ISO
        "am 3.11.2026 bezahlt",  # Datum in einem Satz
        "Porto am 3. Dezember 2026",
    ],
)
def test_invalid_dates_are_rejected(raw: str) -> None:
    with pytest.raises(ValueFormatError):
        normalize_date(raw)


@given(st.dates(min_value=datetime.date(1900, 1, 1), max_value=datetime.date(2099, 12, 31)))
def test_date_round_trip_without_leading_zeros(day: datetime.date) -> None:
    raw = f"{day.day}.{day.month}.{day.year}"
    assert normalize_date(raw) == day.strftime("%d.%m.%Y")


@given(st.dates(min_value=datetime.date(1900, 1, 1), max_value=datetime.date(2099, 12, 31)))
def test_date_round_trip_with_month_name(day: datetime.date) -> None:
    raw = f"{day.day}. {MONTHS[day.month - 1]} {day.year}"
    assert normalize_date(raw) == day.strftime("%d.%m.%Y")


@given(st.dates(min_value=datetime.date(1900, 1, 1), max_value=datetime.date(2099, 12, 31)))
def test_normalized_date_is_a_fixed_point(day: datetime.date) -> None:
    once = normalize_date(f"{day.day}.{day.month}.{day.year}")
    assert normalize_date(once) == once


def test_date_error_does_not_contain_the_value() -> None:
    with pytest.raises(ValueFormatError) as info:
        normalize_date("31.02.2026")
    assert "31.02.2026" not in str(info.value)


# --- betrag ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("12,30 €", "12,30"),
        ("€ 8,50", "8,50"),
        ("8,50€", "8,50"),
        ("45.90 EUR", "45,90"),
        ("EUR 45,90", "45,90"),
        ("100", "100,00"),
        ("5 Euro", "5,00"),
        ("8,50 Euro", "8,50"),
        ("8,5", "8,50"),
        ("0,01", "0,01"),
        ("1234,56", "1234,56"),
        ("1.234,56", "1234,56"),  # Tausenderpunkt mit Dezimalkomma: eindeutig
        ("  8,50  ", "8,50"),
    ],
)
def test_valid_amounts_are_normalized(raw: str, expected: str) -> None:
    assert normalize_amount(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "0",  # nicht größer 0
        "0,00",
        "0.00 €",
        "-5",
        "-5,00 €",
        "8,50 € und 3,20 €",  # mehrere Zahlen
        "8 9",
        "abc",
        "acht Euro",
        "€",
        "",
        "   ",
        "8,505",  # mehr als zwei Nachkommastellen (fail closed)
        "1,234.56",  # US-Schreibweise: abgelehnt
        "1.234",  # Tausenderpunkt oder drei Nachkommastellen: mehrdeutig
        "1,234",
        "8,50,00",
        "8..50",
        "12a",
    ],
)
def test_invalid_amounts_are_rejected(raw: str) -> None:
    with pytest.raises(ValueFormatError):
        normalize_amount(raw)


cents = st.integers(min_value=1, max_value=10**9)


def _comma(amount: Decimal) -> str:
    return f"{amount:.2f}".replace(".", ",")


@given(cents)
def test_amount_round_trip_with_comma(value: int) -> None:
    amount = Decimal(value).scaleb(-2)
    assert normalize_amount(_comma(amount)) == _comma(amount)


@given(cents, st.sampled_from(["{} €", "€ {}", "{} EUR", "{}€", "{} Euro"]))
def test_amount_round_trip_with_point_and_currency(value: int, pattern: str) -> None:
    amount = Decimal(value).scaleb(-2)
    raw = pattern.format(f"{amount:.2f}")
    assert normalize_amount(raw) == _comma(amount)


@given(st.integers(min_value=1, max_value=10**7))
def test_whole_amounts_get_two_zero_decimals(value: int) -> None:
    assert normalize_amount(str(value)) == f"{value},00"


@given(cents)
def test_normalized_amount_is_a_fixed_point(value: int) -> None:
    once = normalize_amount(f"{Decimal(value).scaleb(-2):.2f} €")
    assert normalize_amount(once) == once


def test_amount_error_does_not_contain_the_value() -> None:
    with pytest.raises(ValueFormatError) as info:
        normalize_amount("-4711,13")
    assert "4711" not in str(info.value)


# --- normalize mit Format und Muster --------------------------------------------------------------


def test_without_format_value_is_stripped() -> None:
    assert normalize(Placeholder(beschreibung="Belegnummer"), "  K-0815 \n") == "K-0815"


@pytest.mark.parametrize("raw", ["", "   ", "\n\t"])
def test_without_format_empty_value_is_rejected(raw: str) -> None:
    with pytest.raises(ValueFormatError):
        normalize(Placeholder(beschreibung="Belegnummer"), raw)


def test_format_datum_is_applied() -> None:
    assert normalize(Placeholder(beschreibung="Datum", format="datum"), "4.12.2026") == "04.12.2026"


def test_format_betrag_is_applied() -> None:
    assert normalize(Placeholder(beschreibung="Betrag", format="betrag"), "€ 8,5") == "8,50"


def test_format_error_is_raised_through_normalize() -> None:
    with pytest.raises(ValueFormatError):
        normalize(Placeholder(beschreibung="Datum", format="datum"), "heute")


def test_muster_is_checked_after_normalization() -> None:
    """Das Muster verlangt zwei Ziffern; der Rohwert „4.12.2026“ passt erst normalisiert."""
    placeholder = Placeholder(
        beschreibung="Datum", format="datum", muster=r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}"
    )
    assert normalize(placeholder, "4.12.2026") == "04.12.2026"


def test_muster_sees_the_amount_without_currency() -> None:
    placeholder = Placeholder(beschreibung="Betrag", format="betrag", muster=r"[0-9]+,[0-9]{2}")
    assert normalize(placeholder, "8,50 €") == "8,50"


def test_muster_must_match_the_whole_value() -> None:
    """„4530 Kfz-Kosten“ enthält vier Ziffern, ist aber keine Kontonummer (fullmatch)."""
    placeholder = Placeholder(beschreibung="Kontonummer", muster=r"[0-9]{4}")
    with pytest.raises(ValueFormatError):
        normalize(placeholder, "4530 Kfz-Kosten")


def test_muster_is_applied_without_format() -> None:
    placeholder = Placeholder(beschreibung="Kontonummer", muster=r"[0-9]{4}")
    assert normalize(placeholder, " 4530 ") == "4530"


def test_muster_mismatch_after_valid_format_is_rejected() -> None:
    placeholder = Placeholder(beschreibung="Betrag", format="betrag", muster=r"[0-9],[0-9]{2}")
    with pytest.raises(ValueFormatError):
        normalize(placeholder, "12,30 €")


def test_muster_error_does_not_contain_the_value() -> None:
    placeholder = Placeholder(beschreibung="Kontonummer", muster=r"[0-9]{4}")
    with pytest.raises(ValueFormatError) as info:
        normalize(placeholder, "GEHEIMKONTO-77")
    assert "GEHEIMKONTO" not in str(info.value)


placeholders = st.sampled_from(
    [
        Placeholder(beschreibung="Datum", format="datum"),
        Placeholder(beschreibung="Betrag", format="betrag"),
        Placeholder(beschreibung="Text"),
    ]
)


@st.composite
def raw_for(draw: st.DrawFn) -> tuple[Placeholder, str]:
    placeholder = draw(placeholders)
    if placeholder.format == "datum":
        day = draw(st.dates(datetime.date(1900, 1, 1), datetime.date(2099, 12, 31)))
        return placeholder, f"{day.day}.{day.month}.{day.year}"
    if placeholder.format == "betrag":
        return placeholder, f"{Decimal(draw(cents)).scaleb(-2):.2f} €"
    word = draw(st.text(alphabet="abcdefghijKLMNOP0123456789-", min_size=1, max_size=30))
    return placeholder, f"  {word} "


@given(raw_for())
def test_normalize_is_idempotent(case: tuple[Placeholder, str]) -> None:
    placeholder, raw = case
    once = normalize(placeholder, raw)
    assert normalize(placeholder, once) == once


# --- Nachtests aus Mutation Testing: genaue Fehlermeldungen (nennen nie den Wert) -----------------

DATE_FORMAT_MESSAGE = "Datum hat kein gültiges Format (erwartet: TT.MM.JJJJ)"
DATE_CALENDAR_MESSAGE = "Datum ist kein gültiges Kalenderdatum"
AMOUNT_FORMAT_MESSAGE = "Betrag hat kein gültiges Format (erwartet: z. B. 12,30)"
AMOUNT_POSITIVE_MESSAGE = "Betrag muss größer 0 sein"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("heute", DATE_FORMAT_MESSAGE),
        ("2026-11-03", DATE_FORMAT_MESSAGE),
        ("31.02.2026", DATE_CALENDAR_MESSAGE),
        ("3. Brumaire 2026", DATE_CALENDAR_MESSAGE),  # unbekannter Monatsname
    ],
)
def test_date_error_message_is_exact(raw: str, message: str) -> None:
    with pytest.raises(ValueFormatError) as info:
        normalize_date(raw)
    assert str(info.value) == message


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("zwölf Euro", AMOUNT_FORMAT_MESSAGE),
        ("12,345", AMOUNT_FORMAT_MESSAGE),
        ("0", AMOUNT_POSITIVE_MESSAGE),
        ("0,00 €", AMOUNT_POSITIVE_MESSAGE),
    ],
)
def test_amount_error_message_is_exact(raw: str, message: str) -> None:
    with pytest.raises(ValueFormatError) as info:
        normalize_amount(raw)
    assert str(info.value) == message


@pytest.mark.parametrize(
    ("placeholder", "raw", "message"),
    [
        (Placeholder(beschreibung="Text"), "   ", "Wert ist leer"),
        (
            Placeholder(beschreibung="Konto", muster=r"[0-9]{4}"),
            "49100",
            "Wert passt nicht zum Muster",
        ),
        (
            Placeholder(beschreibung="Betrag", format="betrag", muster=r"[0-9],[0-9]{2}"),
            "12,30",
            "Wert passt nicht zum Muster",
        ),
        (Placeholder(beschreibung="Datum", format="datum"), "heute", DATE_FORMAT_MESSAGE),
        (Placeholder(beschreibung="Betrag", format="betrag"), "0", AMOUNT_POSITIVE_MESSAGE),
    ],
)
def test_normalize_error_message_is_exact(placeholder: Placeholder, raw: str, message: str) -> None:
    with pytest.raises(ValueFormatError) as info:
        normalize(placeholder, raw)
    assert str(info.value) == message
