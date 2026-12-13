"""Erzeugt die GnuCash-Mandantendatei (SQLite) für das Zielprogramm GnuCash.

Spezifikation: docs/SPEC-GNUCASH.md, Abschnitt 4.
Das Skript läuft beim Image-Build IM Container mit dem System-python3 und den GnuCash-Bindings
(Paket python3-gnucash), nicht mit dem Projekt-venv; deshalb steht es nicht im mypy-Pfad.

Aufruf: /usr/bin/python3 make_mandant.py <Zielpfad>

Inhalt: alle Konten des Kontenrahmens SKR03 mit Hierarchie, Typ, Name und Kontonummer (code),
Währung EUR, dazu "1000 Kasse" (Typ CASH) unter "Finanzkonten 1". Keine Buchungen.
Eigenheit der Bindings 4.13: Eine neue SQLite-Datei muss erst leer angelegt und geschlossen
werden, sonst scheitert das Speichern (UNIQUE-Fehler auf books.guid). Die Bindings loggen
dabei harmlose Fehler auf stderr. Exit-Code 0 nur, wenn die Kontrolle am Ende besteht.
"""

import re
import sys
from pathlib import Path

from gnucash import Account, Session, SessionOpenMode, gnucash_core_c

XEA = Path("/usr/share/gnucash/accounts/de_DE/acctchrt_skr03.gnucash-xea")
TYPES = {
    name: getattr(gnucash_core_c, "ACCT_TYPE_" + name)
    for name in (
        "ASSET",
        "BANK",
        "CASH",
        "LIABILITY",
        "PAYABLE",
        "RECEIVABLE",
        "INCOME",
        "EXPENSE",
        "EQUITY",
    )
}
MIN_ACCOUNTS = 101  # 100 Konten des Kontenrahmens (ohne Wurzel) plus "1000 Kasse"
REQUIRED_CODES = {"1000", "1200", "1776", "4910", "8400"}


def field(block: str, key: str) -> str:
    """Textinhalt von <act:key> im Kontenblock, leer wenn nicht vorhanden."""
    found = re.search(rf"<act:{key}>(.*?)</act:{key}>", block, re.S)
    return found.group(1).strip() if found else ""


def build(target: Path) -> None:
    text = XEA.read_text(encoding="utf-8")
    uri = f"sqlite3://{target}"
    empty = Session(uri, SessionOpenMode.SESSION_NEW_STORE)
    empty.end()
    empty.destroy()
    session = Session(uri, SessionOpenMode.SESSION_NORMAL_OPEN)
    try:
        book = session.book
        eur = book.get_table().lookup("CURRENCY", "EUR")
        by_id = {}
        for block in text.split("<gnc:account")[1:]:
            account_id = re.search(r'<act:id type="new">(.*?)</act:id>', block, re.S)
            if account_id is None:
                raise ValueError("Konto ohne act:id in der Vorlage")
            kind = field(block, "type")
            if kind == "ROOT":
                by_id[account_id.group(1).strip()] = book.get_root_account()
                continue
            parent = re.search(r'<act:parent type="new">(.*?)</act:parent>', block, re.S)
            if parent is None:
                raise ValueError("Konto ohne act:parent in der Vorlage")
            name = field(block, "name")
            account = create(book, eur, name, kind, field(block, "code"))
            by_id[parent.group(1).strip()].append_child(account)
            account.CommitEdit()
            by_id[account_id.group(1).strip()] = account
            if name == "Finanzkonten 1":
                cash = create(book, eur, "1000 Kasse", "CASH", "1000")
                account.append_child(cash)
                cash.CommitEdit()
    finally:
        session.end()
        session.destroy()


def create(book, eur, name: str, kind: str, code: str):  # noqa: ANN001, ANN201
    account = Account(book)
    account.BeginEdit()
    account.SetName(name)
    account.SetType(TYPES[kind])
    account.SetCommodity(eur)
    if code:
        account.SetCode(code)
    return account


def verify(target: Path) -> None:
    """Kontrolle nach dem Erzeugen: genug Konten und die Pflichtkonten sind da."""
    session = Session(f"sqlite3://{target}", SessionOpenMode.SESSION_READ_ONLY)
    try:
        accounts = session.book.get_root_account().get_descendants()
        codes = {account.GetCode() for account in accounts}
    finally:
        session.end()
        session.destroy()
    print(f"{len(accounts)} Konten (ohne Wurzelkonto)")
    if len(accounts) < MIN_ACCOUNTS:
        raise SystemExit(f"Nur {len(accounts)} Konten, erwartet mindestens {MIN_ACCOUNTS}")
    missing = REQUIRED_CODES - codes
    if missing:
        raise SystemExit(f"Konten fehlen: {sorted(missing)}")


def main() -> int:
    if len(sys.argv) != 2:
        print("Aufruf: make_mandant.py <Zielpfad>", file=sys.stderr)
        return 2
    target = Path(sys.argv[1])
    target.unlink(missing_ok=True)
    try:
        build(target)
        verify(target)
    except Exception as error:
        print(f"Fehler: {error}", file=sys.stderr)
        return 1
    print(f"ok: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
