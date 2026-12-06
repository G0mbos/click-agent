# Spezifikation: Robustheit nach Anthropics Best Practices (M1, Baustein 8)
Version 1.1 · Stand 2026-12-06

**Grundlagen:**
- `docs/RECHERCHE-ANTHROPIC-QUICKSTART.md` (Abschnitte 2 und 5)
- Freigabe des Nutzers 2026-12-06: „womit wir das beste Ergebnis kriegen“, Anthropics Guidelines folgen, unsere Voraussetzungen berücksichtigen
- Prozess schlank: Test-first, Tests und Code dürfen im selben Commit stehen, **kein Mutation Testing**

## 1. Ziel
Drei kleine Lücken gegenüber Anthropics Quickstart schließen:
1. **Wartezeit nach Aktionen:** Nach einer Aktion wartet die Umgebung, bis der Bildschirm ruhig ist. Erst dann folgt der Screenshot für VERIFY.
2. **Wiederholen bei vorübergehenden API-Fehlern** (429, 5xx, 529, Verbindung): mit Backoff und `retry-after`, wie bei Anthropic. Statt eigener Schleife nutzen wir die eingebaute Logik des Anthropic-SDK.
3. **System-Prompt ergänzen:** Hinweise aus Anthropics Demo, an unsere Sandbox angepasst.

Nicht Teil davon:
- Chat, DOM
- Zoom, Batching, Compaction
- Datum im Prompt: Unsere Aufgaben brauchen kein Datum. Ein Datum würde den Prompt-Cache täglich ungültig machen.

## 2. Wartezeit nach Aktionen (`sandbox/x11.py`)
Neue Schlüsselwort-Parameter für `X11Environment.__init__`, alle mit Default:
- `settle_delay: float = 0.3`: feste Pause direkt nach der Aktion
- `settle_interval: float = 0.25`: Abstand zwischen zwei Vergleichs-Screenshots
- `settle_timeout: float = 2.0`: Obergrenze für das Warten, gemessen ab dem Ende der festen Pause
- `monotonic: Callable[[], float] = time.monotonic`: für Tests injizierbar

Gültig sind nur endliche Werte ≥ 0, sonst `ValueError` im Konstruktor. Das gilt auch für NaN und unendlich.
- Ist `settle_timeout > 0`, muss `settle_interval > 0` sein, sonst `ValueError`. Das verhindert eine Schleife ohne Pause.
- Mit `settle_timeout = 0` entfällt das Vergleichen, und es gibt **keinen** Screenshot. Die feste Pause bleibt.

**Ablauf** nach einer **erfolgreich** ausgeführten Aktion, außer `Wait`:
1. `sleep(settle_delay)`
2. `start = monotonic()`. Dann einen Screenshot nehmen (gleicher Befehl wie in `observe`) und den Fingerabdruck wie in `observe` bilden. Das ist `prev`.
3. Schleife:
   - Ist `monotonic() - start >= settle_timeout`, endet das Warten.
   - Sonst `sleep(settle_interval)`, neuen Fingerabdruck bilden. Ist er gleich `prev`, endet das Warten. Sonst wird `prev` zum neuen Wert, und die Schleife geht weiter.

**Weitere Regeln:**
- `Wait` bleibt wie bisher: Es gibt nur `sleep(seconds)` und kein Warten auf einen ruhigen Bildschirm.
- Scheitert die Aktion (`ExecutionError`), wird nicht gewartet.
- Scheitert ein Screenshot während des Wartens (`CommandError`) oder ist das Bild unlesbar, endet das Warten still, ohne Ausnahme. Grund: Die Beobachtung in VERIFY macht danach ohnehin einen Screenshot und meldet echte Fehler dort.
- Fingerabdruck in `observe` und beim Warten: eine gemeinsame private Funktion, keine Kopie.
- Der Laufkern bleibt unverändert. Die Wartezeit zählt normal zum Zeitbudget, weil die Uhr weiterläuft.
- Die Defaults gelten für CLI, Live-Lauf und UI.

**Garantien bzw. Tests**, mit Fake-Runner, Fake-Sleep und Fake-Uhr:
- Reihenfolge der Aufrufe: Aktion, dann `sleep(0.3)`, dann Screenshots.
- Zwei gleiche Screenshots hintereinander beenden das Warten nach genau 2 Screenshots.
- Ein Bildschirm, der sich ständig ändert, endet am Timeout. Die Zahl der Screenshots ist beschränkt.
- Bei `Wait`: kein Screenshot.
- Bei `ExecutionError`: kein Sleep, kein Screenshot.
- Bei einem Fehler im Screenshot während des Wartens: keine Ausnahme.
- Ungültige Parameter führen zu `ValueError`.
- Property: Bei jeder Folge von Fingerabdrücken ist die Zahl der Screenshots höchstens `1 + ceil(settle_timeout / settle_interval) + 1`, und das Warten endet immer.

## 3. Wiederholen bei vorübergehenden API-Fehlern (`deciders/claude_client.py`)
- `API_MAX_RETRIES = 3`, öffentliche Konstante. `build_anthropic` übergibt `max_retries=API_MAX_RETRIES` statt 0.
- **Verhalten des SDK 2.17.0** (im Code geprüft, `_base_client.py`):
  - Es wiederholt bei 408, 409, 429, ≥ 500 (inklusive 529 `overloaded`) und bei Verbindungsfehlern.
  - Es beachtet `x-should-retry`, `retry-after-ms` und `retry-after`. Eine Grenze von 60 s gibt es **nicht**; der Wert ist nur technisch begrenzt (`min(wert, 4_294_967)` s). Korrigiert in 1.1 nach Prüfung des Codes.
  - Ohne diese Header wartet es exponentiell: 0,5 s · 2^n mit Zufallsanteil, höchstens 8 s.
- Nach erschöpften Versuchen kommt der Fehler unverändert beim Adapter an. Er wird wie bisher eingeordnet (vorübergehend → `DecisionError`, siehe Spezifikation Adapter, Abschnitt 8). Danach greifen die 3 Fehler in Folge des Laufkerns.
- **Grund:** wie Anthropic, ohne eigenen Retry-Code. Das SDK ist bereits fest auf `==2.17.0` gepinnt.
- **Restrisiko, bewusst akzeptiert:**
  - Während das SDK wartet, greift weder der Stopp-Knopf noch das Zeitbudget. Das Zeitbudget wird danach geprüft.
  - Im schlimmsten Fall sind es 4 Versuche × `timeout_seconds`, plus die Pausen. Verlangt der Server eine sehr lange Pause per `retry-after`, wartet das SDK so lange. Akzeptiert, weil die Anthropic-API nur kurze Werte schickt; ein eigener Riegel wäre Eingriff in private SDK-Methoden.
- **Ändert Spezifikation Client 1.2:**
  - Abschnitt 4: `max_retries=API_MAX_RETRIES`.
  - Garantie 6.3: `client.max_retries == API_MAX_RETRIES`.
  - Garantie 6.5: Ein vorübergehender Fehler, der bestehen bleibt, ergibt genau `1 + API_MAX_RETRIES` Requests.
    - Bei 401 und 400 gibt es weiter genau 1 Request.
    - Ein 429, auf den ein 200 folgt, liefert eine `Message`.
    - `retry-after-ms` aus der Antwort wird beachtet.
  - Die Tests dürfen nicht echt warten. Möglich sind z. B. die Antwort-Header `retry-after-ms: 1` oder ein per `monkeypatch` ersetzter Sleep des SDK. Die Wahl liegt beim `test-writer`.

## 4. System-Prompt (`deciders/claude.py`)
Der bestehende Prompt bleibt. Vor dem letzten Satz zur Begründung kommen diese Sätze, in genau dieser Reihenfolge:
- „Koordinaten beziehen sich immer auf den zuletzt gesehenen Screenshot.“
- „Prüfe nach jeder Aktion am neuen Screenshot, ob sie die gewünschte Wirkung hatte, bevor du weitermachst.“
- „Erscheinen Dialoge, Startassistenten oder Hinweise, die nichts mit der Aufgabe zu tun haben, schließe sie oder ignoriere sie.“
- „Ist ein Element nicht sichtbar, scrolle oder warte kurz, statt zu raten.“

Der Satz zur Begründung bleibt der letzte Satz.

Garantien:
- Der Prompt enthält die vier Sätze in dieser Reihenfolge.
- Er endet weiter mit dem Satz zur Begründung.
- Er ist für alle Requests gleich, damit der Cache greift.

## 5. Prüfung
- `uv run pytest`, `mypy` strict, `ruff`.
- Kein Mutation Testing.
- Danach Image neu bauen. Live-Prüfung durch den Nutzer bei der nächsten Demo, Kosten etwa 1 Cent.

## 6. Klarstellungen 1.1 (Fragen des test-writers)
1. `settle_timeout = 0`: kein Screenshot.
2. `settle_interval` muss bei `settle_timeout > 0` größer als 0 sein.
3. NaN und unendlich führen zu `ValueError`.
4. Kein Limit von 60 s bei `retry-after` im SDK; Restrisiko in Abschnitt 3.
5. `sleep(0)` bei `settle_delay = 0` ist erlaubt, Weglassen ebenso.
