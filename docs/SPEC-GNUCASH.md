# Spezifikation: Zielprogramm GnuCash mit SQLite-Zielprüfung (M3a/3b, Baustein 14)
Version 1.3 · Stand 2026-12-20

**Grundlagen:**
- Entscheidung und Praxistest 2026-12-10 (`docs/PROTOKOLL.md`): GnuCash 4.13 als Zielprogramm, SQLite-Backend als Prüfgrundlage, Basis-Image bleibt bookworm.
- Vorbild für die Prüfung während des Laufs: `docs/SPEC-RECHNER.md`, Abschnitt 1.

## 1. Zweck und Warum SQLite
- **Zweck:** GnuCash 4.13 (Debian bookworm, GPL) ist ein Desktop-Zielprogramm, das typische Buchhaltungssoftware nachempfindet: deutsche Oberfläche, Kontenrahmen SKR03, Buchungsregister, Lieferanten-Stammdaten. GUI-Owl und Sonnet werden an realistischen Buchhaltungsaufgaben verglichen. Der Endzustand wird maschinell per SQL geprüft.
- **Warum SQLite:** Der Laufkern prüft das Ziel, bevor ERFOLG gesetzt wird, also während das Programm läuft. GnuCash mit SQLite-Backend schreibt jede Buchung beim Abschluss mit Enter und jeden Lieferanten beim OK sofort in die Datei. Im Praxistest am 2026-12-10 war die Datei auch bei aktiver GnuCash-Sperre (Tabelle `gnclock`) im Nur-Lese-Zugriff lesbar. Eine nicht abgeschlossene Buchung steht nicht in der Datei, dann scheitert die Prüfung zu Recht.

## 2. Zielart `sqlite` (`cli.py`)
Modell `SqliteGoal`, `frozen`, `extra="forbid"` (wie `ClipboardGoal` und `DomGoal`):
- `kind: Literal["sqlite"]`, Pflichtfeld. Die Union `GoalSpec` hat keinen Diskriminator; ohne `kind` gilt weiter `FileGoal`.
- `path: str`, absolut, muss unter `/out/` liegen. Die Web-UI erzwingt das in `load_templates` wie bei `FileGoal`.
- `checks`: nicht leere Liste von `{query: str (nicht leer), equals: str}`.
- `GoalSpec = FileGoal | ClipboardGoal | DomGoal | SqliteGoal`.

## 3. Prüfung (`sandbox/goal.py`)
Klasse `SqliteGoalCheck(path: Path, checks: tuple[...], *, timeout: float = 2.0)`, erfüllt das Protokoll `GoalCheck.check(task) -> bool`.
- **Öffnen:** nur lesend mit `sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=timeout)`, dazu `PRAGMA query_only=ON`. Jede Prüfung öffnet neu (aktueller Stand), die Verbindung wird immer geschlossen.
- **Auswertung je Check:** Alle Ergebniszeilen werden zu einem Text. Spalten sind mit `|` verbunden, Zeilen mit `;`. Werte werden mit `str()` umgewandelt, NULL ist ein leerer Text. Der Text muss genau `equals` sein.
- **Erfolg** nur, wenn alle Checks passen. Jede Ausnahme (Datei fehlt, keine SQLite-Datei, gesperrt, SQL-Fehler) ergibt `False` (fail closed). Die Prüfung verändert die Datei nicht.
- **Fabrik:** `build_goal_check` verzweigt zusätzlich auf `kind == "sqlite"`.
- **Sicherheit:** Abfragen stammen nur aus versionierten Aufgabendateien, nie vom Modell. Nur-Lesen ist technisch erzwungen (`mode=ro`, `query_only`).

## 4. Ausgangszustand und Start
**Mandanten-Datei** `/opt/gnucash/mandant.gnucash` (SQLite), beim Image-Build erzeugt von `sandbox/gnucash/make_mandant.py` mit dem System-Python `/usr/bin/python3` und den GnuCash-Bindings (`python3-gnucash`).
- Inhalt: alle 101 Konten aus `/usr/share/gnucash/accounts/de_DE/acctchrt_skr03.gnucash-xea` mit Hierarchie, Typ, Name (z. B. „4910 Porto“) und Kontonummer im Feld `code`; Währung EUR. Zusätzlich das Konto „1000 Kasse“ (Typ CASH, code 1000) unter „Finanzkonten 1“, weil es in der Vorlage fehlt. Keine Buchungen, keine Lieferanten, keine geplanten Buchungen. Das Ergebnis ist deterministisch.
- Eigenheit der Bindings in 4.13: Beim direkten Anlegen einer neuen SQLite-Datei mit anschließenden Änderungen scheitert das Speichern (UNIQUE-Fehler auf `books.guid`). Verfahren daher: Datei mit `SESSION_NEW_STORE` leer anlegen und schließen, dann mit `SESSION_NORMAL_OPEN` öffnen, Konten anlegen (werden sofort geschrieben), Sitzung beenden.

**Startskript** `sandbox/gnucash/start.sh <aufgaben-id>` ist der `launch`-Befehl der Aufgabe:
1. Es kopiert `/opt/gnucash/mandant.gnucash` frisch nach `/out/gnucash/<aufgaben-id>.gnucash`. Alte Ergebnisse und alte Sperren entfallen.
2. Es setzt nur für GnuCash `LANG=de_DE.UTF-8` und `LC_ALL=de_DE.UTF-8`. galculator und Chromium bleiben unverändert.
3. Es startet im Hintergrund eine Warteschleife, die das GnuCash-Fenster per `xdotool` auf 1280×800 an Position 0,0 bringt (GnuCash öffnet sonst mit 800×600).
4. Es ersetzt sich per `exec gnucash <datei>` durch GnuCash, damit das Beenden über `_stop` in `cli.py` GnuCash direkt trifft. Am Laufkern ändert sich nichts.

## 5. Dockerfile (`sandbox/Dockerfile`)
- Vor der Paketinstallation eine dpkg-Regel `path-include /usr/share/locale/de/*`. Das slim-Image schließt Übersetzungen sonst aus, GnuCash wäre englisch.
- Zusätzliche Pakete: `gnucash libdbd-sqlite3 python3-gnucash locales libglib2.0-bin`.
- Locale `de_DE.UTF-8` erzeugen (`locale.gen`, `locale-gen`).
- Override `/usr/share/glib-2.0/schemas/90_click-agent.gschema.override` mit `[org.gnucash.GnuCash.dialogs.totd]` und `show-at-startup=false`, danach `glib-compile-schemas`. Mit `GSETTINGS_BACKEND=memory` startet GnuCash damit ohne Dialog (im Praxistest bestätigt).
- `make_mandant.py` wird beim Build ausgeführt.
- Die Basis bleibt `python:3.12-slim-bookworm`.

## 6. Smoke-Test
`entrypoint.sh smoke` startet zusätzlich GnuCash über `start.sh` und speichert `smoke-gnucash.png` (ohne API-Key). Erwartung: Kontenbaum sichtbar, deutsch, kein Dialog.

## 7. Aufgaben (`sandbox/tasks/`)
**Gemeinsam:** toolset `computer`, Bildschirm 1280×800, allowed_kinds `click`, `type_text`, `key`, `wait`; keine `confirm_rules` (nichts verlässt die Sandbox); `startup_seconds` 10; Budget 30 Schritte, 0,30 $, 300 s (Obergrenze der UI). `launch` ist `["/app/sandbox/gnucash/start.sh", "<id>"]`, `path` ist `/out/gnucash/<id>.gnucash`.

**Schema (Beträge und Datum):** Beträge stehen in `splits` als `value_num`/`value_denom` (Nenner 100 für EUR). Das Datum steht in `post_date` als Text „JJJJ-MM-TT hh:mm:ss“, daher werden nur die ersten 10 Zeichen verglichen.

**1. `gnucash-porto.json`**, title „GnuCash: Porto bar buchen“.
- Ziel: „Buche in GnuCash eine Barzahlung für Porto: 8,50 €, Belegdatum 03.11.2026, Belegnummer K-0815, Buchungstext „Briefmarken“, Aufwandskonto 4910 Porto, bezahlt aus 1000 Kasse. Schließe die Buchung mit Enter ab.“
- Check 1: `SELECT count(*) FROM transactions WHERE num='K-0815'` → `1`
- Check 2: `SELECT t.description, substr(t.post_date,1,10), a.code, s.value_num*100/s.value_denom FROM transactions t JOIN splits s ON s.tx_guid=t.guid JOIN accounts a ON a.guid=s.account_guid WHERE t.num='K-0815' ORDER BY a.code` → `Briefmarken|2026-11-03|1000|-850;Briefmarken|2026-11-03|4910|850`

**2. `gnucash-erloes.json`**, title „GnuCash: Erlös mit Umsatzsteuer buchen“.
- Ziel: „Buche in GnuCash einen Zahlungseingang auf dem Bankkonto 1200: 1.190,00 € brutto für „Beratung November“, Belegdatum 05.11.2026, Belegnummer AR-2026-011. Teile den Betrag auf: 1.000,00 € auf 8400 Erlöse USt. 19 % und 190,00 € auf 1776 Umsatzsteuer 19 %. Schließe die Buchung mit Enter ab.“
- Check 1: `SELECT count(*) FROM transactions WHERE num='AR-2026-011'` → `1`
- Check 2: dieselbe Abfrage wie in Aufgabe 1, Check 2, mit `num='AR-2026-011'` → `Beratung November|2026-11-05|1200|119000;Beratung November|2026-11-05|1776|-19000;Beratung November|2026-11-05|8400|-100000`

**3. `gnucash-lieferant.json`**, title „GnuCash: Lieferant anlegen“.
- Ziel: „Lege in GnuCash einen neuen Lieferanten an: Lieferantennummer 70001, Firmenname „Bürobedarf Müller GmbH“, Adresse „Hauptstraße 5“ und in der Zeile darunter „90402 Nürnberg“. Bestätige mit OK.“
- Check 1: `SELECT count(*) FROM vendors` → `1`
- Check 2: `SELECT id, name, active FROM vendors` → `70001|Bürobedarf Müller GmbH|1`
- Check 3: `SELECT count(*) FROM vendors WHERE coalesce(addr_addr1,'')||' '||coalesce(addr_addr2,'')||' '||coalesce(addr_addr3,'')||' '||coalesce(addr_addr4,'') LIKE '%Hauptstraße 5%90402 Nürnberg%'` → `1`
- Hinweis: GnuCash hat beim Lieferanten kein Feld „Ort“, nur die Adresszeilen 1–4.

## 8. Schema (GnuCash 4.13, Spaltennamen)
- `vendors`: guid, name, id, notes, currency, active, tax_override, addr_name, addr_addr1, addr_addr2, addr_addr3, addr_addr4, addr_phone, addr_fax, addr_email, terms, tax_inc, tax_table
- `transactions`: guid, currency_guid, num, post_date, enter_date, description
- `splits`: guid, tx_guid, account_guid, memo, action, reconcile_state, reconcile_date, value_num, value_denom, quantity_num, quantity_denom, lot_guid
- `accounts`: guid, name, account_type, commodity_guid, commodity_scu, non_std_scu, parent_guid, code, description, hidden, placeholder

## 9. Web-UI
- `load_templates` (`ui/plan.py`) verlangt auch für `SqliteGoal` einen Pfad unter `/out/`.
- `ui/session.py` löscht die Zieldatei nur bei `FileGoal` und bleibt unverändert, weil `start.sh` die Datei frisch kopiert.
- Die drei Aufgaben erscheinen automatisch als Vorlagen.

## 10. Bekannte Grenze
- Das Buchungsregister ist in der Voreinstellung breiter als 1280 px: Die Spalte „Buchen“ (Gegenkonto) ist sehr breit, „Ausgabe“ und „Saldo“ liegen rechts außerhalb und sind nur per horizontalem Scrollen sichtbar. Per Tastatur ist alles erreichbar (Tab; Kontonummer tippen, GnuCash ergänzt den vollen Kontonamen).
- Ziel in der Umsetzung: Spaltenbreiten fest voreinstellen. Gelingt das nicht, bleibt es Teil der Schwierigkeit und wird im Protokoll vermerkt.
- Das Register ist per AT-SPI kaum lesbar. Das betrifft nur spätere Referenzdaten.

## 11. Garantien bzw. Tests
- **Modell `SqliteGoal`:** gültig und ungültig, `kind` Pflicht, leere `checks`, leere `query`, `frozen`, fremde Felder verboten, Laden aus Datei.
- **`SqliteGoalCheck`** mit echter SQLite-Datei in `tmp_path`:
  - Treffer und Abweichung; mehrere Checks, alle nötig.
  - Format Spalten, Zeilen und NULL.
  - Fehlende Datei, kaputte Datei, SQL-Fehler → `False`.
  - Datei nach der Prüfung byte-gleich; eine schreibende Abfrage scheitert.
  - Jede Prüfung liest den aktuellen Stand.
  - `build_goal_check` liefert `SqliteGoalCheck`.
- **Aufgaben** gegen ein nachgebautes Schema (`accounts`, `transactions`, `splits`, `vendors` mit den echten Spaltennamen aus Abschnitt 8): Die echten Checks der drei JSON-Dateien bestehen bei richtiger Lösung und scheitern bei typischen Fehlern (falsches Konto, Netto statt Brutto, doppelte Buchung, falscher Name, fehlende Adresse).
- **Vorlagen:** Die Menge der Vorlagen wird in `tests/ui/test_plan.py` geprüft, die drei Dateien genau in `tests/test_cli.py`. Ein `SqliteGoal` außerhalb von `/out/` wird abgelehnt.
- **Manuell:**
  1. Image bauen, Smoke-Test.
  2. Gegenprobe: Ein Mensch bucht Aufgabe 1 über noVNC von Hand → ERFOLG; ohne Buchung kein ERFOLG.
  3. Je Aufgabe ein Lauf mit `gui-owl` und `claude-sonnet-5-5`.

## 12. Schutz vor Nebenwirkungen (2026-12-19)
- **Verbotene Fenster:** Die Vorlage und die Generator-Aufgaben setzen `forbidden_windows` auf „Neues Konto“, „Neue Konten“ und „Konto bearbeiten“. Mechanik: `docs/SPEC-LAUFKERN.md`, Abschnitt 12.
- **Lücke bei der Kontoanlage:** Die Rückfrage „Konto … existiert nicht. Möchten Sie es erstellen?“ hat keinen Fenstertitel. Das Konto entsteht erst mit OK im folgenden Dialog. GnuCash (SQLite-Backend) schreibt beim Öffnen dieses Dialogs bereits einen Kontoentwurf ohne Elternkonto und Typ in die Datei. Bei einem Abbruch bleibt der Entwurf stehen, und die Zählprüfung schlägt an.
- **Zielprüfung Barbuchung** (Plan `barbuchung-nutzer.yaml`): zusätzlich `SELECT count(*) FROM transactions` = `1` und `SELECT count(*) FROM accounts` = `102`. Sie erkennen Nebenwirkungen wie zusätzliche Buchungen oder Konten (101 Konten aus der Vorlage plus „1000 Kasse“, Abschnitt 4).
- **Buchungsrichtung (2026-12-20):** Die Zielprüfung der Barbuchung prüft zusätzlich die Richtung: Split der Kasse (1000) = −Betrag, Split des Gegenkontos = +Betrag (Barzahlung aus der Kasse). Die bisherige Abfrage verglich Beträge mit `abs()` und ließ eine vertauschte Richtung als Erfolg durch (gefunden in Messung E, `docs/SPEC-MESSREIHE.md`, Abschnitt 9).

## 13. Startzustand vorgeben (Messung C)
**Problem:** In den Vorführungen startet GnuCash immer mit zugeklapptem Kontenbaum. Messung C (`docs/SPEC-MESSREIHE.md`, Abschnitt 8) braucht reproduzierbar andere Startzustände.

**Mechanismus:** GnuCash 4.13 (Debian bookworm) stellt beim Öffnen eines Buchs den UI-Zustand aus `<GNC_DATA_HOME>/books/<basename der Buchdatei>.gcm` wieder her (Key-File). Die Datei wird nur verwendet, wenn `[Top] BookGuid` zur GUID des Buchs passt, sonst wird sie still ignoriert. Die Buch-GUID ändert sich bei jedem Image-Neubau (`make_mandant.py` legt das Buch neu an). Die `.gcm` wird deshalb zur Laufzeit aus der SQLite-Datei erzeugt und nicht eingecheckt:
- Buch-GUID aus `books`.
- Konto-GUIDs und volle Namen aus `accounts` über `parent_guid`, Trennzeichen „:“.

**Startskript:** `start.sh <aufgaben-id> [startzustand]`.
- Ohne zweiten Parameter verhält sich alles wie bisher (Training, Messungen A, B und D unverändert).
- Ein unbekannter Wert bricht mit Exit 2 ab (wie eine ungültige ID).
- Vor dem Start: `GNC_DATA_HOME` auf ein festes Verzeichnis setzen, `books/` anlegen, alte `.gcm`-Dateien des Buchs löschen (auch `_2` usw.), dann die `.gcm` erzeugen.

**Drei Startzustände:**

| Startzustand | Inhalt |
|---|---|
| `aufgeklappt` | nur Tab Konten, Kontenbaum vollständig aufgeklappt (alle Konten als `OpenAccount`) |
| `kasse-offen` | Tab Konten plus Register von „1000 Kasse“ (voller Name aus der Datenbank), Register aktiv |
| `fremdes-konto` | Tab Konten plus Register eines anderen Kontos (4910 Porto), dieses Register aktiv |

- **Register-Seiten:** Sie setzen immer `RegisterType=Account`, `AccountGuid`, `AccountName`, `RegisterStyle=Ledger` und `DoubleLineMode=false`. Ein fehlender `RegisterStyle` gilt im Quellcode als Absturzrisiko.
- **Dialog „Seit letztem Aufruf“:** abgeschaltet über einen gsettings-Override (`org.gnucash.GnuCash.dialogs.sxs.since-last-run`: `show-at-file-open=false`, `show-notify-window-at-file-open=false`), neben dem bereits abgeschalteten Tipp des Tages.
- **Vorab-Probe ohne Modell:** Jeder Startzustand wird einmal gestartet und per Screenshot geprüft, bevor gemessen wird.

**Messung C2: vier weitere Startzustände (2026-12-21).** Sie dienen nur der Messung und kommen nie im Training vor: Der Generator lehnt sie beim Split `training` ab, `record --startzustand` ebenso. `start.sh` akzeptiert sie. Die Vorab-Probe per Screenshot gilt auch hier.

| Startzustand | Inhalt |
|---|---|
| `bank-offen` | wie `kasse-offen`, aber Register „1200 Bankkonto“ |
| `zwei-register` | drei Seiten: Konten, Register 1000 Kasse, Register 4910 Porto; Porto aktiv (`PageOrder=3;2;1;`) |
| `kasse-journal` | wie `kasse-offen`, mit `RegisterStyle=Journal` |
| `teilweise-aufgeklappt` | nur Tab Konten, nur die oberste Ebene aufgeklappt |

Auswertung: `docs/SPEC-MESSREIHE.md`, Abschnitt 10.
