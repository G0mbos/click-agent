# Spezifikation: Planer, Plan schrittweise ausführen (M3d, Baustein 17)
Version 1.5 · Stand 2026-12-22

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
- Nahtstellen für die Decider-Auswahl mit Plan:
  - `cli.decider_for_task(model, taskfile, task_path, claude, gui_owl)`
  - `ui.plan.decider_for_run(run_plan, tasks_dir, claude, gui_owl)`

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
- Der Ausführer bekommt als Aufgabe nur den Schritttext. Der lautet „Click on {target}.“ bzw. „Double-click on {target}.“. Der Verlauf bleibt unverändert, das Gesamtziel erreicht den Ausführer nicht.
- Der zurückgegebene Klick bekommt `count` aus dem Plan (1 oder 2) und `button="left"`. Punkt und usage kommen vom Ausführer.
- Liefert der Ausführer `request_input`, wird es unverändert durchgereicht: Die Eskalation an den Menschen bleibt möglich.
- Jede andere Aktionsart, auch `Finish`, wird zum Entscheidungsfehler. Er trägt die usage des Ausführers, damit die Kosten gezählt werden, und nennt die erwartete und die gelieferte Art. Text: „Plan <name>, Schritt i/n: erwartet wurde click, geliefert wurde <art>“. Danach wird der Schritt wiederholt, `max_consecutive_faults` greift.
- Wirft der Ausführer selbst einen Entscheidungsfehler, wird dieser weitergereicht.

## 5. Planende
- Nach dem letzten Schritt gibt der `PlanDecider` selbst `Finish` zurück, mit `usage` null und `claimed="success"`. Die Begründung lautet „Plan <name>, Ende“, die reason „Plan <name> vollständig ausgeführt“.
- Danach läuft die normale Zielprüfung.
- Schlägt sie fehl, gelten die bestehenden Regeln (`goal_not_met`, `max_goal_rejections`).

## 6. Planformat
- Datei: YAML pro Programm unter `sandbox/plans/<programm>.yaml`.
- Die oberste Ebene ist `plans:` (Name → Plan).
- Ein Plan hat
  - `description`,
  - `placeholders` (Name → Typangabe, z. B. `betrag: Geldbetrag`, `datum: Datum TT.MM.JJJJ`, `konto: Kontonummer`),
  - `steps` (mindestens ein Schritt).
- Ein Schritt hat das Feld `kind` und je nach Art ein weiteres Feld:
  - `click` / `double_click` mit `target`,
  - `type_text` mit `text`,
  - `key` mit `keys` als Akkord-Liste, z. B. `[ctrl, i]`,
  - `wait` mit `seconds`.
- Validierung mit Pydantic, `extra` verboten.
- Die YAML-Datei wird sicher geladen; Tags wie `!!python/object` werden abgelehnt.
- Die Aufgabendatei (`taskfile.py`, `TaskFile`) bekommt das optionale Feld `plan` (`TaskPlan`) mit `file`, `name` und `values`. Ohne `plan` verhält sich alles wie bisher.
  - `file` ist nur ein Dateiname nach dem Muster `^[a-z0-9-]+\.yaml$`, ohne Pfad und ohne `..`.
  - Gesucht wird im Ordner `plans` neben dem Ordner `tasks`, also `sandbox/plans/`.
- Fehlermeldungen beim Laden:
  - Fehler in einem Schritt nennen ihn 1-basiert: „Plan <name>, Schritt N: …“.
  - Mehrere Namen stehen sortiert, getrennt mit „, “.
  - Pydantic-Probleme: „Plandatei ungültig (<datei>): <feldpfad>: <text>“, mehrere getrennt mit „; “. Nie Eingabewerte.
- Ablehnung vor dem Start (fail closed): Schon `load_task_file` prüft den Plan. Abgelehnt wird bei
  - fehlender Datei,
  - ungültigem YAML,
  - Validierungsfehler,
  - unbekanntem Plannamen,
  - nicht deklariertem Platzhalter,
  - fehlendem Wert,
  - einem Wert in `values`, der nicht deklariert ist.

## 7. Platzhalter und Datenschutz
- Syntax `{name}` mit `name` nach dem Muster `[a-z_][a-z0-9_]*`. Platzhalter stehen nur in `text` und `target`.
- Strenge Prüfung (fail closed): Ein Tippfehler im Plan darf nicht unbemerkt als Text in das Zielprogramm eingegeben werden. Jede dieser Verletzungen ist ein `PlanError`:
  - Jeder Klammerausdruck `{…}` in `text` oder `target` muss ein in `placeholders` deklarierter Platzhalter mit gültigem Namen sein. Ungültig sind z. B. `{Betrag}`, `{}`, `{a-b}` und nicht deklarierte Namen.
  - Ungültige Namen in `placeholders`, auch wenn der Platzhalter ungenutzt ist.
  - Einzelne Klammern ohne Gegenstück (`{`, `}`, `{abc`) sowie doppelte oder verschachtelte Klammern (`{{a}}`).
  - Ein leerer Platzhalterwert, auch bei ungenutztem Platzhalter.
- Es gibt keinen Escape-Mechanismus. Wörtliche geschweifte Klammern sind in Planschritten nicht möglich.
- Die Ersetzung läuft genau einmal: Ein Wert mit `{x}` bleibt wörtlich stehen.
- Die Werte werden lokal im Harness eingesetzt.
- Fehlermeldungen nennen Namen, aber nie Werte, denn die Werte sind echte Daten.
- Pläne enthalten nur Platzhalter, nie echte Werte.
- Pläne entstehen auf einem Testmandanten mit erfundenen Daten. Wie sie entstehen, ist nicht Teil dieses Bausteins (siehe Abschnitt 14).

## 8. Rückmeldung an den Ausführer
- Beispiel für einen Schritttext: „Double-click on the account 1000 Kasse in the account tree.“ Der genaue Wortlaut steht in Abschnitt 4.
- Der Schritttext ist Englisch wie bei den übrigen GUI-Owl-Notizen.

## 9. Modellwahl
- Es gibt keine eigenen Modellnamen.
- Hat die Aufgabendatei einen `plan`, umhüllt der Harness das gewählte Modell automatisch mit dem `PlanDecider`. Das gilt für CLI-Lauf, Messreihe (`eval`) und Demo-UI; `build_decider` bekommt dafür den optionalen Parameter `plan`. `ModelChoice` bleibt unverändert.
- Übergangslösung in der Demo-UI bis zur Zuordnung von Freitext zu Plänen (Baustein 19):
  - Plan-Vorlage mit unverändertem Ziel-Text: Lauf mit Plan (`PlanDecider`).
  - Von Hand geänderter Text (nicht verifiziert): Lauf ohne Plan mit dem normalen Decider.
- Mit und ohne Plan vergleicht man über zwei Aufgabendateien, z. B. `gnucash-porto` und `gnucash-porto-plan`.

## 10. Aufzeichnung
- Direkt ausgeführte Schritte erscheinen im Verlauf wie andere Aktionen.
- Die `rationale` nennt die Schrittnummer (1-basiert):
  - Direkte Schritte (Tasten, Text, `wait`): „Plan <name>, Schritt i/n“, z. B. „Plan barbuchung, Schritt 5/18“.
  - Klick-Schritte: „Plan <name>, Schritt i/n: <Begründung des Ausführers>“. Ist diese leer, nur „Plan <name>, Schritt i/n“.

## 11. Grenzen
- Der Plan setzt einen festen Startzustand voraus (frisch geladener Mandant).
- Unerwartete Dialoge sind nicht abgedeckt; dann greifen Zyklus-Erkennung, Budgets und Rückfrage.
- Es gibt keine Verzweigungen im Plan.
- Bekannte Kleinigkeit: Bei einem fehlerhaften Schritt hängt Pydantic zusätzlich „…steps: Tuple should have at least 1 item after validation“ an. Harmlos, bleibt vorerst.

## 12. Randfälle und Tests (je ein Test)
- Schrittzählung: Der Schrittindex rückt nur bei `executed` und `no_progress` vor.
- Stillstand: `denied`, `decision_error` und `goal_not_met` wiederholen den Schritt.
- Direkte Schritte rufen den Ausführer nicht auf.
- Klick-Schritte geben nur den Schritttext weiter.
- Falsche Aktionsart wird zum Entscheidungsfehler.
- `Finish` vom Ausführer bei einem Klick-Schritt führt zum Entscheidungsfehler.
- `request_input` wird durchgereicht.
- Doppelklick bekommt `count=2`.
- Nach dem letzten Schritt kommt `Finish`.
- Platzhalter werden eingesetzt.
- Fehlender Wert oder nicht deklarierter Platzhalter führt zur Ablehnung vor dem Start.
- Unbekannter Planname führt zur Ablehnung.
- Ungültige oder nicht deklarierte Klammerausdrücke (`{Betrag}`, `{}`, `{a-b}`) führen zu `PlanError`.
- Einzelne und doppelte Klammern (`{`, `}`, `{abc`, `{{a}}`) führen zu `PlanError`.
- Ungültige Namen in `placeholders` führen zu `PlanError`, auch bei ungenutztem Platzhalter.
- Leerer Platzhalterwert führt zu `PlanError`, auch bei ungenutztem Platzhalter.
- UI mit geändertem Ziel-Text läuft ohne Plan, mit unverändertem Text mit Plan.
- Die Plan-Aufgabe hat einen eigenen Titel (siehe Abschnitt 13).
- Pfadausbruch bei `file` (`../`, Unterordner, absolute Pfade) wird abgelehnt.
- Unsicheres YAML wird abgelehnt.
- Fehlermeldungen enthalten keine Werte.
- Fehlermeldungen nennen den fehlerhaften Schritt 1-basiert.
- Leere Begründung des Ausführers bei einem Klick-Schritt ergibt nur „Plan <name>, Schritt i/n“.
- YAML-Validierung.
- Aufgabe ohne Plan verhält sich unverändert.
- Pro Einstieg (CLI, eval, UI): Eine Aufgabe mit Plan erzeugt einen `PlanDecider`.
- Property-Test: Bei jeder Folge von Ausgängen ist der Schrittindex gleich der Anzahl der Einträge mit `executed` oder `no_progress`, begrenzt auf die Planlänge.
- Property-Test: Werte mit beliebigem Text landen wörtlich im Ergebnis.

## 13. Erster Plan
- `barbuchung` in `sandbox/plans/gnucash.yaml`, mit den Platzhaltern `kasse`, `kasse_nr`, `datum`, `beleg`, `text`, `konto`, `betrag`.
- Schrittfolge: Strg+I, `{kasse}`, Return, Shift+Tab, Return, `{kasse_nr}`, Return, `{datum}`, Tab, `{beleg}`, Tab, `{text}`, Tab, `{konto}`, Tab, Tab, `{betrag}`, Return.
- Das sind 18 Schritte, nur Tasten und Texteingaben, kein Klick. Bei Bedarf kommen `wait`-Schritte dazu.
- In der Sandbox geprüft: Die Folge erfüllt die SQLite-Prüfungen von `gnucash-porto`.
- Schritte 1–7:
  - „Konto suchen“ springt zum Konto und klappt den Baum auf.
  - Die Tippsuche im Baum setzt den Fokus.
  - Return öffnet das Register.
  - Enter direkt nach dem Sprung würde die oberste Zeile öffnen.
- Die zwei Tabs nach dem Konto führen über die Spalte „Empfangen“ zur Spalte „Ausgabe“.
- Aufgabe dazu: `sandbox/tasks/gnucash-porto-plan.json`, gleiches Ziel wie `gnucash-porto`, aber eigener Titel „GnuCash: Porto bar buchen (Plan)“ (Pflicht, geprüft im Vertragstest).
- Regel für weitere Pläne: Tastatur vor Maus. Klick-Schritte nur, wo es keinen Tastenweg gibt.

## 14. Ausblick (nicht Teil dieses Bausteins)
Zielbild: Für GUI-Owl wird immer ein Plan genutzt; existiert keiner, wird einer erstellt. Reihenfolge der Bausteine: 17 Ausführen → 19 Zuordnen → 18 Erstellen.

**Baustein 19 (Zuordnen):**
- Freitext des Nutzers wird lokal einem vorhandenen Plan zugeordnet und die Platzhalterwerte werden bestimmt, mit GUI-Owl als Textmodell.
- Die Werte bestätigt der Nutzer vor dem Lauf.
- Zuordnung und Werte bleiben lokal.

**Baustein 18 (Erstellen):** Claude erhält nur die lokal anonymisierte Aufgabe, nie echte Daten. Geplante Stufen:
1. Recherche von Anleitungen im Internet (Handbuch, Foren).
2. Entwurf mit Platzhaltern.
3. Probelauf auf dem Testmandanten, danach speichern.
4. Korrektur.

Ein Plan gilt erst nach einem erfolgreichen Prüflauf als geprüft. Geprüfte Pläne werden wiederverwendet.

## 15. Fester Auftragssatz (2026-12-22)
**Feld und Prüfung:**
- Der Plan (`planfile.Plan`) bekommt das optionale Feld `auftrag: str | None = None`: ein Satz mit Platzhaltern `{name}`. Leerer oder nur aus Leerraum bestehender Text ist ungültig.
- Beim Validieren des Plans gelten dieselben Platzhalterregeln wie bei `checks.equals` (`template_names`): nur deklarierte Platzhalter, keine losen geschweiften Klammern.
- Zusätzlich müssen alle deklarierten Platzhalter im Satz vorkommen, sonst Fehler (kein Wert geht still verloren).
- Fehlermeldungen nennen Namen, nie Werte.

**Laden und Lauf:**
- `load_plan` füllt den Satz mit `fill` (genau eine Ersetzung, Werte wörtlich) und legt ihn in `ResolvedPlan.auftrag: str | None = None` ab.
- `taskfile.task_for_run(taskfile: TaskFile, task_path: Path, *, ohne_plan: bool) -> Task` liefert mit `ohne_plan=True` und vorhandenem Auftragssatz eine Kopie von `taskfile.task`, bei der nur `goal` durch den gefüllten Satz ersetzt ist. In allen anderen Fällen (`ohne_plan=False`, kein Plan, kein Auftragssatz) liefert sie `taskfile.task` unverändert.
- Der CLI-Lauf (`_run_task_logged`) übergibt diese Aufgabe an den Runner. Das gilt für alle Modelle.
- Mit Plan (Datensammlung) bleibt der ursprüngliche Aufgabentext, weil Export und Filter B den gleichen Text verlangen und die Formulierungen im Training wechseln sollen.

**Kompatibilität:**
- Pläne ohne `auftrag` verhalten sich wie bisher.
- Geschriebene Plandateien enthalten kein `auftrag: null` (bisherige Ausgaben bleiben byte-gleich).

**Pläne mit Auftragssatz:**
- `sandbox/plans/barbuchung-nutzer.yaml` und die drei Startzustands-Pläne bekommen als `auftrag` wörtlich den ersten Trainingssatz aus `sandbox/plans/vorlagen/barbuchung-auftraege.yaml` („Erfasse eine Barzahlung aus der Kasse (1000) über {betrag} € …“).

**Grenze:**
- Die Werte müssen vorher bekannt und bestätigt sein (Zuordnen, `docs/SPEC-ZUORDNEN.md`).
- Messung D (andere Formulierung) prüft mit Auftragssatz nicht mehr das Modell. Für diesen Zweck wird ein Plan ohne `auftrag` verwendet.

## 16. Buchungstext angleichen (2026-12-22)
**Anlass:**
- `owl-ft` schreibt in Freitextfeldern Abkürzungen aus („Betriebsausgaben“ statt „Betriebsausg.“), beide Modelle tippen Wörter teils groß („Nicht“).
- Die Buchung stimmt, die zeichengenaue Zielprüfung lehnt sie ab.

**Feld und Prüfung:**
- `Placeholder.angleichen: bool = False`.
- `angleichen` ist nur bei Platzhaltern ohne `format` erlaubt, sonst Validierungsfehler.
- Geschriebene Plandateien enthalten das Feld nur, wenn es `true` ist.
- In den vier Plänen `sandbox/plans/barbuchung-nutzer*.yaml` ist es beim Platzhalter `text` gesetzt, sonst nirgends.
- `load_plan` legt die Werte dieser Platzhalter in `ResolvedPlan.angleichen: tuple[str, ...] = ()` ab (Reihenfolge der Platzhalter).

**Angleichung:**
- Reine Funktion `align_text(typed: str, expected: Sequence[str]) -> str` im neuen Modul `deciders/align.py`.
- Sie liefert den ersten Wert aus `expected`, zu dem `typed` als Ganzes passt, sonst `typed` unverändert.
- `typed` passt, wenn es sich vom Wert nur so unterscheidet:
  1. Groß-/Kleinschreibung.
  2. Abkürzungen (mindestens 3 Buchstaben direkt gefolgt von einem Punkt) sind ausgeschrieben: gleicher Wortanfang, danach mindestens ein weiterer Buchstabe, kein Punkt. Gilt auch vor einem Bindestrich („Repräs.-“ → „Repräsentations-“).
  3. „u.“ als eigenes Wort ist als „und“ geschrieben.
- Alles andere passt nicht: fehlende, zusätzliche oder andere Wörter, andere Satzzeichen, Ziffern oder Leerzeichen, umgekehrte Richtung (Modell kürzt ab), verstümmelte Wörter („Buchenkosten“ statt „Buchführungskosten“).

**Decider und Einbau:**
- `AlignDecider` (gleiches Modul) umhüllt einen `Decider`. Er ersetzt nur bei `TypeText` den Text; die usage bleibt gleich.
- Hat sich der Text geändert, endet die Begründung (`rationale`) mit dem Hinweis „(Text an Vorgabe angeglichen)“, damit die Korrektur in den Ereignissen sichtbar ist.
- Fehler des inneren Deciders gehen unverändert durch.
- `decider_for_task` umhüllt mit `ohne_plan=True` den Decider, wenn der Plan Werte zum Angleichen hat, innerhalb des `TraceDecider`. Das gilt für alle Modelle.
- Mit Plan (Datensammlung) oder ohne solche Werte ändert sich nichts. Training und Export sind nicht betroffen.

**Grenze:**
- Die Zielprüfung bleibt zeichengenau.
- An abgekürzten Stellen genügt derselbe Wortanfang, deshalb wird auch „Betriebsausgleich“ zu „Betriebsausg.“ angeglichen. Gebucht wird immer der bestätigte Vorgabetext; der Modellfehler ist dann nur am Hinweis „(Text an Vorgabe angeglichen)“ erkennbar.
- In Messungen werden angeglichene Läufe getrennt ausgewiesen.
- Außerhalb der abgekürzten Stellen wird nur Groß-/Kleinschreibung und „u.“/„und“ angeglichen; andere inhaltliche Fehler bleiben sichtbar.
