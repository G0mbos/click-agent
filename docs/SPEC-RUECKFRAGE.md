# Spezifikation: Rückfrage beantworten, Logs, Lauf-Dateien (M1, Baustein 12)

**Stand:** 2026-12-07 · **Ziel (Entscheidung des Nutzers):** Rückfragen des Agenten werden in der Web-UI beantwortet. Die Umsetzung bleibt einfach, die Tests bewusst schlank.

## 1. Antwort auf `ask_human` (Web und Konsole)
Bisher endet ein Lauf bei `RequestInput` sofort in `BRAUCHT_INPUT`. Neu fragt der Runner den Menschen und läuft mit der Antwort weiter.

- **Protokoll:** `HumanGate` bekommt `ask(question: str) -> str | None`. `None` heißt keine Antwort (Timeout, Stopp, Fehler, leerer Text).
- **Runner** (`core/runner.py`), bei `RequestInput`:
  1. Er ruft `human.ask(question)` auf. Die Wartezeit zählt wie bei `confirm` als Wartezeit des Menschen, nicht als Laufzeit. Jede Ausnahme gilt als `None`.
  2. Antwort nach `strip()` nicht leer: Der Schritt schließt mit dem neuen `StepOutcome.HUMAN_ANSWER`, `detail` ist die Antwort, gekürzt auf 2000 Zeichen. Neues Ereignis `RunEvent.HUMAN_ANSWERED` mit dem Übergang `DECIDE → OBSERVE`. Danach läuft der Lauf normal weiter, die Budgets gelten weiter.
  3. Sonst wie bisher: Endzustand `BRAUCHT_INPUT`.
- **Claude-Adapter:** Ein `StepRecord` mit `HUMAN_ANSWER` wird zum `tool_result` für das `ask_human`-`tool_use`, Text: `Antwort des Menschen: <Antwort>`. Ohne Bild, die nächste Beobachtung kommt wie üblich. Die Antwort ändert nichts an der Policy, an erlaubten Aktionen oder an Bestätigungsregeln.
- **Web** (`ui/session.py`, `ui/app.py`, `ui/static`):
  - `WebHumanGate.ask` funktioniert wie `confirm`, mit derselben Timeout-, Stopp- und Einmal-Logik. Ereignisse: `{"type":"input_request","request_id","question"}` und `{"type":"input_done","request_id","answered": bool}`.
  - Neuer Endpunkt `POST /api/answer` mit `{request_id, text}` und denselben Schutzmaßnahmen wie `/api/confirm`. Text: 1–2000 Zeichen.
  - Oberfläche: die Frage, ein Textfeld und der Knopf „Antworten“. Mehr nicht.
- **Konsole** (`sandbox/human.py`): `ConsoleHumanGate.ask` gibt die Frage aus und liest eine Zeile. Bei EOF oder Abbruch gibt es `None` zurück.

## 2. Kleinigkeiten
- **Logs der Programme:** Die Ausgaben von Chromium und galculator, also stdout und stderr des `launch`-Prozesses, gehen nach `out/<aufgabe>-app.log` statt ins Terminal. Das gilt in `run` und in `ui`.
- **Rückfrage in der Konsole sichtbar:** Ausgaben von `ConsoleHumanGate` mit `flush=True`.
- **Eine Ereignisdatei pro Lauf:** `out/events-<task_id>-<JJJJMMTT-HHMMSS>.jsonl` statt einer Datei, die immer weiter wächst. Gilt in `run` und in `ui`.

## 3. Fehler: Zielprüfung Rechner im Modus `ui`
Im Modus `ui` meldet die Zwischenablage-Prüfung „nicht erreicht“, obwohl die Anzeige 4862 zeigt. Ein Live-Lauf am 2026-12-07 war betroffen. Die Ursache ist offen. Die Vermutung lautet, dass x11vnc die Zwischenablage abgleicht. Vorgehen: zuerst die Ursache im Container belegen, ohne API-Kosten, dann ein Test, dann der Fix.

**Ursache (belegt am 2026-12-07 im Container, mit und ohne x11vnc):**
- Gleich der erste Schritt der Prüfung, `xclip -selection clipboard -i /dev/null`, hängt.
- Grund: xclip läuft im Hintergrund weiter, solange ihm die Zwischenablage gehört, und hält dabei die stdout/stderr-Pipes von `subprocess.run(capture_output=True)` offen. Nach 5 s läuft die Zeitüberschreitung ab, es gibt einen `CommandError`, und die Prüfung liefert `False` (fail closed).
- Die eigentlichen Prüfschritte liefern korrekt `4862`.
- Der Fehler tritt in jedem Modus auf, nicht nur im Modus `ui`.

**Fix:**
- `CommandRunner` bekommt `run_detached(argv, timeout) -> None`. `SubprocessRunner` setzt dafür stdout und stderr auf `DEVNULL`. Ein Exit-Code ungleich 0 oder eine Zeitüberschreitung → `CommandError`.
- `ClipboardGoalCheck` leert die Zwischenablage über `run_detached`.
- Zusätzlich: Nach dem Start kann kurz ein zweites, kleines galculator-Fenster sichtbar sein. Deshalb werden die gefundenen Fenster-IDs der Reihe nach probiert, statt nur `lines[0]`. Ein `CommandError` bei einer ID führt zur nächsten ID. `True` gibt es nur, wenn eine ID genau den erwarteten Wert liefert.

**Tests:**
- Integrationstest für `SubprocessRunner.run_detached` mit `sh -c "sleep 30 & exit 0"`: Der Aufruf kehrt schnell zurück, `run` mit Erfassung läuft dagegen in `CommandError`.
- Unit-Test mit Fake-Runner: Das Leeren läuft über `run_detached`.
- Unit-Test mit Fake-Runner: Die erste Fenster-ID ist ungültig, die zweite liefert den Wert, Ergebnis `True`.

## 4. Tests (bewusst schlank)
Wenige gezielte Unit-Tests, kein Mutation Testing:
- Runner: Antwort → Lauf geht weiter; `None` → `BRAUCHT_INPUT`.
- Adapter: `tool_result` mit der Antwort.
- `WebHumanGate.ask`: Antwort, Timeout, Stopp.
- `/api/answer`: ein Erfolgsfall, ein ungültiger Fall.
- `ConsoleHumanGate.ask`.
- Dateiname der Ereignisdatei.

Bestehende Tests, die `BRAUCHT_INPUT` sofort erwarten, passt der test-writer an, indem ihr Fake-Gate `None` zurückgibt.

## 5. Präzisierungen (2026-12-07, nach dem test-writer)
1. Die Antwort wird mit `strip()` gespeichert, also ohne Leerraum am Rand.
2. Eine leere Zeile in der Konsole ergibt `None`.
3. Nach der Antwort kommt die nächste Beobachtung wie üblich als Bild in der Nutzernachricht, nicht im `tool_result`.
4. Mehrere Fenster: Alle IDs werden der Reihe nach probiert, egal ob eine ID einen Fehler oder einen falschen Wert liefert. `True` gibt es nur, wenn eine ID genau den erwarteten Wert liefert.
5. Die Rückfrage zählt als Schritt im Schrittbudget, so wie jede andere Entscheidung.
6. Der `sh`-Test wird übersprungen, wenn `sh` fehlt.
