# Spezifikation: Planer, Plan schrittweise ausführen (M3d, Baustein 17)
Version 1.0 · Stand 2026-12-13

**Grundlagen:**
- Laufkern, `Decider`-Protokoll, Budgets, Policy: `docs/SPEC-LAUFKERN.md`.
- Aufgabendatei und Zielprogramm: `docs/SPEC-GNUCASH.md`.
- Zyklus-Erkennung: `docs/SPEC-ZYKLUS.md`.
- Befunde der Aufgabenvarianten (2026-12-11): `docs/PROTOKOLL.md`.

## 1. Anlass
- Im Experiment mit Aufgabenvarianten fehlte GUI-Owl das Programmwissen.
- Mit einem Schritt-Plan im Aufgabentext arbeitete es die Schritte ab, übersprang aber Wiederholungen (einmal Tab statt zweimal).
- Ein fehlerhafter Plan führte es zuverlässig in die Irre.
- Folge: Der Harness gibt dem Modell immer nur den aktuellen Schritt und zählt selbst mit.

**Ziel:** Bei bekannten Aufgabentypen soll das hybride System mindestens Claudes Erfolgsquote erreichen. Claude sieht dabei keine echten Daten.

## 2. Aufbau
- `PlanDecider` (neu, z. B. `src/click_agent/deciders/plan.py`) erfüllt das `Decider`-Protokoll.
- Er umhüllt einen vorhandenen Adapter, den **Ausführer** (GUI-Owl oder Claude).
- Der Laufkern bleibt unverändert.

## 3. Aktueller Schritt
- Er wird aus `DecisionContext.history` abgeleitet, ohne eigenen Zustand.
- Jeder Verlaufseintrag mit Ausgang `executed` oder `no_progress` schiebt den Plan einen Schritt weiter.
- Alle anderen Ausgänge lassen den Plan stehen: Deny, Fehler, abgelehnte Bestätigung, `goal_not_met` und so weiter. Der Schritt wird dann wiederholt.

## 4. Planschritte
Genau eine Aktion pro Schritt. Es gibt zwei Arten.

**Direkt ausgeführt, ohne Modell-Aufruf:** `type_text` (Text mit Platzhaltern), `key` (z. B. `Tab`, `Return`) und `wait`.
- Der `PlanDecider` gibt die Aktion selbst als `Decision` zurück, mit `usage` null.
- Die Policy prüft sie im Laufkern wie jede andere Aktion.
- Grund: Wiederholungen und Tipp-Inhalte sind deterministisch (Regel „deterministische Schritte vor Modell-Aufrufen“).

**Verortet durch den Ausführer:** `click` und `double_click`, mit einer Zielbeschreibung in Worten, z. B. „das Konto {konto} im Kontenbaum“.
- Der Ausführer bekommt als Aufgabe nur diesen einen Schritt, nicht das Gesamtziel.
- Er liefert die Koordinaten. Ein Doppelklick ist ein `Click` mit `count=2`; die Anzahl der Klicks setzt der `PlanDecider` gemäß dem Plan.
- Liefert der Ausführer eine andere Aktionsart als verlangt, macht der `PlanDecider` daraus einen Entscheidungsfehler. Der Schritt wird wiederholt, und die bestehende Grenze `max_consecutive_faults` greift.

## 5. Planende
- Nach dem letzten Schritt gibt der `PlanDecider` selbst `Finish` zurück, mit `usage` null.
- Danach läuft die normale Zielprüfung.
- Schlägt sie fehl, gelten die bestehenden Regeln (`goal_not_met`, `max_goal_rejections`).

## 6. Planformat
- Datei: YAML pro Programm unter `sandbox/plans/<programm>.yaml`.
- Inhalt: benannte Pläne, jeweils mit
  - Beschreibung,
  - Platzhaltern mit Typangabe (z. B. `betrag: Geldbetrag`, `datum: Datum TT.MM.JJJJ`, `konto: Kontonummer`),
  - Schrittliste.
- Ein Schritt hat das Feld `kind` (`click`, `double_click`, `type_text`, `key`, `wait`), dazu je nach Art `target`, `text`, `key` oder `seconds`.
- Validierung mit Pydantic, `extra` verboten.
- Jeder in einem Schritt verwendete Platzhalter muss deklariert sein und einen Wert haben, sonst wird der Lauf vor dem Start abgelehnt (fail closed).
- Ein unbekannter Planname wird ebenfalls vor dem Start abgelehnt.
- Die Aufgabendatei (`taskfile.py`, `TaskFile`) bekommt das optionale Feld `plan` mit `file`, `name` und `values`. Ohne `plan` verhält sich alles wie bisher.

## 7. Platzhalter und Datenschutz
- Die Werte werden lokal im Harness eingesetzt.
- Pläne enthalten nur Platzhalter, nie echte Werte.
- Pläne entstehen auf einem Testmandanten mit erfundenen Daten. Wie sie entstehen, ist nicht Teil dieses Bausteins (siehe Abschnitt 13).

## 8. Rückmeldung an den Ausführer
- GUI-Owl bekommt als Aufgabe den Schritttext, z. B. „Double-click the account 1000 Kasse in the account tree“. Vorgabe ist Englisch wie bei den übrigen GUI-Owl-Notizen; die Tests legen den Wortlaut fest.
- Dazu kommt der normale Verlauf.

## 9. Modellwahl
- Neue Varianten über `ModelChoice` bzw. CLI, z. B. `gui-owl-plan` und `haiku-plan`, aktiv nur mit Aufgaben, die einen `plan` haben.
- Der Ausführer ist wählbar; Haiku dient als billiger Prüf-Ausführer.
- Die genaue Umsetzung wird mit den Tests festgelegt.

## 10. Aufzeichnung
- Direkt ausgeführte Schritte erscheinen im Verlauf wie andere Aktionen.
- Die `rationale` nennt die Schrittnummer, z. B. „Plan barbuchung, Schritt 5/12“.

## 11. Grenzen
- Der Plan setzt einen festen Startzustand voraus (frisch geladener Mandant).
- Unerwartete Dialoge sind nicht abgedeckt; dann greifen Zyklus-Erkennung, Budgets und Rückfrage.
- Es gibt keine Verzweigungen im Plan.

## 12. Randfälle und Tests (je ein Test)
- Schrittzählung über `executed` und `no_progress`.
- Stillstand bei Deny, Fehler und `goal_not_met`.
- Direkte Schritte rufen den Ausführer nicht auf.
- Klick-Schritte geben nur den Schritttext weiter.
- Falsche Aktionsart wird zum Entscheidungsfehler.
- Doppelklick bekommt `count=2`.
- Nach dem letzten Schritt kommt `Finish`.
- Platzhalter werden eingesetzt.
- Fehlender Wert oder nicht deklarierter Platzhalter führt zur Ablehnung vor dem Start.
- Unbekannter Planname führt zur Ablehnung.
- YAML-Validierung.
- Aufgabe ohne Plan verhält sich unverändert.
- Property-Test: Bei jeder Folge von Ausgängen ist der Schrittindex gleich der Anzahl der Einträge mit `executed` oder `no_progress`, begrenzt auf die Planlänge.

## 13. Ausblick (nicht Teil dieses Bausteins)
Baustein 18 legt fest, wie Pläne entstehen. Geplante Stufen:
1. Recherche von Anleitungen im Internet (Handbuch, Foren).
2. Entwurf mit Platzhaltern.
3. Probelauf auf dem Testmandanten.
4. Korrektur.

Ein Plan gilt erst nach einem erfolgreichen Prüflauf als geprüft. Geprüfte Pläne werden wiederverwendet.
