# Spezifikation: Claude-Adapter (Meilenstein 1, Baustein 3)

**Stand:** 2026-12-06 · **Status:** Version 1.3 (is_error nur Text, Bild als eigener Block, Abschnitt 6); 1.2 (Klarstellungen aus den Tests, Abschnitt 12); 1.1 (408 und 499 vorübergehend, Entscheidung des Nutzers 2026-12-06); 1.0 freigegeben am 2026-12-06 (einschließlich der drei Hauptagent-Entscheidungen: ImageScaler, refusal, Kontextfenster)
**Grundlage:**
- [RECHERCHE-CLAUDE-ADAPTER.md](RECHERCHE-CLAUDE-ADAPTER.md) (Fakten zur API)
- [RECHERCHE-HARNESS.md](RECHERCHE-HARNESS.md), Abschnitt F (Modellwahl)
- [SPEC-LAUFKERN.md](SPEC-LAUFKERN.md) (Protocols und Fehlerzähler)
- [SPEC-GEOMETRIE.md](SPEC-GEOMETRIE.md) (Umrechnung)
- Entscheidungen vom 2026-12-06 in [PROTOKOLL.md](PROTOKOLL.md)

## 1. Ziel
Der `ClaudeDecider` setzt das Protocol `Decider` um, also `decide(ctx) -> Decision`. Er macht dabei vier Dinge:
1. Er übersetzt Aufgabe und Screenshot in einen Request an die Messages API mit `computer_toolset_20260801`.
2. Er übersetzt Claudes Antwort in **genau eine** unserer `Action`s. Die Koordinaten rechnet er dabei vom Bild auf den Bildschirm um.
3. Er rechnet die Kosten exakt in `Decimal`.
4. Bei Fehlern meldet er `DecisionError`, damit der Laufkern sie zählt, oder er wirft einen dauerhaften Fehler. Der beendet den Lauf (`CRASH`).

**Das Modell schlägt nur vor.** Policy, Bestätigung, Ausführung und Zielprüfung bleiben beim Laufkern. Der Adapter vertraut keiner Eingabe von Claude und prüft jede.

**Nicht enthalten** (spätere Bausteine):
- das Verkleinern der Pixel selbst (eigene Pillow-Umsetzung von `ImageScaler`, siehe Abschnitt 7)
- Compaction bzw. Kürzen des Verlaufs
- Zoom, Eskalation, Opus als Fallback
- Aufzeichnen des Thinking-Texts
- echter API-Aufruf in Tests

## 2. Modul und öffentliche Namen
`src/click_agent/deciders/claude.py`: `ClaudeConfig`, `ClaudeModel`, `ClaudeDecider`, `MessagesClient`, `ImageScaler`, `ClaudeFatalError`, `PRICES`, `cost_of`.
- Tests importieren nur diese Namen.
- Typ-Konventionen wie im Laufkern: Pydantic, frozen, `extra="forbid"`, Geld als `Decimal`.
- Neue Abhängigkeit: `anthropic==2.17.0` (fest gepinnt in `uv.lock`). Die SDK-Typen (`anthropic.types.Message` und die Exceptions) nutzt nur dieses Modul.

## 3. Konfiguration
| Name | Inhalt |
|---|---|
| `ClaudeModel` | `Literal["claude-sonnet-5-5", "claude-haiku-5-5"]` |
| `ClaudeConfig` | `model: ClaudeModel = "claude-sonnet-5-5"`, `max_tokens: int = 16000` (> 0), `effort: Literal["medium"] = "medium"`, `timeout_seconds: float = 90.0` (> 0) |
| `MessagesClient` | Protocol: `create(params: Mapping[str, object]) -> anthropic.types.Message` |
| `ImageScaler` | Protocol: `scale(png: bytes, size: ImageSize) -> bytes`. Liefert ein PNG genau in `size`. |
| `ClaudeDecider(config, client, scaler)` | **eine Instanz pro Lauf**, mit Zustand (Gesprächsverlauf) |

- Der Adapter liest **keine Umgebungsvariablen und keinen API-Key**. Den echten Client baut der Aufrufer. Dabei gilt: `max_retries=0` und `timeout=config.timeout_seconds` (Entscheidung des Nutzers).
- Eine Hilfsfunktion dafür ist nicht Teil dieses Bausteins.

## 4. Request
Jeder Request enthält:
- `model`, `max_tokens`
- `system`: fester deutscher oder englischer Prompt mit `cache_control: {"type": "ephemeral"}`. Der Inhalt ist frei, Tests prüfen nur, dass er da ist.
- `tools`:
  - **(a)** `{"type": "computer_toolset_20260801", "configs": {...}}`. Folgende Member sind **aus** (`enabled: false`): `zoom`, `mouse_move`, `left_mouse_down`, `left_mouse_up`, `hold_key`, `cursor_position`. Alle anderen bleiben an, auch `screenshot`.
  - **(b)** Eigenes Tool `finish` mit Eingabe `{"status": "success" | "failure", "reason": string}`, beide Pflicht.
  - **(c)** Eigenes Tool `ask_human` mit Eingabe `{"question": string}`, Pflicht.
- `tool_choice: {"type": "auto", "disable_parallel_tool_use": true}`
- `thinking: {"type": "adaptive", "display": "summarized"}`, `output_config: {"effort": "medium"}`
- `cache_control: {"type": "ephemeral"}` auf oberster Ebene
- `messages`: der bisherige Verlauf und neu angehängt die aktuelle Nutzer-Nachricht (Abschnitt 6)

**Geometrie:**
- Der Adapter baut `ScreenGeometry.for_screen(ctx.task.screen)`.
- Jeder Screenshot wird mit `scaler.scale(ctx.observation.image, geometry.image)` auf die Bildgröße gebracht und als `{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ...}}` gesendet.
- Weicht `ctx.observation.size` von `ctx.task.screen` ab, ist das ein `DecisionError`. Der Laufkern prüft das zwar schon (`screen_mismatch`), der Adapter verlässt sich aber nicht darauf.

## 5. Antwort → Aktion
Der Adapter wertet die Antwort in dieser Reihenfolge aus.

**1. `stop_reason`:**

| `stop_reason` | Ergebnis |
|---|---|
| `tool_use`, `end_turn` | weiter mit Punkt 2 |
| `max_tokens` | `DecisionError` (Antwort abgeschnitten) |
| `refusal` | `RequestInput`, Frage nennt „abgelehnt“ und die Kategorie aus `stop_details`, falls vorhanden |
| `model_context_window_exceeded` | `ClaudeFatalError` |
| jeder andere Wert | `DecisionError` |

**2. Tool-Aufrufe:** Es zählt das **erste** `tool_use` in `content`. Hat die Antwort weitere `tool_use`-Blöcke, bekommen sie im nächsten Request `is_error: true` und den Text „Not executed: an earlier computer action in this turn failed.“

**3. Ohne `tool_use`:** Die Texte aller `text`-Blöcke werden mit Leerzeile verbunden.
- Ist das Ergebnis nicht leer, entsteht `RequestInput(question=<Text>)`. **Reiner Text gilt nie als Erfolg** (Entscheidung des Nutzers). So werden auch Rückfragen der Injection-Klassifikatoren abgefangen.
- Ist er leer, ist das ein `DecisionError` („leere Antwort“).

**4. Abbildung des `tool_use`** (Member aus dem Toolset, Koordinaten `[x, y]` in Bildpixeln):

| Tool | Aktion |
|---|---|
| `left_click`, `right_click`, `middle_click` | `Click(point, button=left/right/middle, count=1)` |
| `double_click`, `triple_click` | `Click(point, button="left", count=2 bzw. 3)` |
| `left_click_drag` | `Drag(start, end)` aus `start_coordinate` und `coordinate` |
| `scroll` | `Scroll(point, dx, dy)`, Werte siehe unten |
| `type` | `TypeText(text)` |
| `key` | `Key(keys)`, `text` an `+` getrennt, zum Beispiel `"ctrl+s"` → `("ctrl", "s")` |
| `wait` | `Wait(seconds=duration)` |
| `finish` (eigenes Tool) | `Finish(claimed=status, reason=reason)` |
| `ask_human` (eigenes Tool) | `RequestInput(question=question)` |
| `screenshot` | kein Ergebnis, siehe Punkt 5 |

- **Scroll:** `up` ergibt `dy=-amount`, `down` ergibt `dy=+amount`, `left` ergibt `dx=-amount`, `right` ergibt `dx=+amount`. Der jeweils andere Wert ist 0. Die Einheit sind Raddrehungen.
- **Umrechnung:** Jede Koordinate geht über `geometry.to_display(ImagePoint(x, y))`.

**`DecisionError` gibt es bei:**
- fehlender `coordinate` bei Klick oder Scroll
- nicht leerem `text` bei Klick, Drag oder Scroll (gedrückte Taste)
- `repeat` ungleich 1 bei `key`
- unbekanntem bzw. abgeschaltetem Tool
- falschem Typ eines Feldes
- Koordinate außerhalb des Bildes (`OutOfImageError`)
- jeder anderen `ValidationError` beim Bau der Aktion, zum Beispiel einem unbekannten Tastennamen nach der Normalisierung

**Grundsatz:** Fehler beim Abbilden werden **nie** als andere Ausnahme weitergegeben. Sonst würde der Laufkern `CRASH` melden. Die Grenzen von Werten wie `wait` ≤ 10 s, Textlänge und Scroll-Weite prüft weiter die Policy, nicht der Adapter.

**5. `screenshot`:** Der Adapter beantwortet den Aufruf sofort mit dem aktuellen, verkleinerten Bild und fragt Claude erneut. Das passiert höchstens **einmal pro `decide`**.
- Kommt danach wieder `screenshot`, ist das ein `DecisionError`.
- Die Usage beider Requests wird summiert und als **eine** `Usage` zurückgegeben (Entscheidung des Nutzers).

## 6. Verlauf
- **Neues Gespräch:** `ctx.history` ist leer. Der Adapter leert seinen Verlauf. Die erste Nutzer-Nachricht enthält das Ziel `ctx.task.goal` als Text und den Screenshot.
- **Weiter:** Der Verlauf wird **nur angehängt, nie gekürzt oder geändert**. Antworten von Claude kommen vollständig und unverändert zurück in den Verlauf, auch `thinking` mit `signature` und `redacted_thinking`.
- **Offene `tool_use`:** Jedes `tool_use` aus der letzten Antwort bekommt in der nächsten Nutzer-Nachricht genau ein `tool_result` mit `toolset_name: "computer"` (nur bei Toolset-Membern), in der Reihenfolge der Blöcke.
  - Das erste `tool_use` wird nach `ctx.history[-1]` beantwortet:
    - `executed`: Inhalt ist das neue Bild, kein `is_error`.
    - `denied`, `rejected`, `execution_error`, `decision_error`, `goal_not_met`: `is_error: true`. Inhalt ist **nur** `detail` als Text. Das neue Bild steht als eigener `image`-Block in derselben Nutzer-Nachricht **hinter allen** `tool_result`-Blöcken (Version 1.3, Live-Befund).
  - Andere Ausgänge beenden den Lauf, es gibt also kein weiteres `decide`.
- **Keine offenen `tool_use`:** Der Fall tritt etwa nach einer leeren Antwort auf. Die Nutzer-Nachricht enthält dann einen kurzen Hinweistext und das neue Bild. Damit wird eine leere Antwort nie unverändert wiederholt.
- **Nach einem Fehler beim Abbilden** (zum Beispiel einer Koordinate außerhalb) steht der Grund in `detail` des StepRecord und erreicht Claude so beim nächsten Mal.
- **Live-Befund 2026-12-06 (Haiku 5.5, Version 1.3):** Die API lehnt `is_error` mit Bild ab (400, `all content must be type text if is_error is true`). Text im `tool_result` und das Bild als eigener Block dahinter wird angenommen (Probe des Hauptagenten). Deshalb gilt die Regel oben.

## 7. Kosten
- `PRICES: Mapping[ClaudeModel, ...]` mit `Decimal`-Preisen in $ pro Million Tokens, Stand 2026-12-06:

  | Modell | Input | Cache-Schreiben 5 min | Cache-Schreiben 1 h | Cache-Lesen | Output |
  |---|---|---|---|---|---|
  | Sonnet 5.5 | 2 | 2,50 | 4 | 0,10 | 10 |
  | Haiku 5.5, Request ≤ 100.000 Input-Tokens | 0,10 | 0,125 | 0,20 | 0,01 | 0,50 |
  | Haiku 5.5, Request > 100.000 Input-Tokens | 0,50 | 0,625 | 1 | 0,05 | 2,50 |

  Gezählt wird der gesamte Input: `input_tokens`, Cache-Schreiben und Cache-Lesen.
- `cost_of(model, usage) -> Usage` rechnet aus dem SDK-`usage` einer Antwort:
  - `input_tokens` = `input_tokens` + `cache_creation_input_tokens` + `cache_read_input_tokens`
  - `output_tokens` = `output_tokens` (enthält das Thinking)
  - `cost_usd` = Σ (Tokens · Preis) / 1.000.000, **exakt** in `Decimal`, nie über `float`
- **Cache-Schreiben:** Liegt die Aufteilung `cache_creation.ephemeral_5m_input_tokens` / `ephemeral_1h_input_tokens` vor, gilt sie. Sonst gilt alles als 5 Minuten.
- **Fehlende Felder** (`None`) zählen als 0.
- **`DecisionError` nach einer Antwort** (Fehler beim Abbilden, leere Antwort, `max_tokens`) trägt die `Usage` dieser Antwort. Grund: fehlerhafte Antworten zählen ins Kostenbudget (Laufkern).
- **Fehler ohne Antwort** (HTTP-Fehler, Timeout) gibt es mit `usage=None`.

## 8. API-Fehler (Entscheidung des Nutzers: nach Art trennen)

| Fehler aus dem SDK | Ergebnis |
|---|---|
| `RateLimitError` (429), `OverloadedError` (529), `InternalServerError` (5xx, inkl. Unterklassen wie 503/504), `RequestTimeoutError` (408), `ClientClosedRequestError` (499), `APIConnectionError` inkl. `APITimeoutError` | `DecisionError(usage=None)`. Der Laufkern zählt ihn, wiederholt wird über seinen Fehlerzähler. |
| `AuthenticationError` (401), `PermissionDeniedError` (403), `BadRequestError` (400), `ContentTooLargeError` (413), jeder andere `APIStatusError` | `ClaudeFatalError`. Der Laufkern meldet `CRASH` und damit `FEHLGESCHLAGEN`. Eine Wiederholung brächte nichts (fail closed). |

- **Reihenfolge beachten:** `OverloadedError` und 5xx-Unterklassen erben von `InternalServerError`, `APITimeoutError` von `APIConnectionError`. Erst die vorübergehenden Klassen prüfen, dann `APIStatusError` als Rest.
- Meldungen enthalten Statuscode und Fehlertyp, **nie** den API-Key oder Request-Inhalte wie Bilder.

## 9. Garantien (Tests)
1. `decide` gibt **genau eine** gültige `Action` zurück oder wirft `DecisionError` bzw. `ClaudeFatalError`. Andere Ausnahmen gibt es nicht, egal was Claude antwortet. Geprüft wird das per Property-Test mit beliebigen `tool_use`-Eingaben.
2. Jede `Point`-Koordinate einer Aktion liegt auf dem Bildschirm (`0 <= x < W`, `0 <= y < H`).
3. Jedes `tool_use` einer Antwort bekommt im folgenden Request genau ein `tool_result` mit derselben ID. Nichts bleibt unbeantwortet.
4. Der Verlauf wächst nur. Request n ist ein Präfix von Request n+1, abgesehen vom Feld `cache_control` auf oberster Ebene.
5. Antwortblöcke von Claude, auch `thinking` mit `signature`, kommen unverändert im nächsten Request an.
6. `Usage.cost_usd` ist exakt nach Abschnitt 7. Bei `screenshot` ist sie die Summe beider Requests.
7. Reiner Text am Ende wird nie zu `Finish(success)`.
8. Jeder Request erfüllt Abschnitt 4: Toolset-Konfiguration, eigene Tools, `thinking`, `effort`, Bilder in `geometry.image`.

## 10. Tests (Hinweise für den `test-writer`)
- **Unit-Tests mit einem Fake-`MessagesClient`:**
  - Der Fake gibt vorbereitete Antworten zurück, gebaut mit `anthropic.types.Message.model_validate(...)` nach den Beispielen der Doku.
  - Er speichert die Requests, damit sich ihr Inhalt prüfen lässt.
- **`ImageScaler`:** ein Fake, der ein festes PNG liefert und die gewünschte Größe protokolliert.
- **Ein Integrationstest** über den echten `anthropic.Anthropic`-Client mit `httpx2.MockTransport`. Er prüft die Fehlerabbildung aus Abschnitt 8 mit echten HTTP-Statuscodes und ein Mal den gesamten Weg einer Antwort.
- **Kein echter API-Aufruf** (Teststrategie).
- **Beispiele:**
  - jede Zeile der Tabellen in Abschnitt 5 und 8
  - Scroll in alle vier Richtungen
  - `"ctrl+s"` und `"Return"`
  - Koordinate direkt außerhalb (`x = w`)
  - zwei `tool_use` in einer Antwort
  - `screenshot` einmal und zweimal
  - leere Antwort
  - Kosten bei Haiku genau bei 100.000 und 100.001 Input-Tokens
  - Usage ohne Feld `cache_creation`
- **Zusammen mit `run`:** ein Lauf mit `ClaudeDecider`, Fake-Client und Fake-Umgebung bis `ERFOLG`. Dazu ein Lauf, in dem 3 × `OverloadedError` zu `too_many_faults` führt.
- Meldetexte per Schlüsselwort prüfen. Keine Domänenobjekte auf Modulebene bauen.
- **Typisierter Platzhalter:** Für den Tests-Commit braucht das neue Modul einen typisierten Platzhalter ([TEST-STRATEGIE.md](TEST-STRATEGIE.md), Schritt 3).

## 11. Offen nach diesem Baustein
- Pillow-Umsetzung von `ImageScaler` (deterministisch, gleiche Bytes bei gleicher Eingabe) und Erzeugen des echten Clients. Beides ist nötig für den ersten Live-Test.
- **Erster Live-Test mit Haiku 5.5** (Kosten etwa 1–2 Cent):
  - `is_error` mit Bild
  - ob die Injection-Klassifikatoren auch in der eigenen Schleife greifen
  - tatsächliche Thinking-Tokens bei `medium`
- Thinking-Text in die Aufzeichnung übernehmen (Erklärbarkeit).

## 12. Klarstellungen 1.2 (Entscheidungen des Nutzers, 2026-12-06)
Beim Schreiben der Tests fielen offene Stellen auf:
1. **Zweiter `screenshot` in einem `decide`:** Der `DecisionError` trägt die **Summe** der Usage beider Requests, wie Garantie 6.
2. **Leere Antwort:** Eine Antwort ohne Blöcke oder nur mit leerem Text kommt **nicht** in den Verlauf. Der nächste Request bringt Hinweistext und neues Bild (Abschnitt 6). Text, der nur aus Leerraum besteht, gilt als leer und ist ein `DecisionError`.
3. **Zahlen:**
   - Koordinaten müssen ganze Zahlen sein. Eine Kommazahl mit ganzem Wert wie `10.0` gilt als `10`. Andere Kommazahlen wie `10.5` sind ein `DecisionError`, ebenso `bool`.
   - `wait.duration` darf eine ganze oder eine Kommazahl sein, die Grenzen prüft die Policy. `bool` ist auch hier keine Zahl, der Wert führt zu einem `DecisionError`. Diese Ergänzung kam beim Mutation Testing hinzu.
   - Zahlen, die sich nicht darstellen lassen (`inf`, `nan`, sehr große Ganzzahlen wie `10**400`), führen ebenfalls zu einem `DecisionError`.
4. **Fehlertyp in Meldungen:** der Klassenname aus dem SDK, zum Beispiel „RateLimitError“, zusammen mit dem Statuscode, sofern vorhanden.
5. **Vom Hauptagent nach Empfehlung festgelegt:**
   - `finish.status` steht im Schema als `enum`.
   - `end_turn` mit `tool_use` wird normal abgebildet.
   - `stop_reason` `compaction` lässt sich mit SDK 2.17.0 nicht darstellen und wird nicht getestet.
   - Ist `detail` bei einem Fehlerausgang leer, enthält das `tool_result` keinen leeren Textblock und keinen leeren Anhang wie „…: “. Ein kurzer Standardtext oder gar kein Text ist erlaubt.
