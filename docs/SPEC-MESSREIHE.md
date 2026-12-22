# Spezifikation: Messreihe und Metriken (M3b, Baustein 15)
Version 1.6 · Stand 2026-12-22

**Grundlagen:**
- Zielprogramm und Zielprüfung: `docs/SPEC-GNUCASH.md` (Baustein 14).
- Messwerte: `docs/PROJEKT.md`, Abschnitt „Messwerte“.
- Entscheidung Haiku statt Sonnet und Kostendeckel: `docs/PROTOKOLL.md`, Eintrag 2026-12-10 „Entscheidungen: Wissensdatei, Datenschutz, Dialoge, Messreihe“.

## 1. Zweck
- Ursprünglicher Plan: GUI-Owl (lokal) und Claude Haiku 5.5 werden 1:1 auf denselben 10 GnuCash-Aufgaben verglichen, je 5 Läufe, wiederholbar und mit Metriken. Stand 2026-12-21: Der Vergleich läuft auf der Barbuchung gegen Sonnet 5.5 (Abschnitt 11); die Haiku-Messreihe ist zurückgestellt.
- Haiku statt Sonnet, weil es günstiger ist. Gesamtkosten höchstens 5 $.
- Erfasst werden zuerst 4 der 6 Messwerte aus `docs/PROJEKT.md`: Task Success Rate, Execution Time, Number of Steps, Cost per Task.
- Action Accuracy = Einzelschritt-Genauigkeit auf den Val-Schritten (Abschnitt 7 dieser Datei, „Validierung Einzelschritte“: 57 Schritte, Basismodell 12/57, `owl-ft` 51/57). Recovery = Erfolg nach einer abgelehnten Erfolgsmeldung (`goal_not_met`) im selben Lauf.
- Zwei Hilfswerte: Stillstand-Anteil und Verteilung der Endursachen.

## 2. Modellwahl im Container
- `sandbox/entrypoint.sh` liest die Umgebungsvariable `CLICK_AGENT_MODEL` und reicht sie bei Aufgabenläufen als `--model` an `python -m click_agent run` weiter.
- Ohne Variable bleibt das bisherige Verhalten (Standardmodell).
- Die CLI prüft den Wert über `choices`.

## 3. Paket `src/click_agent/eval/`
Läuft auf dem Host und startet nur `docker run`. Der Agent selbst läuft weiter in der Sandbox.

### 3.1 `metrics.py` (rein)
`read_run(path) -> RunResult`, mit Pydantic validiert.
- Liest eine Ereignisdatei `events-*.jsonl` mit den Feldern `seq`, `timestamp`, `from_state`, `to_state`, `event`, `step`, `action`, `fingerprint`, `usage{input_tokens, output_tokens, cost_usd}`, `detail`.
- Felder von `RunResult`:
  - Aufgabe.
  - Endzustand (`ERFOLG`, `BRAUCHT_INPUT`, `FEHLGESCHLAGEN`, `ABGEBROCHEN`), Zuordnung aus `to_state` des letzten Ereignisses.
  - Endereignis (z. B. `goal_met`, `loop_detected`, `budget_exhausted`, `goal_rejected_repeatedly`).
  - Schritte.
  - Dauer in s (letzter minus erster Zeitstempel).
  - Kosten in $ als `Decimal` (Summe `usage.cost_usd`).
  - Tokens ein und aus.
  - Anzahl ausgeführter Aktionen und davon ohne Bildschirmänderung (Fingerabdruck vorher = nachher).
- Leere, kaputte oder unvollständige Dateien ohne Endzustand ergeben den Endzustand „ungültig“. Sie werden im Bericht gezählt, nie still verworfen.

### 3.2 `aggregate.py`
Zusammenfassung pro (Modell, Aufgabe) und gesamt:
- Erfolgsquote (Erfolge / Läufe).
- Dauer und Schritte: Median, Min, Max; zusätzlich nur über erfolgreiche Läufe.
- Kosten gesamt und Kosten pro erledigter Aufgabe (Summe / Erfolge, bei 0 Erfolgen „–“).
- Stillstand-Anteil (Aktionen ohne Änderung / ausgeführte Aktionen).
- Zählung der Endursachen.
- Übersprungene Läufe (Kosten) und ungültige Läufe getrennt.

### 3.3 `report.py`
Schreibt `runs.csv` (eine Zeile pro Lauf), `summary.csv` und `bericht.html`.
- Der Bericht ist eigenständig, ohne externe URLs oder CDN.
- Inhalt: 1:1-Tabelle Aufgabe × Modell, Gesamtzeile und einfache SVG-Balken für Erfolgsquote, Dauer und Kosten.

### 3.4 `series.py`
Befehle:
```
python -m click_agent eval run --tasks <ids> --models gui-owl,claude-haiku-5-5 --repeat 5 --max-total-cost 5 --out out/eval/<serie>
python -m click_agent eval report <dir>
```
- **Reihenfolge verschränkt:** Wiederholung → Aufgabe → Modell. Drift und Serverzustand wirken so gleichmäßig auf beide Modelle.
- **Eigenes Ausgabeverzeichnis pro Lauf:** `<out>/<modell>/<aufgabe>/lauf-<n>/`, gemountet als `/out`.
- **Kostendeckel fail closed:** Ein Cloud-Lauf startet nur, wenn die bisherigen Kosten plus das Budget des Laufs (`max_cost_usd` der Aufgabe) ≤ `--max-total-cost` sind. Sonst wird er als „übersprungen (Kosten)“ gezählt. So ist der Deckel nie überschreitbar.
- **Vorab-Prüfung GUI-Owl:** Der Endpoint muss erreichbar sein, jede HTTP-Antwort gilt, auch 401. Sonst Abbruch vor dem ersten Lauf mit Hinweis auf den SSH-Tunnel.
- **Fortsetzbar:** Läufe, die schon einen Endzustand haben, werden übersprungen.
- **Harter Timeout pro Lauf:** `max_seconds` + Startzeit + Puffer, danach `docker kill`.
- **Keys:** `--env-file .env` wird nur durchgereicht. Keys erscheinen nie in Logs oder Ausgaben.
- Modellfehler durch Infrastruktur (z. B. Tunnel weg) werden im Bericht getrennt erkennbar.

## 4. Sieben neue Aufgaben (`sandbox/tasks/`)
**Gemeinsam:** Muster `gnucash-porto.json`. allowed_kinds `click`, `type_text`, `key`, `wait`; keine `confirm_rules`; Budget 30 Schritte, 0,30 $, 300 s; `startup_seconds` 10; `launch` ist `/app/sandbox/gnucash/start.sh <id>`; Zielart `sqlite` auf `/out/gnucash/<id>.gnucash`.

**Format der Checks:** wie `docs/SPEC-GNUCASH.md`, Abschnitt 3 (Spalten mit `|`, Zeilen mit `;`).
- Buchungs-Checks: (a) `SELECT count(*) FROM transactions WHERE num='<Beleg>'` = `1`; (b) die Split-Abfrage wie bei Porto (`description|Datum|Kontocode|Betrag in Cent`, sortiert nach Code).

Die Aufgabentexte (`task.goal`) formulieren die Werte wie bei `gnucash-porto`, also mit Kontonummer und -name.

| id | Aufgabe | Erwartung |
|---|---|---|
| gnucash-kunde | Kunde anlegen: Kundennummer 10001, Firmenname „Bäckerei Schmidt KG“, Adresse Marktplatz 3, 90403 Nürnberg | `SELECT count(*) FROM customers` = `1`; `SELECT id, name, active FROM customers` = `10001\|Bäckerei Schmidt KG\|1`; Adresse über `addr_addr1`..`addr_addr4` verkettet `LIKE '%Marktplatz 3%90403 Nürnberg%'`, Anzahl `1` (wie bei gnucash-lieferant) |
| gnucash-konto | Neues Aufwandskonto anlegen: Kontonummer 4990, Kontoname „4990 Software-Abos“, Typ Aufwand, Elternkonto „verschiedene Kosten“ (unter Aufwendungen 2/4) | `SELECT a.code, a.name, a.account_type, p.name FROM accounts a JOIN accounts p ON p.guid=a.parent_guid WHERE a.code='4990'` = `4990\|4990 Software-Abos\|EXPENSE\|verschiedene Kosten` |
| gnucash-tanken | Tankquittung 65,00 € bar, Datum 04.11.2026, Beleg K-0816, Text „Tankquittung“, 4530 laufende Kfz-Betriebskosten gegen 1000 Kasse | `Tankquittung\|2026-11-04\|1000\|-6500;Tankquittung\|2026-11-04\|4530\|6500` |
| gnucash-miete | Miete Dezember 1.200,00 € per Bank, Datum 01.12.2026, Beleg B-2026-12, Text „Miete Dezember“, 4210 Miete und Nebenkosten gegen 1200 Bankkonto | `Miete Dezember\|2026-12-01\|1200\|-120000;Miete Dezember\|2026-12-01\|4210\|120000` |
| gnucash-privat | Privatentnahme 300,00 € aus der Kasse, Datum 05.11.2026, Beleg K-0817, Text „Privatentnahme“, 1800 Privatentnahme allgemein gegen 1000 Kasse | `Privatentnahme\|2026-11-05\|1000\|-30000;Privatentnahme\|2026-11-05\|1800\|30000` |
| gnucash-buero-vst | Bürobedarf 119,00 € brutto bar mit 19 % Vorsteuer, Datum 06.11.2026, Beleg K-0818, Text „Bürobedarf“: 4930 Bürobedarf 100,00 €, 1576 Abziehbare VSt. 19% 19,00 €, 1000 Kasse −119,00 € (Split-Buchung) | `Bürobedarf\|2026-11-06\|1000\|-11900;Bürobedarf\|2026-11-06\|1576\|1900;Bürobedarf\|2026-11-06\|4930\|10000` |
| gnucash-bankgebuehr | Bankgebühr 12,50 €, Datum 30.11.2026, Beleg B-0001, Text „Kontoführung November“, 4970 Nebenkosten des Geldverkehrs gegen 1200 Bankkonto | `Kontoführung November\|2026-11-30\|1200\|-1250;Kontoführung November\|2026-11-30\|4970\|1250` |

**Konten:** Die Nummer 4985 ist im Mandanten belegt („Werkzeuge und Kleingeräte“), deshalb 4990. Alle anderen genannten Konten sind im Mandanten vorhanden (geprüft 2026-12-10).

**Vorprüfung (2026-12-10):**
- Tanken und Privatentnahme wurden per xdotool im echten Image gebucht. Die Split-Abfrage lieferte exakt `1000|-6500;4530|6500` bzw. `1000|-30000;1800|30000`, das Datumsformat ist bestätigt.
- Die Split-Buchung geht über „Vollständig“ (mehrzeilige Ansicht).
- Die Prüfung der neuen Aufgaben wird zusätzlich gegen ein nachgebautes Schema getestet (Muster `tests/sandbox/test_gnucash_tasks.py`).

## 5. Messreihe
- 10 Aufgaben (gnucash-porto, gnucash-erloes, gnucash-lieferant plus die 7 neuen) × 5 Läufe × 2 Modelle, Deckel 5 $.
- Laufzeit grob 3–4 h. Tunnel zum GPU-Server: `ssh -N -L 8000:localhost:8000 gpu`.
- Vorher eine Probeserie: 2 Aufgaben × 1 Lauf × 2 Modelle.

## 6. Garantien bzw. Tests
- Der Kostendeckel wird nie überschritten.
- Die Reihenfolge ist verschränkt.
- Fortsetzen überspringt Läufe mit Endzustand.
- Ein Timeout ergibt `docker kill`.
- Die Vorab-Prüfung bricht bei nicht erreichbarem GUI-Owl-Endpoint vor dem ersten Lauf ab.
- Keine Keys in Ausgaben.
- Ungültige Läufe werden gezählt.
- Der Bericht enthält keine externen URLs.
- Die richtige Lösung jeder neuen Aufgabe besteht, typische Fehler scheitern.

## 7. Ergebnis Messung 1 (2026-12-19)
Messung des nachtrainierten Adapters `owl-ft` (Training: `docs/SPEC-TRAININGSDATEN.md`, Abschnitt 7) auf dem Workflow `barbuchung`.

**Validierung Einzelschritte** (val, 57 Schritte, temperature 0; Treffer = gleiche Aktion und Klick ±15 im 0–1000-Raster):

| Modell | Treffer |
|---|---|
| Basis | 12/57 |
| owl-ft | 51/57 |

**Läufe ohne Anleitung** (`--ohne-plan`, Adapter `owl-ft`, Wilson-95-%-Intervall; Aufgaben mit dem Generator, Seeds 101, 102, 104):

| Messung | Erfolge | Quote (Intervall) |
|---|---|---|
| A: neue Werte | 23/30 | 77 % (59–88 %) |
| B: zurückgehaltene Konten | 11/20 | 55 % (34–74 %) |
| D: zurückgehaltener Aufgabentext | 16/20 | 80 % (58–92 %) |
| Vergleich Basismodell auf 10 Aufgaben aus A | 0/10 | 0 % (0–28 %) |

**Korrektur (2026-12-20):** B war zunächst mit 12/20 (60 %, 39–78 %) angegeben. Ein Lauf (b-0013) buchte in die falsche Richtung (Kasse +Betrag); die damalige Prüfung verglich Beträge mit `abs()` und erkannte das nicht. Nachträglich wurden alle Läufe per Datenbank auf die Richtung geprüft: A und D sind unverändert, alle 49 erfolgreichen Vorführungen der Trainingssammlung haben die richtige Richtung.

**Fehlerklassen der 19 Fehlschläge** (nach der Korrektur 20 Fehlschläge, die Gesamtzahl der Erfolge ist 50 statt 51):
- Weg verlassen (Kontodialog statt Buchungsfenster): 7
- Schleife am Aufklapp-Pfeil im Kontenbaum: 4
- Buchungstext verändert (Abkürzung ausgeschrieben, Großschreibung, verstümmelt): 4
- Datum ausgelassen: 2
- Betrag ins Kontofeld getippt, danach Kontoanlage: 2
- Buchungsrichtung vertauscht: 1

**Nebenwirkungen:** In 4 Fehlschlägen wurden Konten angelegt. Alle erfolgreichen Läufe hatten genau 1 Buchung und 102 Konten. Die damalige Zielprüfung erkannte Nebenwirkungen nicht; daraus folgen die Zählprüfungen und die verbotenen Fenster (`docs/SPEC-LAUFKERN.md`, Abschnitt 12, und `docs/SPEC-GNUCASH.md`, Abschnitt 12).

**Abnahmeschwelle:** festgelegt am 2026-12-22 (Abschnitt 13). Messung E (Abschnitt 9) und Messung C (Abschnitt 8) sind erledigt.

## 8. Messung C: anderer Startzustand (2026-12-19)
- **Zweck:** Prüfen, ob das nachtrainierte Modell den Ablauf auch aus einem Startzustand schafft, den es in den Vorführungen nicht gesehen hat (dort immer: nur Kontenbaum, zugeklappt).
- **Generator:** `--split messung-c`, n=20, neue Werte, Konten wie im Training (ohne zurückgehaltene), Aufgabentexte aus dem Trainingspool. Verbotene Fenster und Zählprüfungen gelten unverändert.
- **Startzustände:** Sie wechseln reihum (`aufgeklappt`, `kasse-offen`, `fremdes-konto`), das ergibt 7/7/6 Aufgaben. Der Startzustand wird über den `launch`-Befehl gesetzt (`start.sh <id> <startzustand>`) und in der Aufgaben-Zeile vermerkt. Mechanik und Definition der Zustände: `docs/SPEC-GNUCASH.md`, Abschnitt 13.
- **Auswertung:** wie A, B und D (Treffer, Quote, Wilson-95-%-Intervall), zusätzlich je Startzustand. Messung C lief noch mit der Zielprüfung ohne Richtungsprüfung; sie wird deshalb zusätzlich per Datenbank nach Buchungsrichtung ausgewertet, nicht wiederholt.

**Ergebnis (2026-12-20):** Adapter `owl-ft`, ohne Anleitung, n=20 (Seed 103): **0/20** (Wilson-95 %: 0–16 %).

| Startzustand | Erfolge | Fehlerbild |
|---|---|---|
| aufgeklappt | 0/7 | 6× Abbruch durch verbotenes Fenster („Konto bearbeiten“ bzw. „Neues Konto“), 1× Schleife |
| kasse-offen | 0/7 | 3× alle Felder richtig außer dem Datum (Jahr verfälscht, z. B. 2280); 3× Abbruch durch verbotenes Fenster „Neues Konto“; 1× keine Buchung |
| fremdes-konto | 0/6 | Buchung im Register des falschen Kontos (4910) wie in der Kasse, das falsche Konto wird nicht erkannt; Beträge teils in falschen Feldern |

- **Deutung aufgeklappt:** Die Klickziele aus dem gelernten Weg passen nicht zum veränderten Baum.
- **Deutung kasse-offen:** Vermutete Ursache für das verfälschte Datum: Der Klick ins bereits markierte Datumsfeld hebt die Markierung auf, der Text wird ins vorhandene Datum eingefügt statt es zu ersetzen.
- **Schutz:** Der Schutz vor verbotenen Fenstern griff 9×. Es wurde kein Konto angelegt (3 Kontoentwürfe aus geöffneten Dialogen).
- **Richtungsprüfung:** Die Auswertung per Datenbank nach Buchungsrichtung ist ohne Einfluss, weil kein Lauf die übrigen Prüfungen erfüllte.
- **Folgerung:** Das Nachtraining hat einen festen Weg ab einem Startzustand gelernt, nicht den Ablauf unabhängig vom Startzustand. Für die zweite Trainingsrunde: Vorführungen aus wechselnden Startzuständen (aufgeklappter Baum, Kasse offen, falsches Konto offen, jeweils inkl. Schließen bzw. Wechseln), robuste Datumseingabe, dazu die Fehlerklassen aus Messung 1 (Abschnitt 7) und die vertauschte Richtung.

## 9. Ergebnis Messung E: Regression (2026-12-20)
11 ältere Aufgaben (10 GnuCash-Aufgaben aus der Messreihe, Taschenrechner), je 3 Läufe ohne Anleitung, Adapter `owl-ft` gegen Basismodell.

**Hinweis (2026-12-21):** Bei temperature 0 waren die 3 Läufe je Aufgabe identisch. Wiederholungen bringen keine neue Information; E und andere Messungen laufen künftig nur 1-mal.

| Aufgabe | owl-ft | Basismodell |
|---|---|---|
| Taschenrechner | 3/3 | 3/3 |
| Bankgebühr | 3/3 | 0/3 |
| Miete | 3/3 | 0/3 |
| Tanken | 3/3 | 0/3 |
| Porto | 0/3 | 0/3 |
| Erlös | 0/3 | 0/3 |
| Büro mit Vorsteuer | 0/3 | 0/3 |
| Privatentnahme | 0/3 | 0/3 |
| Konto anlegen | 0/3 | 0/3 |
| Kunde anlegen | 0/3 | 0/3 |
| Lieferant anlegen | 0/3 | 0/3 |
| **Gesamt (von 33)** | **12** | **3** |

- **Deutung:** Keine Verschlechterung beim Taschenrechner. Der gelernte Ablauf überträgt sich auf gleichartige Barbuchungen mit anderen Konten. Abläufe, die nicht trainiert wurden, schafft ohne Anleitung keines der Modelle.
- **Porto:** Bei dieser anders formulierten Aufgabe buchte das nachtrainierte Modell alle Felder richtig, aber in allen 3 Läufen in die vertauschte Richtung (Kasse +8,50), in einem Lauf zusätzlich ein neues Konto.
- **Folge:** Richtungsprüfung in der Zielprüfung (`docs/SPEC-GNUCASH.md`, Abschnitt 12). Die zweite Trainingsrunde soll die vertauschte Richtung als Fehlerklasse berücksichtigen.

## 10. Messung C2 (Lauf 2, 2026-12-21)
- **Zweck:** Generalisierung auf Startzustände, die in keiner Trainingsrunde vorkamen. Messung C ist nach Training 2 dafür nicht mehr geeignet, weil Training 2 die dort gemessenen Zustände enthält.
- **Generator:** `--split messung-c2`, n=20, Zustände reihum (`bank-offen`, `zwei-register`, `kasse-journal`, `teilweise-aufgeklappt`), je 5 Aufgaben. Definition der Zustände: `docs/SPEC-GNUCASH.md`, Abschnitt 13. Beim Split `training` sind sie gesperrt.
- **Auswertung:** wie Messung C (Treffer, Quote, Wilson-95-%-Intervall), zusätzlich je Startzustand.
- **Ergebnis:** entfällt; die Messung mit den Adaptern aus Training 2 bis 4 wurde nicht durchgeführt (`docs/BERICHT.md`).

## 11. Vergleich mit Sonnet 5.5 (Messung A, 2026-12-21)
- **Aufbau:** Dieselben 30 A-Aufgaben (Generator-Split `messung-a`, Seed 101, Werte identisch mit Messung 1), Sonnet 5.5 ohne Plan.
- **Budget:** je Aufgabe 2,00 $ und 600 s, höchstens 30 Schritte wie lokal; Gesamtdeckel 20 $, fail closed. Der bisherige Deckel von 0,30 $ brach Sonnet mitten in der Aufgabe ab.
- **Kennzahlen:** Erfolg = Exit 0 und richtige Buchungsrichtung per Datenbank. Dauer aus den Ereigniszeitstempeln, ohne rund 15 s Containerstart.

| | Sonnet 5.5 (ohne Plan) | lokal `owl-ft` |
|---|---|---|
| Erfolge | 28/30 | 23/30 |
| Wilson-95 % | 79–98 % | 59–88 % |
| Dauer (Median) | 40 s | 98 s |
| Schritte | 9 | 17 |
| Kosten gesamt | 1,89 $ | – |
| Kosten je Erfolg | 0,067 $ | Rechnung mit Annahmen in `docs/BERICHT.md` |

- **Fehlerursache Sonnet:** Beide Fehlschläge hatten die Großschreibung „Nicht“ im Buchungstext (beide Modelle tippten sie selbst groß; die Autovervollständigung von GnuCash stellte beim Korrekturversuch das gespeicherte große N wieder her); die Buchung war sonst richtig. Dieselben zwei Aufgaben scheiterten auch lokal.
- **Hybrid (Abschätzung aus denselben Aufgaben):** 28/30. Sonnet-Kosten nur für die 7 lokal gescheiterten Aufgaben: 0,51 $ (0,018 $ je Erfolg). Das setzt voraus, dass der Misserfolg erkennbar ist.
- **Bericht:** `docs/BERICHT.md`.

## 12. Messregeln (2026-12-22)
**Lokale Messungen laufen nacheinander** (1 Lauf gleichzeitig).
- **Beleg:** 5 Aufgaben mit gleichem Aufgabentext: parallel (3 gleichzeitig) 0/5, nacheinander 4/5. In allen 5 Paaren wich die Aktion bei identischem Bildschirm und temperature 0 ab. Die 5 waren gezielt aus den gescheiterten Läufen ausgewählt, der Unterschied ist deshalb überzeichnet.
- **Bisherige Messungen:** Messung A, B und D mit `owl-ft` und der Sonnet-Vergleich liefen nacheinander, Messung A mit `owl-ft2` und `owl-ft3` sowie der Kurztest `owl-ft4` mit bis zu 3 gleichzeitig. Der nacheinander wiederholte Kurztest `owl-ft4` ergab 1/6.

**Hauptmaßstab: Die Buchung ist am Ende richtig (Datenbank).**
- Geprüft werden Datum, Beleg, beide Konten, Betrag, Richtung, genau 1 Buchung und 102 Konten.
- Beim Buchungstext sind Abweichungen in Groß-/Kleinschreibung und ausgeschriebene Abkürzungen zulässig, andere Abweichungen nicht.
- Nach diesem Maßstab ergibt Messung A mit `owl-ft` 25/30, mit Sonnet 5.5 30/30.
- Die strenge Quote (exakter Text) wird weiter angegeben.

## 13. Abnahmeschwelle und Endmessung (2026-12-22)
- **Abnahmeschwelle:** mindestens 28/30 richtig (Hauptmaßstab) und keine falsche Buchung als Erfolg gemeldet.
- **Endmessung:** `owl-ft`, Commit 37a7935, 30 neue Aufgaben (Seed 202), nacheinander: 29/30 richtig und zeichengenau. Schwelle erfüllt. Details: `docs/BERICHT.md`, Abschnitt 3a.
