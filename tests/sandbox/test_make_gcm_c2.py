"""Neue Startzustände für Messung C2 in `sandbox/gnucash/make_gcm.py` (docs/SPEC-GNUCASH.md,
Abschnitt 13; Auftrag Messung C2 vom 2026-12-21).

Festgelegt:
- `ZUSTAENDE` = alte drei (aufgeklappt, kasse-offen, fremdes-konto), dann `bank-offen`,
  `zwei-register`, `kasse-journal`, `teilweise-aufgeklappt`.
- `bank-offen`: wie `kasse-offen`, Register von „1200 Bankkonto“ (Ledger, DoubleLineMode=false).
- `kasse-journal`: wie `kasse-offen`, aber `RegisterStyle=Journal`.
- `zwei-register`: Konten (zugeklappt) + Register „1000 Kasse“ + Register „4910 Porto“,
  `PageCount=3`, `FirstPage=1`, `PageOrder=3;2;1;` (aktiv: Porto).
- `teilweise-aufgeklappt`: nur Seite Konten, offen sind genau die Konten der obersten Ebene
  (voller Name ohne „:“), sortiert.
- Fehlendes oder doppeltes benötigtes Konto → `GcmError`.
- Regression: Ausgabe der alten drei Zustände für die Test-Datenbank byte-identisch zum Stand vor
  der Erweiterung (goldene Texte unten, aufgenommen am 2026-12-21 mit dem damaligen Skript).

Das Skript wird wie in `test_make_gcm.py` per `importlib` geladen (kein Paket, System-Python).
"""

from __future__ import annotations

import configparser
import functools
import importlib.util
import random
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

SCRIPT = Path(__file__).resolve().parents[2] / "sandbox" / "gnucash" / "make_gcm.py"
ALTE = ("aufgeklappt", "kasse-offen", "fremdes-konto")
NEUE = ("bank-offen", "zwei-register", "kasse-journal", "teilweise-aufgeklappt")

BOOK_GUID = "b00c0000000000000000000000000001"
ROOT = "a0000000000000000000000000000000"
TEMPLATE_ROOT = "a00000000000000000000000000000ff"
AKTIVA = "a0000000000000000000000000000001"
FINANZ = "a0000000000000000000000000000002"
KASSE = "a0000000000000000000000000000003"
AUFWAND = "a0000000000000000000000000000004"
VERSCHIEDENE = "a0000000000000000000000000000005"
PORTO = "a0000000000000000000000000000006"
ERLOESE = "a0000000000000000000000000000007"
BANK = "a0000000000000000000000000000008"

KASSE_VOLL = "Aktiva:Finanzkonten 1:1000 Kasse"
BANK_VOLL = "Aktiva:Finanzkonten 1:1200 Bankkonto"
PORTO_VOLL = "Aufwendungen 2/4:verschiedene Kosten:4910 Porto"

# (guid, name, account_type, parent_guid)
type Row = tuple[str, str, str, str | None]

KONTEN_ALT: tuple[Row, ...] = (
    (ROOT, "Root Account", "ROOT", None),
    (TEMPLATE_ROOT, "Template Root", "ROOT", None),
    (AKTIVA, "Aktiva", "ASSET", ROOT),
    (FINANZ, "Finanzkonten 1", "ASSET", AKTIVA),
    (KASSE, "1000 Kasse", "CASH", FINANZ),
    (AUFWAND, "Aufwendungen 2/4", "EXPENSE", ROOT),
    (VERSCHIEDENE, "verschiedene Kosten", "EXPENSE", AUFWAND),
    (PORTO, "4910 Porto", "EXPENSE", VERSCHIEDENE),
    (ERLOESE, "Erlöse", "INCOME", ROOT),
)
KONTEN: tuple[Row, ...] = (*KONTEN_ALT, (BANK, "1200 Bankkonto", "BANK", FINANZ))
OBERSTE_EBENE = sorted(["Aktiva", "Aufwendungen 2/4", "Erlöse"])

# Ausgabe der alten Zustände für KONTEN_ALT vor der Erweiterung (Regression, byte-genau).
GOLDEN: dict[str, str] = {
    "aufgeklappt": (
        "[Top]\nBookGuid=b00c0000000000000000000000000001\nWindowCount=1\n\n"
        "[Window 1]\nPageCount=1\nFirstPage=1\nPageOrder=1;\n\n"
        "[Page 1]\nPageType=GncPluginPageAccountTree\nPageName=Konten\nNumberOfOpenAccounts=7\n"
        "OpenAccount1=Aktiva\nOpenAccount2=Aktiva:Finanzkonten 1\n"
        "OpenAccount3=Aktiva:Finanzkonten 1:1000 Kasse\nOpenAccount4=Aufwendungen 2/4\n"
        "OpenAccount5=Aufwendungen 2/4:verschiedene Kosten\n"
        "OpenAccount6=Aufwendungen 2/4:verschiedene Kosten:4910 Porto\nOpenAccount7=Erlöse\n"
    ),
    "kasse-offen": (
        "[Top]\nBookGuid=b00c0000000000000000000000000001\nWindowCount=1\n\n"
        "[Window 1]\nPageCount=2\nFirstPage=1\nPageOrder=2;1;\n\n"
        "[Page 1]\nPageType=GncPluginPageAccountTree\nPageName=Konten\nNumberOfOpenAccounts=0\n\n"
        "[Page 2]\nPageType=GncPluginPageRegister\nPageName=1000 Kasse\nRegisterType=Account\n"
        "AccountGuid=a0000000000000000000000000000003\n"
        "AccountName=Aktiva:Finanzkonten 1:1000 Kasse\nRegisterStyle=Ledger\n"
        "DoubleLineMode=false\n"
    ),
    "fremdes-konto": (
        "[Top]\nBookGuid=b00c0000000000000000000000000001\nWindowCount=1\n\n"
        "[Window 1]\nPageCount=2\nFirstPage=1\nPageOrder=2;1;\n\n"
        "[Page 1]\nPageType=GncPluginPageAccountTree\nPageName=Konten\nNumberOfOpenAccounts=0\n\n"
        "[Page 2]\nPageType=GncPluginPageRegister\nPageName=4910 Porto\nRegisterType=Account\n"
        "AccountGuid=a0000000000000000000000000000006\n"
        "AccountName=Aufwendungen 2/4:verschiedene Kosten:4910 Porto\nRegisterStyle=Ledger\n"
        "DoubleLineMode=false\n"
    ),
}


# --- Hilfen --------------------------------------------------------------------------------------
@functools.cache
def _modul() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sandbox_make_gcm_c2", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _build(db: Path, zustand: str) -> str:
    text = _modul().build_gcm(db, zustand)
    assert isinstance(text, str)
    return text


def _main(argv: Sequence[str]) -> int:
    code = _modul().main(list(argv))
    assert isinstance(code, int)
    return code


def _gcm_error() -> type[Exception]:
    error = _modul().GcmError
    assert isinstance(error, type)
    assert issubclass(error, Exception)
    return error


def _make_db(path: Path, rows: Sequence[Row] = KONTEN) -> Path:
    """GnuCash-ähnliche SQLite-Datei mit den nötigen Spalten von `books` und `accounts`."""
    con = sqlite3.connect(path)
    try:
        con.execute(
            "CREATE TABLE books (guid TEXT PRIMARY KEY NOT NULL, root_account_guid TEXT NOT NULL,"
            " root_template_guid TEXT NOT NULL)"
        )
        con.execute(
            "CREATE TABLE accounts (guid TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL,"
            " account_type TEXT NOT NULL, commodity_guid TEXT, commodity_scu INTEGER NOT NULL"
            " DEFAULT 100, non_std_scu INTEGER NOT NULL DEFAULT 0, parent_guid TEXT, code TEXT,"
            " description TEXT, hidden INTEGER DEFAULT 0, placeholder INTEGER DEFAULT 0)"
        )
        con.execute(
            "INSERT INTO books (guid, root_account_guid, root_template_guid) VALUES (?, ?, ?)",
            (BOOK_GUID, ROOT, TEMPLATE_ROOT),
        )
        con.executemany(
            "INSERT INTO accounts (guid, name, account_type, parent_guid) VALUES (?, ?, ?, ?)",
            list(rows),
        )
        con.commit()
    finally:
        con.close()
    return path


@dataclass(frozen=True)
class Gcm:
    text: str
    parser: configparser.ConfigParser

    def section(self, name: str) -> dict[str, str]:
        assert self.parser.has_section(name), name
        return dict(self.parser[name])


def _parse(text: str) -> Gcm:
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str  # type: ignore[assignment,method-assign]  # Schlüssel case-sensitiv
    parser.read_string(text)
    return Gcm(text=text, parser=parser)


def _gcm(tmp_path: Path, zustand: str, rows: Sequence[Row] = KONTEN) -> Gcm:
    return _parse(_build(_make_db(tmp_path / "buch.gnucash", rows), zustand))


def _open_accounts(page: dict[str, str]) -> list[str]:
    anzahl = int(page["NumberOfOpenAccounts"])
    assert f"OpenAccount{anzahl + 1}" not in page
    return [page[f"OpenAccount{i}"] for i in range(1, anzahl + 1)]


def _ohne(*guids: str) -> tuple[Row, ...]:
    return tuple(r for r in KONTEN if r[0] not in guids)


def _register(
    page: dict[str, str], *, guid: str, kurz: str, voll: str, stil: str = "Ledger"
) -> None:
    assert page["PageType"] == "GncPluginPageRegister"
    assert page["PageName"] == kurz
    assert page["RegisterType"] == "Account"
    assert page["AccountGuid"] == guid
    assert page["AccountName"] == voll
    assert page["RegisterStyle"] == stil
    assert page["DoubleLineMode"] == "false"


def _account_tree_collapsed(page: dict[str, str]) -> None:
    assert page["PageType"] == "GncPluginPageAccountTree"
    assert page["PageName"] == "Konten"
    assert page["NumberOfOpenAccounts"] == "0"
    assert "OpenAccount1" not in page


# --- Schnittstelle -------------------------------------------------------------------------------
def test_zustaende_are_the_old_three_followed_by_the_four_c2_states() -> None:
    assert tuple(_modul().ZUSTAENDE) == (*ALTE, *NEUE)


# --- Regression: alte Zustände byte-identisch ----------------------------------------------------
@pytest.mark.parametrize("zustand", ALTE)
def test_old_states_output_is_byte_identical_to_before(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash", KONTEN_ALT)
    assert _build(db, zustand) == GOLDEN[zustand]


@pytest.mark.parametrize("zustand", ["kasse-offen", "fremdes-konto"])
def test_old_register_states_ignore_the_additional_bank_account(
    tmp_path: Path, zustand: str
) -> None:
    alt = _make_db(tmp_path / "alt.gnucash", KONTEN_ALT)
    neu = _make_db(tmp_path / "neu.gnucash", KONTEN)
    assert _build(neu, zustand) == _build(alt, zustand)


# --- Gemeinsamer Aufbau der neuen Zustände -------------------------------------------------------
@pytest.mark.parametrize("zustand", NEUE)
def test_new_state_has_top_section_and_account_tree_first(tmp_path: Path, zustand: str) -> None:
    gcm = _gcm(tmp_path, zustand)
    top = gcm.section("Top")
    assert top["BookGuid"] == BOOK_GUID
    assert top["WindowCount"] == "1"
    page = gcm.section("Page 1")
    assert page["PageType"] == "GncPluginPageAccountTree"
    assert page["PageName"] == "Konten"
    assert gcm.section("Window 1")["FirstPage"] == "1"


@pytest.mark.parametrize("zustand", NEUE)
def test_new_state_output_is_keyfile_compatible(tmp_path: Path, zustand: str) -> None:
    text = _build(_make_db(tmp_path / "buch.gnucash"), zustand)
    assert "\r" not in text
    assert text.endswith("\n")
    for line in text.splitlines():
        if line.strip():
            assert not line.endswith(" "), line
            assert line.startswith("[") or ("=" in line and " =" not in line), line


@pytest.mark.parametrize("zustand", NEUE)
def test_new_state_is_deterministic_and_independent_of_row_order(
    tmp_path: Path, zustand: str
) -> None:
    vorwaerts = _make_db(tmp_path / "a.gnucash", KONTEN)
    rueckwaerts = _make_db(tmp_path / "b.gnucash", tuple(reversed(KONTEN)))
    assert _build(vorwaerts, zustand) == _build(vorwaerts, zustand)
    assert _build(vorwaerts, zustand) == _build(rueckwaerts, zustand)


@pytest.mark.parametrize("zustand", NEUE)
def test_new_state_leaves_database_unchanged(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    vorher = db.read_bytes()
    _build(db, zustand)
    assert db.read_bytes() == vorher
    assert sorted(p.name for p in tmp_path.iterdir()) == ["buch.gnucash"]


# --- bank-offen ----------------------------------------------------------------------------------
def test_bank_offen_has_active_register_of_the_bank_account(tmp_path: Path) -> None:
    gcm = _gcm(tmp_path, "bank-offen")
    assert set(gcm.parser.sections()) == {"Top", "Window 1", "Page 1", "Page 2"}
    window = gcm.section("Window 1")
    assert window["PageCount"] == "2"
    assert window["FirstPage"] == "1"
    assert window["PageOrder"] == "2;1;"
    _account_tree_collapsed(gcm.section("Page 1"))
    _register(gcm.section("Page 2"), guid=BANK, kurz="1200 Bankkonto", voll=BANK_VOLL)


def test_bank_offen_is_kasse_offen_with_the_bank_register(tmp_path: Path) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    kasse = _build(db, "kasse-offen")
    erwartet = (
        kasse.replace("PageName=1000 Kasse", "PageName=1200 Bankkonto")
        .replace(f"AccountGuid={KASSE}", f"AccountGuid={BANK}")
        .replace(f"AccountName={KASSE_VOLL}", f"AccountName={BANK_VOLL}")
    )
    assert _build(db, "bank-offen") == erwartet


def test_bank_offen_does_not_need_kasse_or_porto(tmp_path: Path) -> None:
    page = _gcm(tmp_path, "bank-offen", _ohne(KASSE, PORTO)).section("Page 2")
    assert page["AccountGuid"] == BANK


# --- kasse-journal -------------------------------------------------------------------------------
def test_kasse_journal_has_kasse_register_in_journal_style(tmp_path: Path) -> None:
    gcm = _gcm(tmp_path, "kasse-journal")
    assert set(gcm.parser.sections()) == {"Top", "Window 1", "Page 1", "Page 2"}
    window = gcm.section("Window 1")
    assert window["PageCount"] == "2"
    assert window["PageOrder"] == "2;1;"
    _account_tree_collapsed(gcm.section("Page 1"))
    _register(gcm.section("Page 2"), guid=KASSE, kurz="1000 Kasse", voll=KASSE_VOLL, stil="Journal")


def test_kasse_journal_differs_from_kasse_offen_only_in_register_style(tmp_path: Path) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    kasse = _build(db, "kasse-offen")
    assert kasse.count("RegisterStyle=Ledger") == 1
    assert _build(db, "kasse-journal") == kasse.replace(
        "RegisterStyle=Ledger", "RegisterStyle=Journal"
    )


def test_kasse_journal_does_not_need_bank_or_porto(tmp_path: Path) -> None:
    page = _gcm(tmp_path, "kasse-journal", _ohne(BANK, PORTO)).section("Page 2")
    assert page["AccountGuid"] == KASSE


# --- zwei-register -------------------------------------------------------------------------------
def test_zwei_register_has_three_pages_with_porto_active(tmp_path: Path) -> None:
    gcm = _gcm(tmp_path, "zwei-register")
    assert set(gcm.parser.sections()) == {"Top", "Window 1", "Page 1", "Page 2", "Page 3"}
    window = gcm.section("Window 1")
    assert window["PageCount"] == "3"
    assert window["FirstPage"] == "1"
    assert window["PageOrder"] == "3;2;1;"
    _account_tree_collapsed(gcm.section("Page 1"))
    _register(gcm.section("Page 2"), guid=KASSE, kurz="1000 Kasse", voll=KASSE_VOLL)
    _register(gcm.section("Page 3"), guid=PORTO, kurz="4910 Porto", voll=PORTO_VOLL)


def test_zwei_register_does_not_need_bank(tmp_path: Path) -> None:
    gcm = _gcm(tmp_path, "zwei-register", _ohne(BANK))
    assert gcm.section("Page 3")["AccountGuid"] == PORTO


# --- teilweise-aufgeklappt -----------------------------------------------------------------------
def test_teilweise_aufgeklappt_has_only_the_account_tree_page(tmp_path: Path) -> None:
    gcm = _gcm(tmp_path, "teilweise-aufgeklappt")
    assert set(gcm.parser.sections()) == {"Top", "Window 1", "Page 1"}
    window = gcm.section("Window 1")
    assert window["PageCount"] == "1"
    assert window["FirstPage"] == "1"
    assert window["PageOrder"] == "1;"


def test_teilweise_aufgeklappt_opens_exactly_the_top_level_accounts_sorted(
    tmp_path: Path,
) -> None:
    page = _gcm(tmp_path, "teilweise-aufgeklappt").section("Page 1")
    assert page["NumberOfOpenAccounts"] == str(len(OBERSTE_EBENE))
    assert _open_accounts(page) == OBERSTE_EBENE


def test_teilweise_aufgeklappt_excludes_root_and_template_root(tmp_path: Path) -> None:
    offen = _open_accounts(_gcm(tmp_path, "teilweise-aufgeklappt").section("Page 1"))
    assert "Root Account" not in offen
    assert "Template Root" not in offen


def test_teilweise_aufgeklappt_differs_from_aufgeklappt(tmp_path: Path) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    voll = _open_accounts(_parse(_build(db, "aufgeklappt")).section("Page 1"))
    teil = _open_accounts(_parse(_build(db, "teilweise-aufgeklappt")).section("Page 1"))
    assert set(teil) < set(voll)
    assert teil == [n for n in voll if ":" not in n]


def test_teilweise_aufgeklappt_does_not_need_kasse_porto_or_bank(tmp_path: Path) -> None:
    page = _gcm(tmp_path, "teilweise-aufgeklappt", _ohne(KASSE, PORTO, BANK)).section("Page 1")
    assert _open_accounts(page) == OBERSTE_EBENE


_NAME = (
    st.text(alphabet="abcxyzABCäöüß0123456789/- ", min_size=1, max_size=10)
    .map(str.strip)
    .filter(bool)
)


@st.composite
def _baeume(draw: st.DrawFn) -> tuple[tuple[Row, ...], dict[str, str]]:
    """Zufälliger Baum unter dem Root-Konto; liefert Zeilen und volle Namen je GUID."""
    namen = draw(st.lists(_NAME, min_size=0, max_size=12, unique=True))
    rows: list[Row] = [
        (ROOT, "Root Account", "ROOT", None),
        (TEMPLATE_ROOT, "Template Root", "ROOT", None),
    ]
    voll: dict[str, str] = {}
    guids = [ROOT]
    for i, name in enumerate(namen, start=1):
        guid = f"{i:032x}"
        eltern = guids[draw(st.integers(min_value=0, max_value=len(guids) - 1))]
        rows.append((guid, name, "ASSET", eltern))
        voll[guid] = name if eltern == ROOT else f"{voll[eltern]}:{name}"
        guids.append(guid)
    return tuple(rows), voll


@settings(
    deadline=None, max_examples=60, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(baum=_baeume(), seed=st.integers())
def test_teilweise_aufgeklappt_opens_exactly_top_level_names_for_any_tree(
    tmp_path: Path, baum: tuple[tuple[Row, ...], dict[str, str]], seed: int
) -> None:
    rows, voll = baum
    gemischt = list(rows)
    random.Random(seed).shuffle(gemischt)  # noqa: S311 (Testdaten, kein Krypto)
    db = tmp_path / f"teil-{seed & 0xFFFFFFFF}-{len(rows)}.gnucash"
    db.unlink(missing_ok=True)
    _make_db(db, rows=gemischt)
    page = _parse(_build(db, "teilweise-aufgeklappt")).section("Page 1")
    assert _open_accounts(page) == sorted(n for n in voll.values() if ":" not in n)
    db.unlink()


# --- Fehlerpfade ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("zustand", "fehlt"),
    [
        ("bank-offen", BANK),
        ("kasse-journal", KASSE),
        ("zwei-register", KASSE),
        ("zwei-register", PORTO),
    ],
    ids=["bank-offen-ohne-bank", "kasse-journal-ohne-kasse", "zwei-ohne-kasse", "zwei-ohne-porto"],
)
def test_missing_required_account_is_rejected(tmp_path: Path, zustand: str, fehlt: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash", _ohne(fehlt))
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize(
    ("zustand", "name", "eltern"),
    [
        ("bank-offen", "1200 Bankkonto", AKTIVA),
        ("kasse-journal", "1000 Kasse", ROOT),
        ("zwei-register", "1000 Kasse", AKTIVA),
        ("zwei-register", "4910 Porto", ROOT),
    ],
    ids=["bank-doppelt", "kasse-journal-doppelt", "zwei-kasse-doppelt", "zwei-porto-doppelt"],
)
def test_ambiguous_required_account_is_rejected(
    tmp_path: Path, zustand: str, name: str, eltern: str
) -> None:
    doppelt: Row = ("a00000000000000000000000000000dd", name, "ASSET", eltern)
    db = _make_db(tmp_path / "buch.gnucash", (*KONTEN, doppelt))
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize(
    "zustand", ["Bank-offen", "bank_offen", "zwei_register", "teilweise", "kasse-journal "]
)
def test_near_miss_names_of_new_states_are_rejected(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize("zustand", NEUE)
def test_new_state_with_missing_file_is_rejected(tmp_path: Path, zustand: str) -> None:
    db = tmp_path / "fehlt.gnucash"
    with pytest.raises(_gcm_error()):
        _build(db, zustand)
    assert not db.exists()


# --- CLI -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("zustand", NEUE)
def test_cli_writes_the_gcm_file_for_new_state(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    ziel = tmp_path / "aufgabe.gnucash.gcm"
    assert _main([str(db), zustand, str(ziel)]) == 0
    assert ziel.read_bytes().decode("utf-8") == _build(db, zustand)


def test_cli_missing_bank_exits_2_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _make_db(tmp_path / "buch.gnucash", _ohne(BANK))
    ziel = tmp_path / "aufgabe.gnucash.gcm"
    assert _main([str(db), "bank-offen", str(ziel)]) == 2
    assert capsys.readouterr().err.strip()
    assert not ziel.exists()


def test_script_runs_standalone_for_zwei_register(tmp_path: Path) -> None:
    """Wie im Container: als Skript, ohne site-packages (`-S`), isoliert (`-I`)."""
    assert SCRIPT.is_file()
    db = _make_db(tmp_path / "buch.gnucash")
    ziel = tmp_path / "aufgabe.gnucash.gcm"
    result = subprocess.run(  # noqa: S603 (fester Interpreter, Argumente aus dem Test)
        [sys.executable, "-I", "-S", str(SCRIPT), str(db), "zwei-register", str(ziel)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    gcm = _parse(ziel.read_text(encoding="utf-8"))
    assert gcm.section("Page 3")["AccountGuid"] == PORTO
