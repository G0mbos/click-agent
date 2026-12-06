# Spezifikation: Taschenrechner als zweites Zielprogramm (M1, Baustein 9)
Version 1.1 · Stand 2026-12-07

**Grundlagen:**
- Entscheidungen des Nutzers 2026-12-07 (`docs/PROTOKOLL.md`):
  - genau 2 Zielprogramme, Web-Formular und **galculator**; er ersetzt Mousepad
  - Freitext nur im gewählten Programm
  - Aufgabe 127 × 48 − 1234 = 4862, nur das Ergebnis zählt
  - Prüfung „beides“: Das Modell meldet selbst den Erfolg, wie bei Anthropic. Zusätzlich prüft der Harness objektiv.
- Recherche 2026-12-07: Anthropics Quickstart hat keinen objektiven Prüfer, ihr Demo-Image enthält galculator.
- Prozess schlank: Test-first, Tests und Code in einem Commit, kein Mutation Testing.

## 1. Warum die Zwischenablage
Der Laufkern prüft das Ziel **während** des Laufs, sobald das Modell Erfolg meldet. Fehlt das Ziel, geht der Lauf weiter (`GOAL_NOT_MET`). Die Prüfung darf das Programm deshalb nicht beenden.
- **Einstellungsdatei, verworfen:** galculator schreibt den Anzeigewert nur beim Beenden.
- **Zwischenablage, gewählt:** galculator kopiert mit Strg+C den Anzeigewert in die CLIPBOARD-Auswahl, ohne Tausendertrennzeichen. Das Programm läuft weiter.
- **Smoke-Test im Container, 2026-12-07:** Bookworm, galculator 2.1.4, xclip. Die Eingabe `27*48-1234⏎` ergab in der Zwischenablage `62`, und das ist korrekt. Die Zwischenstände waren 27, 48, 1296, 1234, 62. Das Programm lief danach weiter.

## 2. Aufgabendatei (`cli.py`)
`GoalSpec` wird eine Union aus zwei Modellen, beide mit `extra="forbid"` und `frozen`:
- **`FileGoal`:**
  - `kind: Literal["file"] = "file"`
  - `path: str`
  - `contains: tuple[str, ...]` mit mindestens 1 Eintrag
  - Ohne `kind` in der JSON-Datei ist es dieses Modell. Damit bleibt `web.json` gültig.
- **`ClipboardGoal`:**
  - `kind: Literal["clipboard"]`, Pflichtfeld
  - `window_class: str`, Muster `^[A-Za-z0-9_.][A-Za-z0-9_.-]{0,63}$`. Ein führender Bindestrich ist damit nicht erlaubt, so lässt sich keine Option einschleusen.
  - `equals: str`, 1–100 Zeichen, getrimmt
- `TaskFile.goal: FileGoal | ClipboardGoal`. Bei unbekanntem `kind` oder fremden Feldern gibt es einen Validierungsfehler.

## 3. Prüfung (`sandbox/goal.py`)
Neue Klasse `ClipboardGoalCheck(runner: CommandRunner, window_class: str, expected: str, *, command_timeout: float = 5.0, sleep=time.sleep)`. Sie erfüllt `GoalCheck`.

**Ablauf von `check(task)`:**
1. Zwischenablage leeren: `("xclip", "-selection", "clipboard", "-i", "/dev/null")`. So zählt kein alter Inhalt.
2. Fenster suchen: `("xdotool", "search", "--onlyvisible", "--class", window_class)`. Die erste Zeile der Ausgabe ist die Fenster-Id. Ist die Ausgabe leer, folgt `False`.
3. `("xdotool", "windowfocus", "--sync", <id>)`, dann `("xdotool", "key", "ctrl+c")`, dann `sleep(0.3)`.
4. Lesen: `("xclip", "-o", "-selection", "clipboard")`. Der Text wird als UTF-8 dekodiert (Fehler → `False`) und an den Rändern getrimmt.
5. Ist das Ergebnis leer, werden die Schritte 3 und 4 **einmal** wiederholt. Grund: Im Smoke-Test ging der erste Tastendruck nach `windowfocus` einmal verloren.
6. Ergebnis: `text == expected`, also genau gleich. „48620“ oder „4862.5“ zählen nicht.

**Regeln:**
- Jeder `CommandError` führt zu `False` (fail closed), ohne Ausnahme nach außen.
- Alle Befehle laufen ohne Shell, über `CommandRunner.run(argv, timeout=command_timeout)`.
- Eine Fabrik `build_goal_check(spec: FileGoal | ClipboardGoal, runner: CommandRunner) -> GoalCheck` gibt `FileGoalCheck` bzw. `ClipboardGoalCheck` zurück. CLI und UI nutzen sie.

**Bekannte Nebenwirkung:** Die Prüfung setzt den Fokus auf den Rechner und überschreibt die Zwischenablage. Das ist harmlos, denn der Agent macht danach ohnehin einen neuen Screenshot.

## 4. Oberfläche (`ui/plan.py`, `ui/session.py`, `ui/live.py`)
- **`RunPlan`:** Statt `goal_file` und `goal_contains` gibt es jetzt `goal: FileGoal | ClipboardGoal | None`. `None` bedeutet Freitext, also ungeprüft.
- **`build_run_plan`:** Die Vorlage ist geprüft, wenn das Ziel unverändert ist. Dann gilt `goal = template.goal`, sonst `None`. Sonst bleibt alles wie bisher.
- **`load_templates`:** Die Pfadregel `/out/` gilt nur für `FileGoal`.
- **`RunSession._run`:** Vor dem Lauf wird die Datei nur bei `FileGoal` gelöscht.
- **`live.py`:** `build_goal_check(plan.goal, SubprocessRunner())` oder `ClaimedGoalCheck()`.

## 5. Sandbox
- **Dockerfile:** `mousepad` entfernen, `galculator` und `xclip` hinzufügen.
- **`entrypoint.sh`:** Der Smoke-Test nutzt `galculator` statt `mousepad` (`smoke-galculator.png`).
- **`sandbox/tasks/editor.json`** wird gelöscht. Neu ist **`sandbox/tasks/rechner.json`**:
  - title: „Taschenrechner (galculator)“
  - id: `rechner`
  - goal: „Berechne im Taschenrechner 127 × 48 − 1234, indem du die Tasten des Rechners benutzt, und lass das Ergebnis in der Anzeige stehen. Bleib in der normalen Ansicht (Basic) und wechsle nicht in den Paper-Modus.“
  - Bildschirm 1280×800
  - allowed_kinds: click, type_text, key, wait
  - confirm_rules: leer, weil nichts irreversibel ist
  - goal: `{"kind": "clipboard", "window_class": "galculator", "equals": "4862"}`
  - launch: `["galculator"]`
  - startup_seconds: 3
  - Budget: 20 Schritte, 0.30 $, 180 s
- `web.json` bleibt, wie es ist. Der Wechsel zu Chromium kommt erst in Schritt 3.

## 6. Garantien bzw. Tests (Fakes, ohne Bildschirm)
- `ClipboardGoalCheck`:
  - Reihenfolge und genaue argv der Befehle, Timeout wird weitergegeben.
  - Gleicher Wert → `True`. Anderer Wert, Präfix bzw. Suffix (`48620`) oder Leerzeichen innen → `False`. Leerzeichen bzw. Zeilenumbruch am Rand sind egal.
  - Kein Fenster → `False`, ohne Tastendruck.
  - `CommandError` in jedem Schritt → `False`.
  - Ungültiges UTF-8 → `False`.
  - Leere Zwischenablage → genau ein zweiter Versuch, dann `False`.
- `GoalSpec`:
  - Alte Dateien ohne `kind` werden als `FileGoal` geladen.
  - `clipboard` mit ungültiger `window_class` (z. B. `--sync`, Leerzeichen, leer) wird abgelehnt.
  - Fremde Felder werden abgelehnt.
- `build_goal_check`: richtiger Typ für jedes Ziel.
- `RunPlan`, `load_templates` und Sitzung: wie in Abschnitt 4. Bei einem Zwischenablage-Ziel wird keine Datei gelöscht.
- Die mitgelieferten Vorlagen in `sandbox/tasks/` laden fehlerfrei. Es sind genau `rechner` und `web`.

## 7. Prüfung
- `uv run pytest`, mypy, ruff. Kein Mutation Testing.
- Image bauen, Smoke-Test im Container ohne API-Key.
- Live-Lauf durch den Nutzer mit Haiku, etwa 1–2 Cent.

## 8. Klarstellungen 1.1 (Fragen des test-writers)
1. Das Muster für `window_class` verbietet einen führenden `-`. Grund: Abschnitt 6 verlangt, dass `--sync` abgelehnt wird. Achtung: Pydantic nutzt Rust-Regex, Lookaheads gehen dort nicht.
2. `build_goal_check` liegt in `sandbox/goal.py` und importiert `cli` nur unter `TYPE_CHECKING`, sonst entsteht ein Zirkelimport.
3. `GoalSpec = FileGoal | ClipboardGoal` bleibt als Alias erhalten.
4. Eine Suchausgabe, die nur aus Leerraum besteht, zählt als „kein Fenster“.
5. `build_goal_check` hat keinen `sleep`-Parameter. Zwei Tests warten deshalb echt je 0,3 s. Das ist akzeptiert.
6. Der Zieltext von `rechner.json` steht wörtlich mit × (U+00D7) und − (U+2212) da.
