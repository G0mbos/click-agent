# Spezifikation: Demo-Oberfläche mit Live-Bildschirm (M1, Baustein 7)
Version 1.4 · Stand 2026-12-09 (Freitext: der Mensch bestätigt das Ziel, siehe `docs/SPEC-LAUFKERN.md` 3.4; vorher 1.3: Chromium statt Firefox, DOM-Ziel: `docs/SPEC-WEB-DOM.md`, Baustein 10; vorher 1.2: Vorlage `editor` durch `rechner` ersetzt, Baustein 9: `docs/SPEC-RECHNER.md`)
**Grundlage:**
- Entscheidungen vom 2026-12-06 (`docs/PROTOKOLL.md`)
- Recherche in `docs/RECHERCHE-HARNESS.md`, Abschnitt G
- Technik-Recherche des `researcher` vom 2026-12-06 (Zusammenfassung in Abschnitt 12)

## 1. Ziel
Der Click Agent soll sich wie bei den großen Anbietern als Live-Demo zeigen lassen. Vorbild ist die computer-use-demo von Anthropic.
- **Webseite:** auf `http://localhost:8080` des Hosts.
  - **Links:** die Aufgabe (Freitext, vorbelegt aus einer Vorlage), die Programmauswahl, das Budget, Start und Stopp, ein Live-Schritt-Log mit Begründung, die Kosten und Ja/Nein-Knöpfe für Rückfragen.
  - **Rechts:** der Live-Bildschirm des Containers per noVNC, **nur ansehen**.
- **Klick-Ringe:** Die Webseite zeichnet sie als HTML-Overlay über den Live-Bildschirm. Sie erscheinen **nie** in den Screenshots des Agenten.
- **Dazu:**
  - (a) Begründung pro Schritt (Adapter und Laufkern)
  - (b) Stopp durch den Menschen als eigene Endursache (Laufkern)
  - (c) Freitext-Läufe ohne automatische Zielprüfung; meldet das Modell Erfolg, bestätigt der Mensch über die Rückfrage

Nicht Teil davon: „Übernehmen“ durch den Menschen, mehrere Läufe gleichzeitig, Nachbearbeitung des Videos.

## 2. Änderung Laufkern: Stopp durch den Menschen
- `RunEvent.STOPPED = "stopped"`. Neuer Übergang `(OBSERVE, STOPPED) → ABGEBROCHEN`. Sonst gibt es keinen Übergang mit `STOPPED`.
- `EndCause.STOPPED_BY_HUMAN = "stopped_by_human"`.
- `RunnerDeps` bekommt das Feld `stop_requested: Callable[[], bool]`. Standard: eine Funktion, die immer `False` liefert. Damit bleiben alle bestehenden Aufrufer unverändert.
- **Ablauf in `_on_observe`:**
  1. beobachten wie bisher, inklusive Prüfung der Bildschirmgröße
  2. **dann** `stop_requested()` prüfen; bei `True` mit `STOPPED`, `STOPPED_BY_HUMAN` und dem Grund „Vom Menschen gestoppt.“ beenden
  3. erst danach die Budgetprüfung
  - Der Stopp hat Vorrang vor dem Budget.
- Wirft `stop_requested` eine Ausnahme, endet der Lauf wie jede unerwartete Ausnahme in CRASH, also FEHLGESCHLAGEN (fail closed).
- Ein offener Schritt existiert in OBSERVE nicht. Deshalb gibt es keinen StepRecord für den Stopp.
- **Wartet der Lauf auf eine Bestätigung,** wenn der Stopp kommt: Die Rückfrage liefert `False` (Abschnitt 6.3). Der Lauf endet dann wie bisher mit `REJECTED → BRAUCHT_INPUT`, Ursache `confirm_rejected`. Das ist bewusst akzeptiert und wird im Log als „Rückfrage abgelehnt (Stopp)“ angezeigt.
- Verweis in `docs/SPEC-LAUFKERN.md`, Abschnitt 11, Version 3.4, Punkt 24.

## 3. Änderung Adapter und Laufkern: Begründung pro Schritt
- `Decision` (`core/protocols.py`) bekommt `rationale: str = ""`.
- `RecordedEvent` bekommt `rationale: str = ""`. Der Runner setzt es **nur** auf dem Übergang, der DECIDE verlässt, genau dort, wo auch `usage` steht. Auf allen anderen Ereignissen ist es `""`.
  - Bei `DecisionError` ist es `""`.
- **`ClaudeDecider`:**
  - **System-Prompt:** Am Ende kommt dieser Satz dazu: „Schreibe vor jeder Aktion genau einen kurzen Satz auf Deutsch: was du auf dem Bildschirm siehst und was du als Nächstes tust.“
  - **Begründung aus der Antwort**, die die Aktion liefert (bei zwei Requests im selben `decide` die zweite):
    1. alle `text`-Blöcke in ihrer Reihenfolge
    2. sind sie leer bzw. nur Leerraum: alle nicht-leeren `thinking`-Blöcke (Feld `thinking`)
    3. sonst `""`
  - **Nachbearbeitung:**
    - Leerraum (inklusive Zeilenumbrüchen) zu einem Leerzeichen zusammenfassen, außen trimmen
    - Steuerzeichen (Unicode-Kategorie `Cc`) entfernen
    - auf **300 Zeichen** kürzen, bei Kürzung gefolgt von `…`, also höchstens 301 Zeichen
  - Der Verlauf an die API bleibt **unverändert**, die Thinking-Blöcke gehen unverändert zurück.
- **Sicherheit:** Die Begründung ist Modellausgabe, also Daten. Die Webseite zeigt sie nur als Text (`textContent`), nie als HTML.

## 4. Freitext und Vorlagen
- **Vorlagen** sind die Dateien in `sandbox/tasks/*.json` (`TaskFile`), aktuell `web` („Bestellformular (Chromium)“) und `rechner` („Taschenrechner (galculator)“).
  - Anzeigename: neues optionales Feld `title: str` in `TaskFile`. Fehlt es, gilt `task.id`.
- **Start-Anfrage:**
  - `template`: Name der Vorlage
  - `goal`: Text, 1–500 Zeichen nach dem Trimmen
  - `max_cost_usd`: Decimal als String, `> 0` und `≤ 0.30`
- **Der Lauf übernimmt aus der Vorlage:** `launch`, `startup_seconds`, `task.screen`, `allowed_kinds` und `confirm_rules`.
- **Ersetzt werden:**
  - `task.goal` durch den Text der Anfrage
  - `task.id` durch `<vorlage>-freitext`, wenn der Text von der Vorlage abweicht
- **Budget:** `max_cost_usd` aus der Anfrage, `max_steps = min(Vorlage, 30)`, `max_seconds = min(Vorlage, 300)`.
- **Zielprüfung:**
  - **Text gleich dem Vorlagenziel** (nach dem Trimmen): `FileGoalCheck` der Vorlage, das Ergebnis heißt `verified=True`. Vor dem Start wird die Zieldatei gelöscht, falls vorhanden, damit kein altes Ergebnis zählt. Gelöscht wird nur unter `/out/`, sonst gibt es einen Fehler beim Laden der Vorlage.
  - **Freitext:** `goal_check=None` (kein `ClaimedGoalCheck` mehr). Der Runner fragt den Menschen (`docs/SPEC-LAUFKERN.md` 3.4, Punkt 23). Das Ergebnis heißt `verified=False`.
    - Die Seite zeigt ERFOLG dann als „ERFOLG (vom Menschen bestätigt)“.
    - Das Ende-Ereignis trägt `verified=False`.
    - Die Frage läuft über das vorhandene Textfeld der Rückfrage (`input_request`, `docs/SPEC-RUECKFRAGE.md`), ohne Ja/Nein-Knöpfe, damit die Oberfläche einfach bleibt.
    - Begründung: Ohne maschinelle Prüfung ist `ERFOLG` nur nach einem „ja“ des Menschen möglich, deshalb braucht es kein neues Feld.
- **Pure Funktion:** `build_run_plan(template: TaskFile, template_name: str, request: StartRequest) -> RunPlan` mit den Feldern `template_name: str`, `task: Task`, `budget: BudgetLimits`, `launch: tuple[str, ...]`, `startup_seconds: float`, `goal: GoalSpec | None` (`None` = Freitext), `verified: bool`, `toolset` (Standard `"computer"`), `model: ModelChoice` und `cdp_url: str | None` (nur im Browser-Modus).

## 5. Module und öffentliche Namen
Neues Paket `src/click_agent/ui/`:

| Datei | Inhalt |
|---|---|
| `plan.py` | `StartRequest` (Pydantic, `extra="forbid"`), `RunPlan`, `build_run_plan`, `goal_check_for`, `load_templates(dir) -> dict[str, TaskFile]` |
| `events.py` | `to_ui_event(event: RecordedEvent, totals: Usage) -> dict[str, object] \| None` und `end_event(result: RunResult, verified: bool) -> dict[str, object]` |
| `session.py` | `RunSession`, `WebHumanGate`, `SessionBusy` |
| `app.py` | `create_app(session, templates, *, allowed_hosts, allowed_origins, novnc_dir, vnc_address) -> Starlette` |
| `live.py` | echte Verdrahtung (`pragma: no cover`, nur im Container): Programmstart, ClaudeDecider, X11Environment, JsonlRecorder, analog `cli._run_task` |
| `static/index.html`, `static/app.js`, `static/style.css` | die Seite |

CLI: Unterbefehl `ui` mit `--port` (Standard 8080), `--host` (Standard `0.0.0.0`, nur im Container), `--tasks` (Standard `/app/sandbox/tasks`) und `--out` (Standard `/out`).

## 6. Sitzung (`session.py`), ohne Netzwerk testbar
### 6.1 `RunSession(runner_factory, clock)`
- `runner_factory: Callable[[RunPlan, RunnerHooks], RunResult]` führt einen Lauf blockierend aus.
  - `RunnerHooks` liefert `recorder`, `human` (`WebHumanGate`) und `stop_requested`.
  - In Tests ist das ein Fake, im Container `live.py`.
- `start(plan) -> None`
  - Läuft schon ein Lauf, kommt `SessionBusy` (HTTP 409).
  - Sonst startet ein **Daemon-Thread**. Danach meldet sich die Sitzung sofort zurück.
- `stop() -> None`
  - setzt das Stopp-Flag und löst eine wartende Rückfrage mit `False` aus
  - Ohne laufenden Lauf: keine Wirkung, kein Fehler
- `answer(request_id: int, approved: bool) -> bool`
  - beantwortet die offene Rückfrage mit passender ID
  - liefert `False`, wenn keine passende offen ist (HTTP 409)
- `subscribe() -> Subscription`
  - liefert eine thread-sichere Warteschlange mit allen **bisherigen** Ereignissen des aktuellen bzw. letzten Laufs (Replay), danach mit neuen Ereignissen
  - `unsubscribe(sub)` meldet ab
- **Ereignisse** sind die Dicts aus Abschnitt 7, nummeriert mit `id` ab 1 pro Lauf.
  - Bei `start` wird zuerst `{"type": "run_started", "template", "goal", "verified", "max_cost_usd"}` gesendet.
  - Am Ende kommt genau ein `end`-Ereignis, auch wenn `runner_factory` eine Ausnahme wirft. Dann gilt `state="fehlgeschlagen"`, `cause="crash"`, und `reason` nennt nur den Typnamen der Ausnahme.
- Ein neuer Lauf leert das Replay.
- Die Usage-Summe (`totals`) wird aus den `usage`-Feldern der `RecordedEvent`s aufaddiert.

### 6.2 Übergabe an Server-Threads
`RunSession` kennt kein asyncio. Die App liest die Warteschlange über `anyio.to_thread.run_sync(sub.get, timeout)` oder pollt mit kurzem Timeout. Wichtig: Das Event-Loop wird nie blockiert.

### 6.3 `WebHumanGate.confirm(action, reason) -> bool`
- sendet `{"type": "confirm_request", "request_id", "action": <dict>, "reason"}`
- wartet dann auf `answer`, den Stopp oder den Timeout (**120 s**, über den Konstruktor einstellbar)
- Ergebnis:
  - **Ja** → `True`
  - **Nein, Stopp oder Timeout** → `False`
- danach `{"type": "confirm_done", "request_id", "approved", "by": "human" | "stop" | "timeout"}`
- Die Wartezeit zählt wie bisher nicht zum Zeitbudget, das regelt der Runner.

## 7. UI-Ereignisse (`events.py`), pure Funktionen
`to_ui_event` liefert für folgende `RecordedEvent`s ein Ereignis, sonst `None`:
- **Verlassen von DECIDE** (`from_state == decide`): `{"type": "decision", "step", "action": <kurz>, "rationale", "input_tokens", "output_tokens", "cost_usd": str}`. Die Token- und Kostenwerte sind **Summen** bis hierher.
  - `<kurz>`: `{"kind", "x"?, "y"?, "to_x"?, "to_y"?, "text"?, "keys"?}`. Koordinaten sind in **Bildschirmpixeln**, so wie die Aktion im Laufkern steht. Text wird wie in `cli._shorten` auf 60 Zeichen gekürzt.
- **Übergang EXECUTE → VERIFY** (`event == executed`): `{"type": "executed", "step", "action": <kurz>}`. Daraus zeichnet die Seite den Ring.
  - Bei `click` und `scroll` an `(x, y)`, bei `drag` an Start und Ziel.
- **Ereignisse mit `fault`, `deny`, `rejected`, `loop_detected`, `screen_mismatch`, `goal_rejected_repeatedly`:** `{"type": "problem", "step", "event", "detail"}`.

`end_event(result, verified)` liefert `{"type": "end", "state", "cause", "reason", "steps", "input_tokens", "output_tokens", "cost_usd", "verified"}`.

## 8. Webserver (`app.py`, Starlette)
**Routen:**

| Methode und Pfad | Verhalten |
|---|---|
| `GET /` | `static/index.html` |
| `GET /static/...`, `GET /novnc/...` | Dateien (noVNC aus `novnc_dir`) |
| `GET /api/templates` | `[{"name", "title", "goal"}]`, sortiert nach Name |
| `POST /api/start` | JSON `StartRequest`, 202 `{"ok": true}`. Unbekannte Vorlage oder ungültige Werte: 422 mit Meldung ohne Eingabewerte. Läuft schon ein Lauf: 409 |
| `POST /api/stop` | 202 |
| `POST /api/confirm` | JSON `{"request_id": int, "approved": bool}`, 200 oder 409 |
| `GET /api/events` | SSE (`text/event-stream`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`). Pro Ereignis `id: <id>` und `data: <json>`. Alle 15 s ein Kommentar `: ping` |
| `WS /vnc` | Proxy zu `vnc_address` (Standard `127.0.0.1:5900`), Bytes in beide Richtungen. Bietet der Client das Subprotokoll `binary` an, wird es angenommen. Schließt eine Seite, wird auch die andere geschlossen |

**Sicherheit (hart):**
1. Host-Allowlist (`TrustedHostMiddleware`): Standard `localhost` und `127.0.0.1`. Andere Hosts bekommen 400.
2. **POST** und **WebSocket** nur mit einem `Origin` aus `allowed_origins` (Standard `http://localhost:8080` und `http://127.0.0.1:8080`). Fehlt der Origin oder ist er fremd: POST 403, WebSocket wird vor `accept` geschlossen.
3. POST nur mit `Content-Type: application/json`, sonst 415. Keine CORS-Header.
4. Der API-Key wird nie über die UI übertragen und erscheint in keiner Antwort und keinem Ereignis.
5. Budgetgrenze serverseitig (Abschnitt 4), nur ein Lauf gleichzeitig.

Die SSE-Erzeugung ist eine eigene async-Funktion `event_stream(sub, ping_seconds)`, testbar ohne TestClient. Sie endet nach dem `end`-Ereignis **nicht**. Weitere Läufe folgen im selben Strom, `run_started` trennt sie.

## 9. Seite (`static/`)
- Kein Build-Schritt, kein Framework. ES-Module, `import RFB from '/novnc/core/rfb.js'`.
- **noVNC:**
  - `new RFB(container, 'ws://' + location.host + '/vnc')`
  - `viewOnly = true`, `scaleViewport = true`, `resizeSession = false`, `clipViewport = false`
- **Overlay:**
  - absolut über dem Container, `pointer-events: none`
  - **Umrechnung:** `r = canvas.getBoundingClientRect()`, `o = overlay.getBoundingClientRect()`, `s = r.width / 1280`, `px = r.left - o.left + x*s`, `py = r.top - o.top + y*s`. Die Breite kommt aus der Aufgabe (`screen`), nicht fest verdrahtet.
  - **Ring:**
    - rot, wächst in 0,6 s von 8 auf 40 px Radius und blendet aus
    - dazu ein kleines Label mit der Schrittnummer
    - Drag: Ring an Start und Ziel und eine Linie dazwischen
  - Beim Tippen erscheint unten im Overlay für 1,5 s ein Band „⌨ <Text>“, bei `key` „⌨ ctrl+s“.
- **Linke Spalte:**
  - Vorlagen-Auswahl, die das Textfeld füllt; Textfeld mit 500 Zeichen
  - Budgetfeld (Standard 0,10 $, max. 0,30 $)
  - Start und Stopp, Start ist gesperrt, solange ein Lauf aktiv ist
  - Statuszeile mit Zustand, Schritt, Tokens und Kosten und einem Balken Kosten gegen Budget
  - Log: pro Schritt Nummer, Aktion, Begründung; Probleme gelb
  - Rückfrage: auffälliger Kasten mit Aktion, Grund und Ja/Nein
  - Endkarte: Endzustand farbig, Ursache, Grund, der Hinweis „vom Menschen bestätigt“ nur bei Endzustand `ERFOLG` mit `verified=false`, nicht bei anderen Endzuständen
- **Alle Texte aus Ereignissen nur per `textContent`.**
- SSE mit `EventSource('/api/events')`. Nach einem Neuladen der Seite stellt das Replay den Stand wieder her.
- POSTs mit `fetch` und `Content-Type: application/json`. Der Origin wird vom Browser gesetzt.
- Gestaltung: dunkles, ruhiges Layout. Der Bildschirm nimmt etwa 70 % der Breite ein, die Seite funktioniert ab 1280 px Fensterbreite.

## 10. Container
- **Dockerfile:**
  - apt `x11vnc`
  - noVNC **1.7.0** als GitHub-Tarball (`https://github.com/novnc/noVNC/archive/refs/tags/v1.7.0.tar.gz`) mit **SHA256-Prüfung** im Dockerfile. Nur `core/` und `vendor/` nach `/opt/novnc`.
  - Python-Abhängigkeiten in `pyproject.toml` gepinnt: `starlette==1.10.0`, `uvicorn==0.55.0`, `websockets==17.4`. Für die Tests `httpx2` (ist schon Dev-Abhängigkeit).
  - `EXPOSE 8080`
- **`entrypoint.sh`, neuer Modus `ui`:**
  1. Xvfb, openbox und Demo-Server wie bisher
  2. `x11vnc -display :99 -rfbport 5900 -localhost -viewonly -shared -forever -nopw -quiet -nocursorshape -nocursorpos -cursor most` in einer Watchdog-Schleife (Neustart nach Absturz)
  3. Aufnahme der ganzen Sitzung nach `/out/ui.mp4` wie bisher
  4. `python -m click_agent ui`
- **Aufruf für den Nutzer:** `docker run --rm -it --env-file .env -p 127.0.0.1:8080:8080 -v "${PWD}/out:/out" click-agent-sandbox ui`. Port 5900 wird **nicht** veröffentlicht.
- **Live-Prüfung ohne Kosten (developer):**
  1. Container im Modus `ui` mit einem Dummy-Key starten.
  2. `GET /` und `/api/templates` per curl prüfen.
  3. WebSocket-Handshake auf `/vnc` prüfen, es muss das RFB-Banner `RFB 003.008` zurückkommen.
  4. Ein POST mit fremdem Origin ergibt 403.
  5. **Keinen** Lauf starten.

## 11. Garantien (Tests, ohne Netzwerk und ohne Modell)
1. **Laufkern:**
   - `STOPPED` in OBSERVE führt zu ABGEBROCHEN mit `stopped_by_human`.
   - Der Stopp hat Vorrang vor dem Budget, die Bildschirmprüfung kommt vorher.
   - Ein Ausnahmefehler in `stop_requested` führt zu CRASH.
   - Ein Stopp nach n Schritten ergibt genau n StepRecords.
   - Alle anderen Paare mit `STOPPED` werfen `InvalidTransition`. Das gilt auch als Property über alle Zustände.
2. **Begründung:**
   - `rationale` steht nur auf dem DECIDE-Ausgang, der Default ist `""`.
   - Im Adapter:
     - Text vor Thinking
     - Leerraum wird zusammengefasst
     - Steuerzeichen werden entfernt
     - bei 300 Zeichen Kürzung mit `…`
     - leer, wenn nichts da ist
     - bei zwei Requests die zweite Antwort
     - der System-Prompt enthält den neuen Satz
     - der Verlauf bleibt unverändert
   - Property: Die Länge ist ≤ 301 und es gibt keine `Cc`-Zeichen.
3. **`build_run_plan`:**
   - Vorlagenziel ergibt `verified=True` mit Zielprüfung, Freitext `verified=False` und `RunPlan.goal=None`
   - `ui/live.py` übergibt bei `RunPlan.goal=None` den Wert `goal_check=None` an den Runner (kein neues Feld im `RunPlan`, `ClaimedGoalCheck` entfällt)
   - Neue öffentliche, testbare Funktion in `ui/plan.py`: `goal_check_for(plan: RunPlan, runner: CommandRunner) -> GoalCheck | None`. Sie gibt bei `plan.goal is None` (Freitext) `None` zurück, sonst `build_goal_check(plan.goal, runner)` (aus `click_agent.sandbox.goal`). `ui/live.py` nutzt nur diese Funktion (mit `SubprocessRunner()`) und übergibt das Ergebnis als `goal_check` an den Runner. Grund: `live.py` läuft nur im Container und ist nicht testbar, die Entscheidung Freitext → keine maschinelle Prüfung soll aber getestet sein.
   - Grenzen für Budget, Schritte und Zeit
   - 422-Fälle: leer, mehr als 500 Zeichen, Kosten ≤ 0 oder > 0.30, unbekannte Felder
   - Zielpfad außerhalb von `/out/` ergibt einen Fehler
4. **`events.py`:** Abbildung jedes Falls aus Abschnitt 7, die Summen, die Kürzung auf 60, `None` für andere Ereignisse.
5. **`RunSession`** mit Fake-`runner_factory`:
   - Replay
   - 409 bei einem zweiten Start
   - Stopp setzt das Flag und löst die Rückfrage mit `False` (`by="stop"`)
   - Antwort mit falscher ID ergibt `False`
   - Timeout ergibt `False`
   - Bei einer Ausnahme in der Fabrik kommt genau ein `end` mit `crash`, die Meldung enthält nur den Typnamen
   - IDs sind fortlaufend
   - Thread-Sicherheit: mehrere Abonnenten bekommen alle Ereignisse in gleicher Reihenfolge
6. **App (TestClient):**
   - fremder Host ergibt 400
   - POST ohne bzw. mit fremdem Origin ergibt 403
   - falscher Content-Type ergibt 415
   - Start ergibt 202, ein zweiter 409
   - confirm ergibt 200 bzw. 409
   - templates
   - `/novnc/` liefert Dateien aus einem Test-Ordner, Pfad-Traversal ergibt 404
   - WebSocket mit fremdem Origin wird abgelehnt
   - Der WebSocket-Proxy gegen einen lokalen Fake-TCP-Server (Port 0) leitet Bytes in beide Richtungen weiter
   - `event_stream` liefert das korrekte SSE-Format inklusive `id` und Ping
7. **Sicherheit:** Ein markanter Test-Key erscheint in keiner Antwort und keinem Ereignis.
8. **Statische Seite:**
   - `index.html` lädt `app.js` als Modul
   - `app.js` enthält kein `innerHTML` mit Ereignisdaten. Geprüft wird per Test, dass `innerHTML` nicht vorkommt.

## 12. Technik-Recherche (Kurzfassung, 2026-12-06)
- **x11vnc 0.9.16 (bookworm):**
  - Upstream wird nicht mehr gepflegt, für eine lokale view-only-Demo reicht es.
  - `-viewonly` wirkt serverseitig.
  - `-nocursorshape -nocursorpos` zeichnet den Agenten-Cursor ins Bild.
  - Anthropic startet x11vnc ohne `-viewonly` und veröffentlicht die Ports auf allen Interfaces. Für die Sicherheit ist das **kein** Vorbild.
- **noVNC:** Debian-Paket 1.3.0 ist alt und zieht nodejs und Python 3.11 mit, deshalb Tarball 1.7.0 (MPL-2.0). `showDotCursor` gibt es nicht mehr. `localhost` gilt als Secure Context.
- **Starlette 1.10.0, uvicorn 0.55.0, websockets 17.4 (BSD-3):** ein Prozess, ein Port, WebSocket-Proxy selbst gebaut. Das ist einfacher als websockify mit zweitem Port und erlaubt eine Origin-Prüfung.
- **TestClient:** streamt nicht nebenläufig, deshalb wird `event_stream` separat getestet.
- **Begründung:**
  - Haiku 5.5 denkt adaptiv und hat keine Progress Updates. Deshalb ist ein Satz pro Aktion im Prompt die verlässlichste Quelle.
  - Thinking-Blöcke müssen unverändert zurück in den Verlauf.
- **Sicherheit:** Bindung an `127.0.0.1`, Host-Allowlist gegen DNS-Rebinding, Origin-Prüfung für POST und WebSocket gegen CSRF und Cross-Site WebSocket Hijacking, nur JSON, keine CORS-Header.

## 13. Klarstellungen 1.1 (Rückfragen des `test-writer`, vom Hauptagent nach Empfehlung festgelegt, 2026-12-06)
1. **Stopp auch vor DECIDE.**
   - Grund: `VERIFY → VERIFIED` führt direkt zu DECIDE. OBSERVE kommt nur am Anfang, nach Fehlern und nach nicht erreichtem Ziel. Ohne diese Prüfung würde ein Stopp im normalen Ablauf nicht greifen.
   - Neue Zeile `(DECIDE, STOPPED) → ABGEBROCHEN`.
   - `_on_decide` prüft `stop_requested()` **als Erstes**, vor `count_step` und vor dem Öffnen des Schritts. Es entsteht also kein StepRecord, und `decide` wird nicht aufgerufen.
   - Gleiche Endursache und gleicher Grund wie in Abschnitt 2. Eine Ausnahme dort führt zu CRASH.
   - Für alle übrigen Paare mit `STOPPED` gilt weiter `InvalidTransition`.
   - Ein Stopp wirkt also spätestens nach dem laufenden Modellaufruf bzw. der laufenden Aktion.
2. `DECIDE → FAULT` (Entscheidungsfehler) ergibt ein `problem`-Ereignis, keine `decision`. `decision` gibt es nur für die übrigen Übergänge aus DECIDE.
3. `totals` enthalten das aktuelle Ereignis bereits.
4. `keys` in der Kurzform ist eine Liste von Strings.
5. `RunPlan` bekommt `template_name: str`. `run_started.template` ist dieser Name.
6. Der Timeout der Rückfrage wird über `RunSession(..., confirm_timeout: float = 120.0)` eingestellt und an `WebHumanGate` weitergereicht.
7. `vnc_address` ist ein String `"host:port"`.
8. `load_templates` wirft `ValueError`, wenn `goal.path` nach der Normalisierung nicht unter `/out/` liegt.
9. `task.goal` wird getrimmt gespeichert.
10. `max_cost_usd` wird nur als String angenommen (strict). Eine JSON-Zahl ergibt 422.
11. **Begründung im Adapter:**
    1. Blöcke mit einem Leerzeichen verbinden.
    2. Steuerzeichen entfernen, Zeilenumbrüche und Tabs vorher in Leerzeichen umwandeln.
    3. Leerraum zusammenfassen und trimmen.
    4. Kürzen.
12. **Zieldatei vor dem Start:** Die Sitzung löscht die Zieldatei `plan.goal.path`, nur wenn `plan.goal` ein `FileGoal` ist, vor dem Aufruf von `runner_factory`, im Lauf-Thread. Fehlt die Datei, ist das kein Fehler.
13. Die Sitzung markiert den Lauf als beendet, **bevor** sie `end` sendet. Ein Start direkt nach dem Empfang von `end` gelingt also immer.
14. Reihenfolge der Prüfungen bei POST: Host (400), Origin (403), Content-Type (415), JSON und Werte (422).
15. Ungültiges JSON ergibt 422.
16. `to_ui_event` gibt für `(DECIDE, STOPPED)` `None` zurück. Den Stopp meldet das `end`-Ereignis. Dasselbe gilt für `(OBSERVE, STOPPED)`.
17. **Befunde aus der Umsetzung, vom Hauptagent bestätigt (2026-12-06):**
    - `BudgetLimits.max_cost_usd` nimmt auch einen Dezimal-String an, z. B. aus einem Dict. `float` und `int` werden weiter abgelehnt.
    - Die Host-Allowlist gilt nur für HTTP. Der WebSocket `/vnc` ist geschützt durch die Origin-Prüfung vor `accept` und durch den Port, der nur an 127.0.0.1 gebunden ist. DNS-Rebinding fällt damit an der Origin-Prüfung auf.
    - Ein anstehender Stopp hat in VERIFY Vorrang vor einem erschöpften Budget. Der Lauf geht weiter nach DECIDE und endet dort mit `stopped_by_human`.
    - `run_started` enthält zusätzlich `screen {width, height}`, damit die Seite die Ringe richtig positionieren kann.
