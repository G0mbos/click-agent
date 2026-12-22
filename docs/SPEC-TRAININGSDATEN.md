# Spezifikation: Trainingsdaten für das Nachtraining (M3, Baustein 20)
Version 1.6 · Stand 2026-12-22

**Grundlagen:**
- Planer, Planformat, Platzhalter: `docs/SPEC-PLANER.md`.
- GUI-Owl-Adapter und Nachrichtenformat: `docs/SPEC-GUI-OWL-ADAPTER.md`.
- Zielprogramm GnuCash und SQLite-Zielprüfung: `docs/SPEC-GNUCASH.md`.
- Modelle und Quantisierung: `docs/RECHERCHE-MODELLE.md`.

## 1. Ziel
- GUI-Owl-1.5-8B wird auf genau einen Workflow nachtrainiert: `barbuchung` in GnuCash, der Nachbau eines BMD-Kundenablaufs mit etwa 10–18 Schritten, mit Klicks.
- Danach soll das Modell den Workflow ohne Schritt-Anleitung schaffen, nur aus der Aufgabe.
- Ablauf: zuerst die Daten (Baustein 20, diese Spezifikation), dann Training und Messung (Baustein 21, Abschnitt 7).
- Abnahmeschwelle: erst messen, dann festlegen.

## 2. Herkunftsregel (hart)
- Keine Ausgaben von Claude als Trainingsdaten für GUI-Owl (Anthropic Usage Policy, Commercial Terms).
- Trainingstexte stammen vom Nutzer, von GUI-Owl selbst (MIT-Lizenz) oder entstehen mechanisch.
- Der bestehende Plan `barbuchung` in `sandbox/plans/gnucash.yaml` wird für Trainingsdaten nicht verwendet.
- Die Herkunft steht im Plan (`quelle: nutzer`) und wird vor dem Export gefiltert.
- Echte Werte des Nutzers gehen nie an Claude und stehen nie in Logs.

## 3. Schritt 1: Vorführung aufzeichnen (umgesetzt)
- **Aufruf:** `uv run python -m click_agent record --task <id> --out <ordner>`; Optionen `--image` und `--port` (Standard 6080).
- **Sandbox-Modus `record`:** interaktives noVNC nur auf 127.0.0.1, mit Host- und Origin-Prüfung im Recorder-Server, `no-new-privileges`, ohne Umgebungsvariablen und ohne Volumes. Normale Läufe bleiben view-only.
- **Recorder:** Ein X11-RECORD-Recorder im Container zeichnet Maus und Tastatur auf und speichert bei jedem Klick ein Bild `sNNN.png`.
- **Ende:** Nach Enter im Terminal liegen `events.jsonl`, die Bilder und `schritte.txt` im Ausgabeordner. Ein vorhandener Ordner führt zum Abbruch mit Exit 2, es wird nie überschrieben. Der Container wird immer geschlossen.
- **Umwandlung in Schritte:** rein mechanisch, ohne Modell.
  - Text zusammenfassen, einschließlich BackSpace.
  - Tasten mit Modifiern (`ctrl+s`).
  - Doppelklick (höchstens 0,5 s und 4 px).
  - Scroll zusammenfassen.
- **Prüfung:** Die Aufgaben-ID wird gegen `^[a-z0-9-]+$` geprüft, ebenso die Bildnamen.

**Startzustand bei der Aufnahme (2026-12-20):**
- **Aufruf:** `record --task <id> --startzustand <zustand> --out <ordner>`; die Option ist optional. Erlaubt sind `aufgeklappt`, `kasse-offen`, `fremdes-konto` (wie `docs/SPEC-GNUCASH.md`, Abschnitt 13); jeder andere Wert führt zu Exit 2, bevor ein Container startet.
- **Container:** Das Programm startet mit dem launch-Befehl der Aufgabe plus dem Startzustand als letztem Argument (`start.sh <id> <zustand>`). Im Container lautet der Aufruf `entrypoint.sh record <id> [<zustand>]`; dort wird der Zustand ebenfalls gegen die Liste geprüft. Sonst unverändert: noVNC nur auf 127.0.0.1, keine Keys, keine Volumes, `no-new-privileges`.
- **Prüfung in der Aufnahmefunktion:** Der Startzustand wird auch in der Aufnahmefunktion selbst gegen die Liste geprüft, nicht nur in der CLI.
- **Danach** wie bisher: `schritte.txt` korrigieren und `plan from-recording --name barbuchung_nutzer_<zustand mit _>` ausführen. Plannamen enthalten keine Bindestriche (`plan from-recording` erlaubt nur `[a-z][a-z0-9_]{0,39}`): Planname = Basisplan-Name mit `_` statt `-`, dann `_`, dann der Zustand mit `_` statt `-`, z. B. `barbuchung_nutzer_kasse_offen`. `plan from-recording` bildet den Dateinamen aus dem Namen mit `_` → `-`; Ergebnis ist `sandbox/plans/barbuchung-nutzer-<zustand>.yaml` mit `quelle: nutzer`, z. B. `barbuchung-nutzer-kasse-offen.yaml`.
- **Zweite Runde:** je eine Vorführung pro Startzustand. Das Datum wird robust eingegeben: ins Feld klicken, Strg+A, tippen.

## 4. Schritt 2: `schritte.txt` korrigieren
- Pro Schritt stehen `Aktion`, `Ziel` und `Action:`.
- Der Nutzer setzt die Platzhalter `{datum}`, `{beleg}`, `{text}`, `{gegenkonto}`, `{betrag}` und korrigiert den Ablauf, z. B. Tab statt Scrollen, weil die Scrollposition wackelig ist.
- Die `Action:`-Zeilen bleiben leer.
- **Aktion `Warten`:** `Ziel:` = Sekunden, Ziffern mit optional einem Punkt oder Komma und Ziffern danach, Bereich größer 0 bis höchstens 30; sonst Fehler mit Schrittnummer. Ergibt einen Warte-Schritt im Plan.
- **Umwandlung in einen Plan:** `uv run python -m click_agent plan from-recording --schritte <datei> --vorlage sandbox/plans/vorlagen/barbuchung.yaml --name <name> [--plans-dir sandbox/plans]`.
  - Mechanisch, der Plan erhält `quelle: nutzer`.
  - Eine vorhandene Plandatei wird nie überschrieben.
  - Unbenannte Ziele und ungenutzte Platzhalter werden abgelehnt.
  - Exit 0 (Erfolg), 2 (Eingabefehler), 1 (sonstiger Fehler).
- **Klickziele** benennt der Nutzer oder GUI-Owl (Markierung `[GUI-Owl]`).
  - GUI-Owl-Vorschläge werden mechanisch ausgewählt: je Ziel mehrere Vorschläge, jeder mit 8 Prüfklicks gegen den Trefferbereich aus der Vorführung; genommen wird der Vorschlag mit den meisten Treffern.
  - Vorschläge mit Werten aus dem Beispiel (Datum, Beleg, Text) sind ausgeschlossen, weil die Werte je Lauf wechseln.
  - Bildschirmtexte bleiben in der Sprache des Programms (Deutsch).
- **Erkenntnisse für Zielnamen:**
  - Eingabezellen ausdrücklich von der Spaltenüberschrift abgrenzen („yellow entry row“).
  - Gleichnamige Knöpfe der Werkzeugleiste ausdrücklich ausschließen.
  - Nach dem Tippen des Gegenkontos 1,5 s warten (die Vorschlagsliste erscheint verzögert).
  - Nach dem Klick auf den Vorschlag 2× Tab bis zum Feld „Ausgabe“ (3× springt zu weit).

## 5. Action-Texte
- GUI-Owl formuliert sie später selbst. Bei Klick-Schritten ist das ohnehin Teil seiner Antwort; bei Tasten- und Text-Schritten beschreibt GUI-Owl den feststehenden Schritt anhand von Screenshot und Aktion.
- Eine Stichprobe wird geprüft.
- Ausweichweg bei schlechten Texten: feste Vorlagen pro Aktionsart, die der Nutzer schreibt (z. B. `Press {taste}.`, `Type the {feld}.`, `Click the {ziel}.`).

## 6. Lauf-Aufzeichnung, Generator, Filter und Trainingsformat
**Schritt 3:**
- Plan aus der korrigierten `schritte.txt` (`quelle: nutzer`), siehe Abschnitt 4 (umgesetzt).
- Trainingsbeispiele entstehen ohne die Anleitung im Prompt.

**Lauf-Aufzeichnung (umgesetzt):**
- `run --trace <ordner>` bzw. in der Sandbox `CLICK_AGENT_TRACE=1` schreibt nach `<out>/trace/`: pro Schritt `NNN.png` (Bildschirm vor der Aktion) und eine Zeile in `trace.jsonl` mit `step`, `image`, `goal`, `action`, `rationale` (Action-Text von GUI-Owl bei Klick-Schritten).
- Ein nicht leerer Ordner oder ein vorhandenes Bild führt zum Abbruch, es wird nie überschrieben. Bei Fehlern des Modells wird nichts geschrieben.
- Statt der Rohantwort werden Action-Text und Aktion gespeichert; der `<tool_call>` des Trainingsbeispiels wird mechanisch aus der Aktion gebaut.

**Generator (in Arbeit, test-first):**
- Aufruf: `uv run python -m click_agent trainingsdaten erzeugen --aufgabe sandbox/tasks/gnucash-porto-nutzer.json --auftraege sandbox/plans/vorlagen/barbuchung-auftraege.yaml --konten sandbox/plans/vorlagen/barbuchung-konten.csv --split <split> --anzahl N --seed N --out <ordner>`.
- **Aufgabentexte:** 3 für Training, 1 zurückgehalten, wörtlich vom Nutzer (`quelle: nutzer`), jeder mit allen 5 Platzhaltern.
- **Konten:** alle 35 Aufwandskonten 4xxx aus dem SKR03-Mandanten, mechanisch erzeugt. Buchungstext = Kontoname ohne Nummer. 5 Konten zurückgehalten (4190, 4520, 4930, 4955, 4970; Auswahl per `random.Random(20261216)`). Kontotext ohne `{`, `}` und `|` (`|` trennt die Spalten der Zielprüfung).
- **Werte:** Datum im Jahr 2026 (TT.MM.JJJJ), Beleg K-0001 bis K-9999 (eindeutig je Aufruf), Betrag 0,50 bis 500,00 mit Komma.
- **Splits:** `training` und `messung-a` (Trainingstexte, nicht zurückgehaltene Konten), `messung-b` (nur zurückgehaltene Konten), `messung-d` (nur der zurückgehaltene Text).
- **Ausgabe:** `tasks/<id>.json` (ID `bb-<split>-NNNN`), `plans/<plan>` als byteidentische Kopie, `werte.jsonl`. Deterministisch per Seed; ein nicht leerer Ausgabeordner führt zum Abbruch.

**Startzustände im Training (2026-12-20):**
- **Option:** `--startzustaende <liste>`, kommagetrennt, Werte aus `aufgeklappt`, `kasse-offen`, `fremdes-konto`, ohne Doppelte. Nur mit `--split training` erlaubt, sonst Exit 2.
- **Zuordnung:** Die Aufgaben wechseln reihum durch die genannten Zustände (Aufgabe 1 = erster Zustand usw.). Der Startzustand steht als letztes launch-Argument und als `startzustand` in `werte.jsonl` (wie bei `messung-c`).
- **Pläne:** Jede Aufgabe verweist auf den Plan ihres Zustands. Planname = Basisplan-Name mit `_` statt `-`, dann `_`, dann der Zustand mit `_` statt `-` (Plannamen enthalten keine Bindestriche); Datei `<basisplan>-<zustand>.yaml` im Plan-Ordner der Vorlage. Beim Basisplan `barbuchung-nutzer` also Plan `barbuchung_nutzer_kasse_offen` in der Datei `barbuchung-nutzer-kasse-offen.yaml`. Fehlt die Datei oder der Plan darin, endet der Aufruf mit Exit 2 und nichts wird geschrieben. Eine kaputte Zustandsplan-Datei ist wie eine fehlende ein Fehler (Exit 2, nichts geschrieben). Kopiert werden nur die Pläne der angefragten Zustände, in den Ausgabeordner.
- **Prüfungen:** Zielprüfungen (Prüfabfragen einschließlich Richtung und Zählungen) und `forbidden_windows` stammen immer aus der Vorlage bzw. dem Basisplan und sind für alle Zustände gleich.
- **Reproduzierbarkeit:** Ohne die Option bleibt die Ausgabe byte-gleich wie bisher (Training 1 und Messungen A–E).
- **Option `--ein-plan`:** nur zusammen mit `--startzustaende`, sonst Exit 2. Alle Aufgaben verweisen auf den Basisplan der Vorlage (`plan.file`/`plan.name` wie ohne Startzustand), unabhängig vom Startzustand; Zustandspläne werden weder verlangt noch kopiert. Der Startzustand steht weiterhin reihum als letztes launch-Argument und als `startzustand` in `werte.jsonl`. Zielprüfungen und `forbidden_windows` bleiben unverändert aus Basisplan bzw. Vorlage.
- **Python-Schnittstelle:** `erzeuge(..., ein_plan: bool = False)`; `ein_plan=True` ohne `startzustaende` löst `GeneratorError` aus.

**Treffer-Wächter beim Sammeln (umgesetzt):**
- Aktivierung: `CLICK_AGENT_WAECHTER=1` bzw. `--waechter`.
- Bis zu 10 Versuche pro Schritt mit temperature 0,5. Klicks müssen im Bereich (`bereich`) aus der Vorführung liegen.
- Fehlversuche (Klick außerhalb, falsche Aktionsart, unpassende Antwort) stehen in `out/<id>-agent.log`.
- Scheitern alle 10 Versuche, wird der Schritt als Fehler gewertet und neu angesetzt; im Trace bleibt dann nur eine Lücke in der Schrittnummer.

**Was GUI-Owl beim Sammeln bekommt (umgesetzt):**
- Klick-Schritte: der Klick-Satz `{Verb} on {Ziel}.` als Instruction und zusätzlich als `Hint for this step: …` direkt vor dem aktuellen Bild.
- Tippen, Tasten und Ende: der Aufgabentext als Instruction und die vorgegebene Aktion als Hinweis vor dem Bild.
- Warte-Schritte werden nicht gefragt (Notlösung). Im Verlauf stehen sie mechanisch als `Action: Wait 1.5 seconds.` mit passendem `<tool_call>`.

**Export und Filter für Trainingsdaten (umgesetzt):**
- Aufruf: `uv run python -m click_agent trainingsdaten exportieren --laeufe <ordner> --aufgaben <ordner> --plaene <ordner> --out <ordner>`.
- **Filter B:** Ein Lauf wird nur verwendet, wenn
  - das letzte Ereignis `goal_met` ist,
  - der Plan `quelle: nutzer` hat,
  - die Plan-Schritte lückenlos 1..n plus Ende vorliegen,
  - die Aktionsart passt,
  - jeder Klick im Bereich liegt,
  - der Klickpunkt exakt in Koordinaten 0–1000 umrechenbar ist,
  - der Aufgabentext gleich ist.
- Sonst wird der ganze Lauf verworfen, der Grund steht in `bericht.json`. Grund für das Verwerfen des ganzen Laufs: Nach einem Fehlklick passen die Folgeschritte nicht mehr zum Bild. Läufe mit bestandener Zielprüfung enthielten trotzdem Fehlklicks (Vorschlag in 3 von 5 Läufen verfehlt, X am Reiter in 5 von 5).
- **Ausgabe:** `train.jsonl`, `images/<id>/NNN.png`, `bericht.json`. Ein nicht leerer Ausgabeordner führt zum Abbruch.

**Trainingsformat (umgesetzt):**
- Ein Beispiel pro Schritt. Instruction = Aufgabentext, ohne Hinweise.
- Die Nachrichten werden mit derselben Funktion gebaut wie im Einsatz (`build_messages` in `deciders/gui_owl.py`), Bildfenster 5.
- ms-swift-Form: Inhalt als Text mit `<image>`, `loss: false` für Verlaufsantworten, `loss: true` nur für die Ziel-Antwort. Bilder wie im Einsatz skaliert, RGB.
- Antworten mechanisch `Action: {Text von GUI-Owl}` plus `<tool_call>`. Ein Roundtrip-Test stellt sicher, dass sie exakt die aufgezeichnete Aktion ergeben.
- Herkunft: keine Hinweissätze und keine Plan-Ziele in den Trainingsdaten.
- Offen: Token-Gleichheit mit dem Chat-Template von vLLM (Pflichttest) vor dem Training.

**Tasten und Umlaute im tool_call (2026-12-22):**
- **Tastenreihenfolge:** Modifier zuerst, in der Reihenfolge `ctrl`, `alt`, `shift`, `super`, danach die übrigen Tasten in der Reihenfolge der aufgezeichneten Aktion. Beispiel: `["ctrl", "a"]`, nie `["a", "ctrl"]`. Grund: `Key` sortiert Tasten alphabetisch, der Prompt des Modells verlangt aber die Reihenfolge des Drückens. Die Normalisierung in `Key` bleibt unverändert, geändert wird nur die Ausgabe im Export.
- **Umlaute:** Umlaute und andere Nicht-ASCII-Zeichen stehen im `<tool_call>` als echte Zeichen (UTF-8), nicht als `\u00e4`, so wie das Basismodell antwortet.
- Der Roundtrip-Test gilt weiter: Die Antwort ergibt exakt die aufgezeichnete Aktion.
- Beides gilt für Zielantworten und Verlaufsantworten. Mit dem neuen Export erzeugte Daten sind deshalb nicht byte-gleich mit denen aus Training 1 bis 4.

## 7. Rezept Baustein 21 (Kurzfassung)
- **Werkzeug:** ms-swift 4.6.x im offiziellen Image (CUDA 13).
- **Training:** QLoRA nf4, r 8, alpha 32, all-linear, Vision-Teil und Aligner eingefroren, `loss_scale last_round`, `max_length` 8192.
- **Datenmenge:** Start mit 50 Läufen (etwa 950 Beispiele), Lernkurve mit 25/50/100 Läufen, 10–20 % Rauschen (DART), Mischdaten.
- **Bereitstellung:** zuerst als LoRA-Adapter auf FP8-Basis in vLLM (`--enable-lora`); sonst Merge gegen BF16 und erneut FP8.
- **GPU:** vLLM muss für das Training gestoppt werden (20 GB VRAM).
- **Messung A–E** mit Wilson-Intervall:
  - A: neue Werte, n=30.
  - B: unbekanntes Konto, n=20.
  - C: unbekannter Startzustand, n=20.
  - D: neue Formulierung, n=20.
  - E: Regression.

**Umsetzung Lauf 1 (2026-12-19):**
- **Umgebung:** Image `modelscope-registry.us-west-1.cr.aliyuncs.com/modelscope-repo/modelscope:ubuntu22.04-cuda13.0.3-py312-torch2.14.0-vllm0.33.0-modelscope1.40.3-swift4.6.0`; darin per pip `ms-swift==4.6.2` und `bitsandbytes>=0.48.1`. Das Modell kommt aus dem lokalen HF-Snapshot (GUI-Owl-1.5-8B-Instruct) mit `HF_HUB_OFFLINE=1`; die Bildpfade lösen sich über `ROOT_IMAGE_DIR` auf.
- **Einstellungen:**
  - QLoRA nf4, LoRA r 8, alpha 32, target all-linear, `freeze_vit` und `freeze_aligner`.
  - `loss_scale last_round`, `max_length` 8192, Attention sdpa.
  - Batch 1 × Gradient Accumulation 16, lr 1e-4, 2 Epochen, warmup 0,05.
  - Speichern und Auswerten alle 20 Schritte.
- **Datenaufteilung nach Läufen:** Nie werden Schritte eines Laufs auf train und val verteilt. 931 Beispiele aus 49 Läufen → 874 train, 57 val aus 3 zurückgehaltenen Läufen.
- **Vorab-Prüfung Token-Gleichheit (bestanden):**
  - Prompt und Folge sind identisch zum HF-Chat-Template.
  - Der Loss liegt nur auf der Zielantwort. ms-swift trainiert nach `<|im_end|>` noch den Zeilenumbruch mit, das ist unschädlich.
  - Jedes Bild ergibt 1000 Bild-Token; `loss: false` wird beachtet.
  - Eine lokale CPU-Prüfung mit ms-swift braucht torch < 2.13, weil neuere torch-Versionen den Import brechen.
- **Ergebnis:** 110 Schritte, rund 5 h auf RTX 4000 SFF Ada (20 GB), 14,1 GB VRAM. eval_loss 0,347 → 0,066, Token-Genauigkeit 91,5 % → 97,5 %. Checkpoint 110 wird als Adapter `owl-ft` verwendet (Bereitstellung: `docs/SPEC-GUI-OWL-ADAPTER.md`, Abschnitt 12). Messung: `docs/SPEC-MESSREIHE.md`, Abschnitt 7.

## 7a. Zweite Runde (geplant, 2026-12-20)
- **Status (2026-12-21):** Training 2 abgeschlossen (1 Epoche, 143 Schritte, Daten Sammlung 1+2: 2288 train, 116 val; Adapter `owl-ft2`, eval_loss 0,0809, 8 h 32 min). Messung schlecht (1/6 gegenüber 5/6 mit `owl-ft`). Zweite Epoche als neuer Lauf ab checkpoint-143 (lr 5e-5, Adapter `owl-ft3`, eval_loss 0,0779): Messung A 6/30 gegenüber 23/30 mit `owl-ft`. Ursache: Sammlung 2 enthält nur Läufe aus Sonder-Startzuständen (62 % der Trainingsbeispiele). `owl-ft` bleibt das eingesetzte Modell. Details: `docs/BERICHT.md`, Abschnitt 5a; Begründung: `docs/PROTOKOLL.md`, Eintrag 2026-12-21.
- **Probelauf vor neuen Vorführungen:** 10 Aufgaben je Startzustand (30) mit dem Basisplan als Hinweis sammeln (`--ein-plan`, Wächter, Filter nach Erfolg wie Sammlung 1). Wo genug gelingt (Richtwert ≥ 3/10), wird mit dem Basisplan weiter gesammelt; nur für Zustände mit zu wenig Erfolgen nimmt der Nutzer eine Vorführung auf. Grund: Das Modell passt den Weg selbst an, die Herkunftsregel bleibt erfüllt (Plan vom Nutzer, Aktionen von GUI-Owl), und Vorführungen werden nur wo nötig aufgenommen.
- **Vorführungen:** höchstens 3, je eine pro Startzustand mit zu geringer Erfolgsquote im Probelauf (Abschnitt 3).
- **Sammlung:** 90 neue Aufgaben (30 je Startzustand) zusätzlich zur Sammlung 1.
- **Training:** neu vom Basismodell auf allen Daten, nicht vom Checkpoint aus weiter. Grund: saubere Vergleichbarkeit mit Training 1.
- **Messung:** A, B, D, E mit den aktuellen Prüfungen; Messung C neu mit Startzuständen, die im Training nicht vorkommen. Diese werden erst nach dem Training festgelegt, damit sie nicht ins Training gelangen.
- Begründung: `docs/PROTOKOLL.md`, Eintrag 2026-12-20 (zweite Runde).

## 7b. Dritte Runde (durchgeführt, Ergebnis 2026-12-22)
- **Ergebnis:** Training 4 (Adapter `owl-ft4`) war schlechter als `owl-ft`: Kurztest 2/6 gegenüber 5/6 auf denselben Aufgaben, keine volle Messung. `owl-ft` bleibt das Ergebnis des Proof of Concept. Die Ursache der Verschlechterung ist offen. Details: `docs/PROTOKOLL.md`, Eintrag 2026-12-22; `docs/BERICHT.md`, Abschnitt 5a.
- **Datenmischung (umgesetzt):** 50 neue Läufe vom normalen Start (49 erfolgreich), alle Beispiele aus Training 1, von den Sonderfällen je Startzustand 12 Läufe; Anteil normaler Start 72 %. Start ab `owl-ft`, 1 Epoche, lr 5e-5.
- **Sonderfälle:** Sie münden in den normalen Weg (z. B. erst das offene Fenster schließen, ab dann wie gewohnt), damit das Modell die Situationen nicht vermischt.
- **Maßstab:** das erreichte Ergebnis (Zielprüfung), nicht die Übereinstimmung einzelner Schritte mit den Trainingsdaten; ein anderer Weg zum gleichen Ergebnis ist zulässig.
- **Schranke:** Vor jeder großen Messung ein kurzer Test mit 6 echten Läufen; eval_loss und Token-Genauigkeit gelten nicht als Schranke.
- Begründung: `docs/PROTOKOLL.md`, Einträge 2026-12-21 (Training 2 und 3) und 2026-12-22 (Training 4).

## 8. Entscheidungen
- Keine Messreihe mit Sonnet. Für den Vergleich lief Sonnet 5.5 einmal auf den 30 A-Aufgaben (`docs/SPEC-MESSREIHE.md`, Abschnitt 11). Die Herkunftsregel bleibt: Sonnet-Läufe sind nie Trainingsdaten.
- Nachtraining statt Modellwechsel.
- Anleitung mit Klicks.
- Aufzeichnung statt selbst geschriebener Anleitung.
- Begründungen: `docs/PROTOKOLL.md`, Einträge 2026-12-15 und 2026-12-16.

**2026-12-16:**
- Klicks in der Buchungszeile bleiben Klicks statt Tab: das Modell soll Eingabezelle und Überschrift unterscheiden lernen.
- Filter Variante B (ganzer Lauf verworfen, siehe Abschnitt 6).
- Aufgabentexte vom Nutzer; der Buchungstext entsteht mechanisch aus dem Kontonamen; Werte und zurückgehaltene Konten wie in Abschnitt 6.
- Der Aufgabentext in `sandbox/tasks/gnucash-porto-nutzer.json` dient nur Probeläufen und wird nicht für Trainingsdaten verwendet.
- Begründungen: `docs/PROTOKOLL.md`, Eintrag 2026-12-16.
