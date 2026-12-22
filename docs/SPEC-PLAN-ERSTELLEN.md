# Spezifikation: Plan erstellen, Claude erstellt Pläne aus lokal anonymisierten Aufgaben (M3d, Baustein 18)
Version 1.1 · Stand 2026-12-14

**Grundlagen:**
- Planer, Planformat, Platzhalter: `docs/SPEC-PLANER.md`.
- Zuordnen von Freitext zu Plänen, Normalisierung, Prüfabfragen: `docs/SPEC-ZUORDNEN.md`.
- Claude-Adapter und Kostenregeln: `docs/SPEC-CLAUDE-ADAPTER.md`.
- Aufgabendatei und Zielprogramm: `docs/SPEC-GNUCASH.md`; Aufgaben der Messreihe: `docs/SPEC-MESSREIHE.md`.

## 1. Ziel
- Findet das Zuordnen (Baustein 19) für eine Aufgabe keinen passenden Plan, erstellt Claude einen neuen Plan mit Platzhaltern.
- Claude sieht nie echte Werte.
- Bewusst ohne Knowledge Base und ohne Web-Recherche: Geprüft wird, ob das Vorwissen von Claude plus Probelauf und Korrektur ausreicht.
- Knowledge Base und Web-Recherche (bisher Stufe 1 im Ausblick von SPEC-PLANER Abschnitt 14) sind zurückgestellt, bis die Messung (Abschnitt 8) zeigt, dass es ohne nicht reicht.

## 2. Ablauf
1. **Eingabe:** Der Nutzer tippt Freitext. Zuerst läuft das Zuordnen (Baustein 19). Passt ein Plan, geht es wie bisher weiter. Nur ohne passenden Plan folgt Schritt 2.
2. **Anonymisieren** (Abschnitt 3), lokal.
3. **Freigabe** (Abschnitt 4) des anonymisierten Textes.
4. **Entwurf** durch Claude (Abschnitt 5).
5. **Probelauf** mit Beispielwerten und bis zu 3 Korrekturrunden (Abschnitt 6).
6. **Speichern** nach Freigabe (Abschnitt 7).
7. **Echter Lauf:** GUI-Owl führt den gespeicherten Plan rein lokal mit den Werten des Nutzers aus. Die Werte werden vorher wie in Baustein 19 bestätigt.

## 3. Anonymisieren (lokal)
- GUI-Owl (Textmodell, structured outputs wie in Baustein 19) nennt die konkreten Werte im Freitext: Datum, Betrag, Namen, Nummern. Je Wert gibt es einen Platzhalternamen und einen Typ (`datum`, `betrag` oder `text`).
- Der Harness ersetzt die Werte im Text durch `{name}`.
- Die Werte bleiben nur lokal gespeichert, für den späteren echten Lauf. Sie stehen nie im Repo, nie im Log und gehen nie an Claude.

**Nachprüfung durch den Harness, fail closed:**
- Kein gefundener Wert darf im anonymisierten Text noch vorkommen.
- Platzhalternamen sind gültig: Kleinbuchstaben, Ziffern, Unterstrich, Beginn mit einem Buchstaben.
- Jeder Platzhalter kommt im anonymisierten Text vor.
- Bei einem Verstoß endet die Erstellung mit einer festen Fehlermeldung. Nichts geht an Claude.
- GUI-Owl nicht erreichbar oder ungültige Antwort: Abbruch (fail closed).

**Hinweis:** Verbleibende Ziffernfolgen im anonymisierten Text werden dem Nutzer markiert.

## 4. Freigabe vor dem Senden
- Der Nutzer sieht den anonymisierten Text, die gefundenen Werte und die Hinweise und bestätigt ausdrücklich.
- Erst dann geht der Text an Claude. Grund: Daten nach außen brauchen eine Bestätigung (CLAUDE.md, harte Regeln).

## 5. Entwurf durch Claude
- Modell: Sonnet 5.5, zur Fehlersuche Haiku 5.5.
- Eingabe: der anonymisierte Text und der Programmname.
- Ausgabe: ein Plan im bestehenden Planformat (`planfile`), Prüfabfragen (`checks`) und Beispielwerte für alle Platzhalter.
- Die Antwort ist strukturiert und wird mit Pydantic validiert. Ungültig ergibt fail closed.

**Regeln für den Entwurf:**
- Der Plan verwendet alle Platzhalter der Aufgabe.
- Zusätzliche Platzhalter sind nur mit `vorgabe` erlaubt.
- Prüfabfragen sind nur lesende SELECT-Abfragen mit gebundenen Parametern (`:name`), ausgeführt wie bisher read-only (`mode=ro`, `query_only`).
- Die Beispielwerte durchlaufen dieselbe Normalisierung (`datum`, `betrag`) wie echte Werte.
- Wie bisher gilt: Tastatur vor Maus (SPEC-PLANER Abschnitt 13).

## 6. Probelauf und Korrektur
- GUI-Owl führt den Plan über den Planer (Baustein 17) in einer frischen Sandbox auf dem Testmandanten aus, mit den Beispielwerten von Claude.
- Nie mit den Werten des Nutzers. Grund: Screenshots des Probelaufs gehen bei der Korrektur an Claude, echte Werte wären darauf sichtbar.
- **Erfolg:** alle Prüfabfragen des Entwurfs sind erfüllt.
- **Scheitert der Lauf:** Claude bekommt den Plan, den gescheiterten Schritt, den Endgrund, das Ergebnis der Prüfabfragen und den letzten Screenshot und liefert einen korrigierten Plan.
- Höchstens 3 Korrekturrunden.
- Kostendeckel pro Planerstellung (Claude-Aufrufe): 1,00 $. Wird er erreicht, endet die Erstellung als gescheitert (fail closed).
- Claude darf Screenshots des Testmandanten sehen (Testdaten, keine echten Daten).

**Präzisierung:**
- Ein Plan aus Tastaturschritten läuft meist bis zum Ende durch; ob er stimmt, zeigt erst die Zielprüfung. Darum bekommt Claude bei der Korrektur zusätzlich je Prüfabfrage Soll und Ist.
- **Soll/Ist:** Die GnuCash-Datei des Probelaufs liegt im Ausgabeordner auf dem Rechner. Der Harness führt die Prüfabfragen des Entwurfs dort read-only aus (`mode=ro`, `query_only`, gebundene Parameter).
- **SQLite-Authorizer:** Die Prüfabfragen laufen zusätzlich mit einem Authorizer, der u. a. `ATTACH`, `VACUUM INTO` und `PRAGMA query_only=OFF` verweigert.
- **Schlussbild:** Jeder Lauf speichert vor dem Beenden des Programms einen Screenshot `/out/<aufgaben-id>-ende.png`. Er geht bei der Korrektur an Claude. Danach muss das Docker-Image neu gebaut werden.
- **Probelauf per `docker run`:** Die erzeugte Aufgabendatei und Plandatei werden read-only in den Container gemountet (an die Stellen von `sandbox/tasks` und `sandbox/plans`). Das Image bleibt sonst unverändert.

## 7. Speichern
- Der Nutzer sieht den geprüften Plan (Schritte, Platzhalter, Prüfabfragen) und gibt ihn frei.
- Gespeichert werden zwei Dateien:
  - `sandbox/plans/<name>.yaml`: der Plan.
  - `sandbox/tasks/<name>.json`: eine Vorlage, die auf den Plan verweist, mit Programmstart, Zielpfad des Programms und den Beispielwerten.
- So findet das Zuordnen (Baustein 19) den Plan ohne Umbau über seine Vorlage.
- Existiert eine der beiden Dateien oder der Planname schon, entsteht ein Fehler. Nichts wird geschrieben oder überschrieben.
- Grund für die Abweichung vom Plankatalog über alle YAML-Dateien: Das Zuordnen kennt Pläne bisher nur über Vorlagen. So bleibt Baustein 19 unverändert.
- Für echte Läufe im Container müssen neue Pläne ins Image (neu bauen) oder gemountet werden.
- Ein Plan gilt erst nach erfolgreichem Probelauf als geprüft. Nur geprüfte Pläne werden gespeichert und wiederverwendet.
- Gescheiterte Erstellung: Nichts wird gespeichert, der Nutzer bekommt den Grund.

## 8. Bedienung, Protokollierung, Messung
**Bedienung:**
- Zuerst Kommandozeile: `python -m click_agent plan create --program gnucash "<Freitext>"`. Die Rückfragen aus Abschnitt 4 und 7 erscheinen im Terminal. Die Demo-Oberfläche folgt später.
- Für die Messung mit Testdaten aus `sandbox/tasks/` gibt es ein ausdrückliches Flag, das der Mensch beim Aufruf setzt. Es ersetzt die Freigaben und wird im Log vermerkt.

**Protokollierung:**
- Ereignisse wie bei den bisherigen Läufen.
- Geloggt werden der anonymisierte Text, die Pläne, die Kosten und die Korrekturrunden. Echte Werte werden nie geloggt.

**Messung (Akzeptanz):**
- Die Freitexte der 7 GnuCash-Aufgaben ohne passenden Plan durchlaufen den ganzen Ablauf inklusive Anonymisierung: `gnucash-bankgebuehr`, `gnucash-buero-vst`, `gnucash-erloes`, `gnucash-konto`, `gnucash-kunde`, `gnucash-lieferant`, `gnucash-miete`.
- `gnucash-privat` ist eine Barbuchung und fällt unter den vorhandenen Plan `barbuchung`.
- Danach führt GUI-Owl jeden erstellten Plan 3-mal mit den echten Testwerten aus. Als Erfolg zählt die unabhängige Zielprüfung aus der jeweiligen Aufgabendatei.
- Ausgewertet werden: Plan erstellt ja/nein, Korrekturrunden, Kosten der Erstellung, Erfolg x/3 je Aufgabe.
- Kosten der Erstellung geschätzt unter 5 $ (Sonnet). Die GUI-Owl-Läufe sind lokal ohne API-Kosten.

## 9. Abgrenzung
- Keine Knowledge Base, keine Web-Recherche, keine Demo-Oberfläche.
- Nur GnuCash.

## 10. Öffentliche Schnittstelle und Tests
Neues Modul `src/click_agent/plancreate.py`, mit Fakes testbar ohne Modell und ohne Docker:
- `anonymize(text, client, model)`: GUI-Owl (structured outputs, json_schema) nennt Werte mit Name und Typ. Der Harness ersetzt sie durch `{name}` und prüft nach (fail closed, Abschnitt 3). Ergebnis: anonymisierter Text, Werte (nur lokal), Hinweise auf verbleibende Ziffernfolgen. Fehlermeldungen nennen nie Werte.
- `draft_request(...)` und `parse_draft(...)`: Auftrag an Claude mit erzwungenem Tool `plan_entwurf` (`tool_choice`); Prüfung der Antwort nach den Regeln in Abschnitt 5.
- `correction_request(...)`: Plan, letzter erreichter Schritt, Endgrund, Soll/Ist je Prüfabfrage, Schlussbild.
- `run_checks(db, plan, werte)`: führt die Prüfabfragen read-only aus und liefert Soll und Ist.
- `probe_files(...)`: erzeugt Aufgabendatei und Plandatei für den Probelauf.
- `create_plan(...)`: Schleife Entwurf, Probelauf, bis zu 3 Korrekturen, Kostendeckel 1,00 $. Der Probelauf steckt hinter dem Protokoll `Prober`.
- `save_plan(...)`: schreibt Plan und Vorlage (Abschnitt 7).
- Kommandozeile: `python -m click_agent plan create --program gnucash "<Text>"` mit den zwei Freigaben im Terminal. `--testdaten` ersetzt die Freigaben und wird im Log vermerkt.

**Nicht automatisch getestet** (nur e2e und Messung): der echte `docker run` und das Speichern des Schlussbilds im Container.
