# Spezifikation: Sandbox, Startbefehl und Demo-Video (M1, Baustein 6)
Version 1.3 · Stand 2026-12-07 (Chromium statt Firefox, Web-Ziel über den DOM statt Datei, siehe `docs/SPEC-WEB-DOM.md`, Baustein 10; vorher 1.2: Mousepad durch galculator ersetzt, siehe `docs/SPEC-RECHNER.md`, Baustein 9; vorher 1.1 ohne `--sync`, siehe Abschnitt 4) · Planänderung des Nutzers vom 2026-12-06: Testvideo innerhalb von etwa 4 Stunden, schlank, aber Test-first, ohne Mutation Testing (siehe `docs/PROTOKOLL.md`).

## 1. Ziel
Ein Video zeigt, wie der Click Agent mit **Haiku 5.5** zwei Programme in einer Docker-Sandbox bedient:
- **Website:** ein lokales Bestellformular in Chromium
- **Desktop-Programm:** der Taschenrechner galculator (vorher Mousepad, ersetzt durch Baustein 9)

Harness, Programme und Aufnahme laufen **komplett im Container**, auf dem Host läuft nur `docker`. Jeder Lauf endet in genau einem Endzustand, mit harten Budgets und einem Endzustand, den ein Programm prüft.

## 2. Bausteine und öffentliche Namen
| Modul | Namen |
|---|---|
| `src/click_agent/sandbox/commands.py` | `CommandRunner` (Protocol), `CommandError`, `SubprocessRunner` |
| `src/click_agent/sandbox/x11.py` | `X11Environment`, `xdotool_commands`, `XDOTOOL_KEYS`, `SCREENSHOT_COMMAND` |
| `src/click_agent/sandbox/human.py` | `ConsoleHumanGate` |
| `src/click_agent/sandbox/goal.py` | `FileGoalCheck` |
| `src/click_agent/record/jsonl.py` | `JsonlRecorder` |
| `src/click_agent/cli.py` (+ `__main__.py`) | `TaskFile`, `GoalSpec`, `load_task_file`, `format_summary`, `main` |
| `sandbox/` (kein Python-Paket) | `Dockerfile`, `entrypoint.sh`, `demo_server.py`, `form.html`, `tasks/web.json`, `tasks/rechner.json` |

## 3. `CommandRunner` und `SubprocessRunner`
- `CommandRunner.run(argv: Sequence[str], *, timeout: float) -> bytes` liefert stdout.
- `SubprocessRunner` ruft `subprocess.run(list(argv), shell=False, capture_output=True, timeout=timeout, check=False)` auf.
  - Bei Exit-Code ≠ 0, Timeout oder fehlendem Programm wirft er `CommandError`.
  - Die Meldung enthält den Programmnamen (`argv[0]`), den Exit-Code und stderr gekürzt auf höchstens 200 Zeichen, aber **keine** weiteren Argumente, weil getippter Text privat sein kann.
- **Nie `shell=True`.** Text vom Modell wird nur als einzelnes argv-Element übergeben, eine Shell-Injection ist damit ausgeschlossen.

## 4. `X11Environment(runner, screen, *, sleep=time.sleep, command_timeout=10.0)`
Das Environment erfüllt das Protocol `Environment` des Laufkerns.

**`observe()`:**
1. `runner.run(SCREENSHOT_COMMAND)` mit `SCREENSHOT_COMMAND = ("import", "-window", "root", "png:-")` (ImageMagick)
2. Die PNG-Bytes mit Pillow öffnen. Die Größe des Bildes wird zur `Observation.size`. Ob sie zum Bildschirm passt, prüft der Laufkern.
3. `fingerprint` = SHA-256 (hex) über **die Pixel**, also Modus, Größe und `tobytes()` nach `convert("RGB")`, und nicht über die PNG-Bytes. Grund: ImageMagick schreibt Zeitstempel in die PNG-Datei. Ein gleicher Bildschirm muss aber den gleichen Fingerabdruck haben, sonst funktioniert die Schleifenerkennung nicht.
4. `image` = die PNG-Bytes unverändert.
5. Fehler, also `CommandError` oder ein Bild, das sich nicht lesen lässt, gehen als Ausnahme durch, und der Laufkern meldet CRASH. Grund: Ohne Bildschirm ist kein sicherer Lauf möglich.

**`execute(action)`:**
- `Wait` ruft `sleep(seconds)` auf, ohne einen Befehl.
- Alle anderen Aktionen führen nacheinander jedes argv aus `xdotool_commands(action)` aus.
- Ein `CommandError` wird zu einer `ExecutionError` (verkettet), sodass der Laufkern ihn als Fehler zählt.

**`xdotool_commands(action) -> tuple[tuple[str, ...], ...]`** (reine Funktion, das ist der Kern der Tests). Tasten bzw. Buttons: left = 1, middle = 2, right = 3.

| Aktion | argv |
|---|---|
| `Click(point, button, count)` | `("xdotool", "mousemove", x, y, "click", "--repeat", count, btn)` |
| `Drag(start, end)` | `("xdotool", "mousemove", x1, y1, "mousedown", "1", "mousemove", x2, y2, "mouseup", "1")` |
| `Scroll(point, dx, dy)` | zuerst `mousemove x y`, dann pro Richtung `("xdotool", "click", "--repeat", n, btn)`: dy < 0 ergibt 4, dy > 0 ergibt 5, dx < 0 ergibt 6, dx > 0 ergibt 7, mit `n = abs(...)`. Eine Richtung mit dem Wert 0 erzeugt keinen Befehl. |
| `TypeText(text)` | `("xdotool", "type", "--delay", "20", "--", text)`. Durch `--` wird Text, der mit `-` beginnt, nicht als Option gelesen. |
| `Key(keys)` | `("xdotool", "key", "--", chord)`. `chord` setzt die Tasten mit `+` zusammen: **zuerst die Modifier in fester Reihenfolge** `ctrl`, `alt`, `shift`, `super`, danach die übrigen Tasten in der Reihenfolge von `keys`. Jede Taste wird über `XDOTOOL_KEYS` in einen X-Keysym übersetzt. |

- Alle Zahlen sind Dezimal-Strings.
- **Kein `--sync` bei `mousemove`** (Version 1.1, Live-Befund 2026-12-06): Steht der Zeiger schon am Ziel, z. B. in der Bildschirmmitte nach dem Start von Xvfb, wartet `--sync` ewig auf eine Bewegung. Die Folge war eine Zeitüberschreitung. Innerhalb eines xdotool-Aufrufs laufen die Befehle ohnehin der Reihe nach.
- `XDOTOOL_KEYS` deckt **jede** Taste aus `KNOWN_KEYS` ab:
  - Buchstaben und Ziffern bleiben gleich
  - `f1`–`f24` werden zu `F1`–`F24`
  - `enter` → `Return`, `tab` → `Tab`, `space` → `space`, `backspace` → `BackSpace`, `delete` → `Delete`, `escape` → `Escape`, `insert` → `Insert`
  - `home` → `Home`, `end` → `End`, `pageup` → `Prior`, `pagedown` → `Next`
  - `up`/`down`/`left`/`right` → `Up`/`Down`/`Left`/`Right`
  - `ctrl` → `ctrl`, `alt` → `alt`, `shift` → `shift`, `super` → `super`
  - `capslock` → `Caps_Lock`, `printscreen` → `Print`, `menu` → `Menu`
  - `plus` → `plus`, `minus` → `minus`, `comma` → `comma`, `period` → `period`, `slash` → `slash`
- Bei einer unbekannten Taste wirft die Funktion `ValueError`. Das kommt praktisch nicht vor, weil `Key` schon prüft.
- `execute` wandelt den `ValueError` in eine `ExecutionError` um.

## 5. `ConsoleHumanGate(read_line=input, write=print)`
- `confirm(action, reason)` schreibt eine deutsche Rückfrage: Aktion als `model_dump_json()`, dazu der Grund.
- Nur die Antwort `ja` (Groß- und Kleinschreibung egal, Leerraum am Rand egal) ergibt `True`.
- Alles andere, `EOFError` oder `KeyboardInterrupt` ergibt `False` (fail closed).

## 6. `FileGoalCheck(path, contains)`
- `check(task)` ergibt `True` genau dann, wenn die Datei existiert, als UTF-8 lesbar ist und **jede** Zeichenkette aus `contains` enthält. `contains` darf nicht leer sein.
- Jeder Lesefehler ergibt `False`.

## 7. `JsonlRecorder(path)`
- `append(event)` schreibt `event.model_dump_json()` als eine Zeile, UTF-8, mit `\n`, und flusht sofort. So bleibt die Aufzeichnung auch nach einem Absturz lesbar.
- Ein `bytes`-Feld gibt es in `RecordedEvent` nicht, also landen keine Bilder im Log.

## 8. Aufgabendatei und CLI
**`TaskFile`** (Pydantic, frozen, `extra="forbid"`):
- `task: Task`
- `goal: GoalSpec` (`path: str`, `contains: tuple[str, ...]` mit mindestens 1 Eintrag)
- `launch: tuple[str, ...]` mit mindestens 1 Eintrag (argv des Programms)
- `startup_seconds: float` mit Standardwert 5, größer als 0 und höchstens 60
- `budget: BudgetLimits` mit dem Standard des Laufkerns

**`load_task_file(path) -> TaskFile`:** liest JSON und prüft es mit Pydantic. Fehler kommen als `ValueError` mit verständlicher Meldung.

**`main(argv: Sequence[str] | None = None) -> int`:** Aufruf `python -m click_agent run <aufgabe.json> --out <ordner>`.
1. Settings: `ClaudeSettings(_env_file=None)`, der Key kommt im Container aus der Umgebung. Ist er ungültig, erscheint eine Meldung ohne den Key, Exit 2.
2. Die Aufgabendatei laden. Ist sie ungültig, Meldung und Exit 2.
3. `subprocess.Popen(launch)` ohne Shell, danach `startup_seconds` warten.
4. Die Abhängigkeiten bauen:
   - `ClaudeDecider(ClaudeConfig(model="claude-haiku-5-5"), AnthropicMessagesClient(build_anthropic(...)), PillowImageScaler())`
   - `X11Environment(SubprocessRunner(), task.screen)`
   - `ConsoleHumanGate()`
   - `FileGoalCheck`
   - `JsonlRecorder(out/events.jsonl)`
   - Uhr über `time.monotonic`
5. `run(...)` mit `RunConfig(budget=taskfile.budget)`.
6. `format_summary(result)` ausgeben, danach den Programmprozess beenden (terminate, sonst kill).
7. Exit 0 bei `ERFOLG`, sonst 1.

**`format_summary(result) -> str`** ist eine reine Funktion. Sie liefert deutschen Text mit:
- Endzustand, Ursache und Grund
- Anzahl der Schritte
- Input- und Output-Tokens
- Kosten in $ mit 4 Nachkommastellen
- je Schritt eine Zeile mit Nummer, Aktionsart, Ergebnis und Detail

Text aus Aktionen (`TypeText.text`) wird auf höchstens 60 Zeichen gekürzt.

Live-Ausgabe pro Schritt: Optional schreibt ein Recorder-Wrapper zusätzlich eine Zeile auf stderr. Das ist für das Video hilfreich, aber kein Muss.

## 9. Container (`sandbox/`)
- **Basis-Image:** `python:3.12-slim-bookworm`.
- **Pakete:** `xvfb`, `openbox`, `xdotool`, `imagemagick`, `ffmpeg`, `chromium`, `galculator`, `xclip`, `fonts-dejavu`. Dazu `uv`, gepinnt aus `ghcr.io/astral-sh/uv:<version>`, und `uv sync --frozen --no-dev`.
- **Nutzer:** ein normaler Nutzer `agent`, nicht root. Ausgaben gehen nach `/out`.
- **Ablauf von `entrypoint.sh <aufgabe>`:**
  1. `Xvfb :99 -screen 0 1280x800x24`
  2. `openbox`
  3. `demo_server.py` auf `127.0.0.1:8000`
  4. `ffmpeg -f x11grab -framerate 10 -video_size 1280x800 -i :99 … /out/<aufgabe>.mp4`
  5. `python -m click_agent run /app/sandbox/tasks/<aufgabe>.json --out /out`
  6. ffmpeg sauber beenden (`q` bzw. SIGINT), damit die MP4-Datei gültig ist
  7. Exit-Code des Laufs zurückgeben
- **Image bauen (Kontext ist das Repo, weil das Dockerfile `pyproject.toml` und `src` kopiert):** `docker build -f sandbox/Dockerfile -t click-agent-sandbox .`
- **Aufruf auf dem Host:** `docker run --rm -i --env-file .env -v ./out:/out click-agent-sandbox web` bzw. `rechner`.
- **`demo_server.py`:** ein Formular, das nur Standardbibliothek nutzt:
  - Felder: Name, E-Mail, Produkt (Auswahl), Menge, Checkbox AGB, Knopf „Bestellen“
  - `POST` zeigt die Seite „Danke“ mit einer Zeile `feld: wert` pro Wert (keine Datei mehr, siehe `docs/SPEC-WEB-DOM.md`)
  - Lauscht nur auf localhost.
- **Aufgaben:**
  - `web.json`: Chromium `--kiosk` mit Debug-Port 9222 nur an 127.0.0.1 (`docs/SPEC-WEB-DOM.md`, Abschnitt 5). Ziel: Bestellung für „Max Muster“, „max@example.com“, Produkt „Kaffee“, Menge 2, AGB an, absenden. Das Ziel ist ein `DomGoal`: Die Danke-Seite muss Überschrift und alle Werte zeigen.
  - `rechner.json`: `galculator`. Ziel: 127 × 48 − 1234 berechnen, Prüfung über die Zwischenablage (Baustein 9, `docs/SPEC-RECHNER.md`).
  - Budgets: zum Beispiel 25 Schritte, 0,30 $ und 240 s.

## 10. Tests (schlank, Test-first)
- **Unit:**
  - `xdotool_commands` für alle Aktionen, Grenzen und Text mit `-`, `;`, `$()` und Umlauten
  - Reihenfolge der Modifier
  - Vollständigkeit von `XDOTOOL_KEYS` gegenüber `KNOWN_KEYS`
  - `X11Environment` mit einem Fake-`CommandRunner`: Fingerabdruck nur über die Pixel, Fehlerumwandlung, `Wait` ohne Befehl
  - `ConsoleHumanGate`
  - `FileGoalCheck`
  - `JsonlRecorder`
  - `TaskFile` bzw. `load_task_file`
  - `format_summary`
  - `SubprocessRunner` mit einem harmlosen echten Befehl, nämlich `sys.executable -c`
  - Das Verhalten von `main` bei einer ungültigen Aufgabendatei bzw. einem ungültigen Key (Exit 2, kein Leck)
- **Integration:** Laufkern, `X11Environment` mit Fake-Runner, ein skriptgesteuerter Decider und `FileGoalCheck` ergeben ERFOLG.
- **e2e (`-m e2e`, nur manuell):** Die Container-Läufe selbst. Vor jedem Lauf mit echten Kosten wird der Nutzer gefragt.
- **Kein Mutation Testing** (Planänderung).
