"""Startzustand für GnuCash: `sandbox/gnucash/make_gcm.py` (docs/SPEC-GNUCASH.md, Abschnitt 13).

Das Skript läuft im Container mit dem System-Python (nur Standardbibliothek) und erzeugt aus der
GnuCash-SQLite-Datei die Key-File-Datei `<buch>.gcm`, mit der GnuCash beim Öffnen den UI-Zustand
wiederherstellt. Getestet über die öffentliche Schnittstelle: `ZUSTAENDE`, `GcmError`,
`build_gcm(db, zustand)` und `main(argv)`; Testdaten sind kleine SQLite-Dateien im tmp_path.
"""

from __future__ import annotations

import configparser
import functools
import importlib.util
import random
import re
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
ZUSTAENDE = ("aufgeklappt", "kasse-offen", "fremdes-konto")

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

# (guid, name, account_type, parent_guid)
type Row = tuple[str, str, str, str | None]

KONTEN: tuple[Row, ...] = (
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

VOLLE_NAMEN = sorted(
    [
        "Aktiva",
        "Aktiva:Finanzkonten 1",
        "Aktiva:Finanzkonten 1:1000 Kasse",
        "Aufwendungen 2/4",
        "Aufwendungen 2/4:verschiedene Kosten",
        "Aufwendungen 2/4:verschiedene Kosten:4910 Porto",
        "Erlöse",
    ]
)


# --- Hilfen --------------------------------------------------------------------------------------


@functools.cache
def _modul() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sandbox_make_gcm", SCRIPT)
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


def _make_db(
    path: Path,
    rows: Sequence[Row] = KONTEN,
    books: Sequence[tuple[str, str]] = ((BOOK_GUID, ROOT),),
) -> Path:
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
        con.executemany(
            "INSERT INTO books (guid, root_account_guid, root_template_guid) VALUES (?, ?, ?)",
            [(guid, root, TEMPLATE_ROOT) for guid, root in books],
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


def _gcm(tmp_path: Path, zustand: str) -> Gcm:
    return _parse(_build(_make_db(tmp_path / "buch.gnucash"), zustand))


def _open_accounts(page: dict[str, str]) -> list[str]:
    anzahl = int(page["NumberOfOpenAccounts"])
    assert f"OpenAccount{anzahl + 1}" not in page
    return [page[f"OpenAccount{i}"] for i in range(1, anzahl + 1)]


# --- Schnittstelle -------------------------------------------------------------------------------


def test_zustaende_start_with_the_three_original_states() -> None:
    """Seit Messung C2 folgen vier weitere Zustände (geprüft in `test_make_gcm_c2.py`)."""
    assert tuple(_modul().ZUSTAENDE)[: len(ZUSTAENDE)] == ZUSTAENDE


def test_gcm_error_is_an_exception() -> None:
    assert issubclass(_gcm_error(), Exception)


# --- Gemeinsamer Aufbau --------------------------------------------------------------------------


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_top_section_names_book_guid_and_one_window(tmp_path: Path, zustand: str) -> None:
    top = _gcm(tmp_path, zustand).section("Top")
    assert top["BookGuid"] == BOOK_GUID
    assert top["WindowCount"] == "1"


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_first_page_is_account_tree_named_konten(tmp_path: Path, zustand: str) -> None:
    page = _gcm(tmp_path, zustand).section("Page 1")
    assert page["PageType"] == "GncPluginPageAccountTree"
    assert page["PageName"] == "Konten"


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_output_is_keyfile_compatible(tmp_path: Path, zustand: str) -> None:
    """GLib-Keyfile: `[Gruppe]` oder `Schlüssel=Wert` ohne Leerzeichen um `=`, nur `\\n`."""
    text = _build(_make_db(tmp_path / "buch.gnucash"), zustand)
    assert "\r" not in text
    assert text.endswith("\n")
    zeile = re.compile(r"\[[A-Za-z0-9 ]+\]|[A-Za-z][A-Za-z0-9]*=(\S.*)?")
    for line in text.splitlines():
        if line.strip():
            assert zeile.fullmatch(line), line
            assert not line.endswith(" "), line


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_same_database_gives_identical_output(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    assert _build(db, zustand) == _build(db, zustand)


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_row_order_in_database_does_not_matter(tmp_path: Path, zustand: str) -> None:
    vorwaerts = _make_db(tmp_path / "a.gnucash", rows=KONTEN)
    rueckwaerts = _make_db(tmp_path / "b.gnucash", rows=tuple(reversed(KONTEN)))
    assert _build(vorwaerts, zustand) == _build(rueckwaerts, zustand)


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_database_file_is_left_unchanged(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    vorher = db.read_bytes()
    _build(db, zustand)
    assert db.read_bytes() == vorher
    assert sorted(p.name for p in tmp_path.iterdir()) == ["buch.gnucash"]


# --- aufgeklappt ---------------------------------------------------------------------------------


def test_aufgeklappt_has_only_the_account_tree_page(tmp_path: Path) -> None:
    gcm = _gcm(tmp_path, "aufgeklappt")
    window = gcm.section("Window 1")
    assert window["PageCount"] == "1"
    assert window["FirstPage"] == "1"
    assert window["PageOrder"] == "1;"
    assert not gcm.parser.has_section("Page 2")
    assert set(gcm.parser.sections()) == {"Top", "Window 1", "Page 1"}


def test_aufgeklappt_opens_every_account_by_full_name_sorted(tmp_path: Path) -> None:
    page = _gcm(tmp_path, "aufgeklappt").section("Page 1")
    assert page["NumberOfOpenAccounts"] == str(len(VOLLE_NAMEN))
    assert _open_accounts(page) == VOLLE_NAMEN


def test_aufgeklappt_excludes_root_and_template_root(tmp_path: Path) -> None:
    offen = _open_accounts(_gcm(tmp_path, "aufgeklappt").section("Page 1"))
    for name in offen:
        assert not name.startswith("Root Account")
        assert "Template Root" not in name


def test_aufgeklappt_does_not_need_kasse_or_porto(tmp_path: Path) -> None:
    rows = tuple(r for r in KONTEN if r[0] not in {KASSE, PORTO})
    page = _parse(_build(_make_db(tmp_path / "b.gnucash", rows=rows), "aufgeklappt")).section(
        "Page 1"
    )
    assert _open_accounts(page) == [
        n for n in VOLLE_NAMEN if not n.endswith(("1000 Kasse", "4910 Porto"))
    ]


# --- Register-Zustände ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("zustand", "guid", "kurz", "voll"),
    [
        ("kasse-offen", KASSE, "1000 Kasse", "Aktiva:Finanzkonten 1:1000 Kasse"),
        (
            "fremdes-konto",
            PORTO,
            "4910 Porto",
            "Aufwendungen 2/4:verschiedene Kosten:4910 Porto",
        ),
    ],
    ids=["kasse-offen", "fremdes-konto"],
)
def test_register_state_has_active_register_page_of_the_account(
    tmp_path: Path, zustand: str, guid: str, kurz: str, voll: str
) -> None:
    gcm = _gcm(tmp_path, zustand)
    assert set(gcm.parser.sections()) == {"Top", "Window 1", "Page 1", "Page 2"}
    window = gcm.section("Window 1")
    assert window["PageCount"] == "2"
    assert window["FirstPage"] == "1"
    assert window["PageOrder"] == "2;1;"
    register = gcm.section("Page 2")
    assert register["PageType"] == "GncPluginPageRegister"
    assert register["PageName"] == kurz
    assert register["RegisterType"] == "Account"
    assert register["AccountGuid"] == guid
    assert register["AccountName"] == voll
    assert register["RegisterStyle"] == "Ledger"
    assert register["DoubleLineMode"] == "false"


@pytest.mark.parametrize("zustand", ["kasse-offen", "fremdes-konto"])
def test_register_state_keeps_account_tree_collapsed(tmp_path: Path, zustand: str) -> None:
    page = _gcm(tmp_path, zustand).section("Page 1")
    assert page["NumberOfOpenAccounts"] == "0"
    assert "OpenAccount1" not in page


# --- Fehlerpfade ---------------------------------------------------------------------------------


@pytest.mark.parametrize("zustand", ["", "Aufgeklappt", "zugeklappt", "kasse_offen", "1"])
def test_unknown_state_is_rejected(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_missing_file_is_rejected_and_not_created(tmp_path: Path, zustand: str) -> None:
    db = tmp_path / "fehlt.gnucash"
    with pytest.raises(_gcm_error()):
        _build(db, zustand)
    assert not db.exists()


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_non_sqlite_file_is_rejected_without_leaking_content(tmp_path: Path, zustand: str) -> None:
    db = tmp_path / "kaputt.gnucash"
    db.write_text("GEHEIMER-INHALT-4711 das ist keine Datenbank\n", encoding="utf-8")
    with pytest.raises(_gcm_error()) as info:
        _build(db, zustand)
    assert "GEHEIMER-INHALT-4711" not in str(info.value)


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_sqlite_file_without_gnucash_tables_is_rejected(tmp_path: Path, zustand: str) -> None:
    db = tmp_path / "leer.gnucash"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE andere (x TEXT)")
    con.commit()
    con.close()
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize(
    "books",
    [(), ((BOOK_GUID, ROOT), ("b00c0000000000000000000000000002", ROOT))],
    ids=["kein_buch", "zwei_buecher"],
)
@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_not_exactly_one_book_is_rejected(
    tmp_path: Path, zustand: str, books: tuple[tuple[str, str], ...]
) -> None:
    db = _make_db(tmp_path / "buch.gnucash", books=books)
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize(("zustand", "fehlt"), [("kasse-offen", KASSE), ("fremdes-konto", PORTO)])
def test_missing_required_account_is_rejected(tmp_path: Path, zustand: str, fehlt: str) -> None:
    rows = tuple(r for r in KONTEN if r[0] != fehlt)
    db = _make_db(tmp_path / "buch.gnucash", rows=rows)
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


@pytest.mark.parametrize(
    ("zustand", "name", "eltern"),
    [("kasse-offen", "1000 Kasse", AKTIVA), ("fremdes-konto", "4910 Porto", ROOT)],
)
def test_ambiguous_required_account_is_rejected(
    tmp_path: Path, zustand: str, name: str, eltern: str
) -> None:
    doppelt: Row = ("a00000000000000000000000000000dd", name, "EXPENSE", eltern)
    db = _make_db(tmp_path / "buch.gnucash", rows=(*KONTEN, doppelt))
    with pytest.raises(_gcm_error()):
        _build(db, zustand)


def test_other_state_ignores_the_account_of_the_other_register(tmp_path: Path) -> None:
    """kasse-offen braucht nur „1000 Kasse“, fremdes-konto nur „4910 Porto“."""
    ohne_porto = _make_db(tmp_path / "a.gnucash", rows=tuple(r for r in KONTEN if r[0] != PORTO))
    ohne_kasse = _make_db(tmp_path / "b.gnucash", rows=tuple(r for r in KONTEN if r[0] != KASSE))
    assert _parse(_build(ohne_porto, "kasse-offen")).section("Page 2")["AccountGuid"] == KASSE
    assert _parse(_build(ohne_kasse, "fremdes-konto")).section("Page 2")["AccountGuid"] == PORTO


# --- Property: zufällige Kontenbäume -------------------------------------------------------------

_NAME = (
    st.text(alphabet="abcxyzABCäöüß0123456789/- ", min_size=1, max_size=10)
    .map(str.strip)
    .filter(bool)
)


@st.composite
def _baeume(draw: st.DrawFn) -> tuple[tuple[Row, ...], dict[str, str]]:
    """Zufälliger Baum unter dem Root-Konto; liefert Zeilen und erwartete volle Namen je GUID."""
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
def test_aufgeklappt_opens_exactly_all_full_names_for_any_tree(
    tmp_path: Path, baum: tuple[tuple[Row, ...], dict[str, str]], seed: int
) -> None:
    rows, voll = baum
    gemischt = list(rows)
    random.Random(seed).shuffle(gemischt)  # noqa: S311 (Testdaten, kein Krypto)
    db = tmp_path / f"buch-{seed & 0xFFFFFFFF}-{len(rows)}.gnucash"
    db.unlink(missing_ok=True)
    _make_db(db, rows=gemischt)
    page = _parse(_build(db, "aufgeklappt")).section("Page 1")
    offen = _open_accounts(page)
    assert int(page["NumberOfOpenAccounts"]) == len(voll)
    assert offen == sorted(voll.values())
    db.unlink()


# --- CLI -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("zustand", ZUSTAENDE)
def test_cli_writes_the_gcm_file_and_exits_0(tmp_path: Path, zustand: str) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    ziel = tmp_path / "books" / "aufgabe.gnucash.gcm"
    ziel.parent.mkdir()
    assert _main([str(db), zustand, str(ziel)]) == 0
    assert ziel.read_bytes().decode("utf-8") == _build(db, zustand)


def test_cli_error_exits_2_with_message_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _make_db(tmp_path / "buch.gnucash", rows=tuple(r for r in KONTEN if r[0] != KASSE))
    ziel = tmp_path / "aufgabe.gnucash.gcm"
    assert _main([str(db), "kasse-offen", str(ziel)]) == 2
    assert capsys.readouterr().err.strip()
    assert not ziel.exists()


def test_cli_unknown_state_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    ziel = tmp_path / "aufgabe.gnucash.gcm"
    assert _main([str(db), "zugeklappt", str(ziel)]) == 2
    assert capsys.readouterr().err.strip()
    assert not ziel.exists()


@pytest.mark.parametrize("anzahl", [0, 1, 2, 4])
def test_cli_wrong_argument_count_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], anzahl: int
) -> None:
    db = _make_db(tmp_path / "buch.gnucash")
    args = [str(db), "aufgeklappt", str(tmp_path / "x.gcm"), "zuviel"][:anzahl]
    assert _main(args) == 2
    assert capsys.readouterr().err.strip()
    assert not (tmp_path / "x.gcm").exists()


def test_script_runs_standalone_with_standard_library_only(tmp_path: Path) -> None:
    """Wie im Container: als Skript aufgerufen, ohne site-packages (`-S`), isoliert (`-I`)."""
    assert SCRIPT.is_file()
    db = _make_db(tmp_path / "buch.gnucash")
    ziel = tmp_path / "aufgabe.gnucash.gcm"
    result = subprocess.run(  # noqa: S603 (fester Interpreter, Argumente aus dem Test)
        [sys.executable, "-I", "-S", str(SCRIPT), str(db), "fremdes-konto", str(ziel)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    gcm = _parse(ziel.read_text(encoding="utf-8"))
    assert gcm.section("Page 2")["AccountGuid"] == PORTO


def test_script_standalone_error_exits_2(tmp_path: Path) -> None:
    assert SCRIPT.is_file()  # sonst meldet Python selbst Exit 2 („can't open file“)
    result = subprocess.run(  # noqa: S603 (fester Interpreter, Argumente aus dem Test)
        [sys.executable, "-I", "-S", str(SCRIPT), str(tmp_path / "fehlt.gnucash"), "aufgeklappt"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 2
    assert result.stderr.strip()
