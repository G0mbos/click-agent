# Recherche: Fakten für den Claude-Adapter (`ClaudeDecider`)

**Stand:** 2026-12-06 · Quelle: Bericht des `researcher`. Primärquellen wurden am 2026-12-06 abgerufen.
- Grundlage: [RECHERCHE-HARNESS.md](RECHERCHE-HARNESS.md), Abschnitte A1–A3 und F.
- Entscheidungen stehen in [PROTOKOLL.md](PROTOKOLL.md).
- „Belegt“ heißt: steht so in der Primärquelle. „Einschätzung“ ist die Folgerung des `researcher`.

**Quellen** (alle unter `https://platform.claude.com/docs/en`):

| Kürzel | Pfad |
|---|---|
| CU | `/agents-and-tools/tool-use/computer-use-tool` |
| TR | `/agents-and-tools/tool-use/tool-reference` |
| API | `/api/messages/create` |
| TH | `/build-with-claude/thinking` |
| PC | `/build-with-claude/prompt-caching` |
| PR | `/about-claude/pricing` |
| VI | `/build-with-claude/vision` |
| CO | `/build-with-claude/compaction-on-demand` |
| CE | `/build-with-claude/context-editing` |
| PX | `/build-with-claude/preserved-thinking/prefix-checks` |
| ER | `/api/errors` |
| SDK | `/cli-sdks-libraries/sdks/python` |
| SR | `/build-with-claude/handling-stop-reasons` |

Dazu PyPI `anthropic` 2.17.0 vom 2026-12-03 (Python ≥ 3.10).

## 1. Aufbau des Requests (belegt: CU, TR, API, TH)
```json
{"model":"claude-sonnet-5-5","max_tokens":16000,
 "system":[{"type":"text","text":"<fester Prompt>","cache_control":{"type":"ephemeral"}}],
 "tools":[{"type":"computer_toolset_20260801",
           "configs":{"zoom":{"enabled":false}}}],
 "tool_choice":{"type":"auto","disable_parallel_tool_use":true},
 "thinking":{"type":"adaptive","display":"summarized"},
 "output_config":{"effort":"medium"},
 "cache_control":{"type":"ephemeral"},
 "messages":[...]}
```
- **Pflichtfelder:** `model`, `max_tokens` und `messages`.
  - Der Toolset-Eintrag braucht nur `type`, keinen `name` und keinen Beta-Header.
  - In `configs` gibt es pro Member nur `enabled` und `defer_loading`. Unbekannte Member und das Abschalten aller Member werden abgelehnt.
- **Bildschirmgröße:** Dafür gibt es kein Feld mehr. `display_width_px` und `display_height_px` werden abgelehnt.
  - Koordinaten beziehen sich immer auf die Pixel des zurückgegebenen Screenshots. Das passt zu [SPEC-GEOMETRIE.md](SPEC-GEOMETRIE.md).
- **System-Prompt:** Die API stellt einen eigenen Computer-Use-System-Prompt voran. Unser `system` gilt trotzdem.
- **Thinking:** `display: "summarized"` ist nötig. Der Default ist `omitted`, dann gibt es keinen lesbaren Text.
  - `max_tokens` zählt das Thinking mit.
  - Sonnet 5.5 lehnt `thinking: disabled` ab.
- **Effort:** Der Default bei Sonnet 5.5 ist `high`, deshalb `medium` ausdrücklich setzen.
- **Kontextfenster:** Sonnet 5.5 und Haiku 5.5 haben jeweils 1M Tokens.
- **Toolset-Aufwand:** etwa 4.520 Tokens, ohne `zoom` etwa 410 weniger. Wie viel das Abschalten anderer Member spart, sagt die Doku nicht.

## 2. Member-Tools (belegt: CU)
Koordinaten sind `[x, y]` in Screenshot-Pixeln, der Ursprung liegt oben links. `text` bei Klicks steht für Modifier wie `shift` oder `ctrl+shift`.

| Member | Eingabe | Unsere Aktion (Einschätzung) |
|---|---|---|
| `left_click`, `right_click`, `middle_click` | `coordinate`?, `text`? | `Click(button, count=1)` |
| `double_click`, `triple_click` | wie oben | `Click(count=2 bzw. 3)` |
| `left_click_drag` | `start_coordinate`, `coordinate`, `text`? | `Drag` |
| `scroll` | `scroll_direction` (up/down/left/right), `scroll_amount`, `coordinate`?, `text`? | `Scroll` |
| `type` | `text` | `TypeText` |
| `key` | `text` (z. B. `"ctrl+s"`), `repeat`? (1–100) | `Key` |
| `wait` | `duration` (s, ≤300) | `Wait` |
| `screenshot` | `{}` | keine Aktion |
| `zoom` | `region` | abgeschaltet |
| `mouse_move`, `left_mouse_down`, `left_mouse_up`, `cursor_position`, `hold_key` | – | abschaltbar |

- **Abschalten:** `configs: {"<member>": {"enabled": false}}`. Ruft Claude ein abgeschaltetes Tool trotzdem auf, antworten wir mit `is_error: true`.
- **tool_result:** braucht `type: "tool_result"`, `tool_use_id` und `toolset_name: "computer"`. Fehlt `toolset_name`, wird es abgelehnt.
  - Der Inhalt ist ein String oder eine Liste mit `{"type":"image","source":{"type":"base64","media_type":"image/png","data":…}}`.
  - Erlaubt sind PNG und JPEG.
- **Bildlimit:** Zu große Bilder werden abgelehnt.
  - Grenze: 2.576 px an der langen Kante bzw. 4.784 Visual Tokens (`⌈w/28⌉·⌈h/28⌉`).
  - Höchstens 10 MB base64 pro Bild.

## 3. Antwort (belegt: API, CU, SR, TH)
- **`content`** enthält die Blöcke `thinking` (mit `signature`), `redacted_thinking`, `text` und `tool_use`.
  - Ein `tool_use` sieht so aus: `{id, name: "left_click", toolset_name: "computer", input}`.
- **`stop_reason`** kann sein: `end_turn`, `tool_use`, `max_tokens`, `stop_sequence`, `pause_turn`, `refusal` (HTTP 200, Kategorie in `stop_details`), `model_context_window_exceeded`, `compaction`.
- **Mehrere tool_use (Batch):** Sie laufen der Reihe nach, beim ersten Fehler wird gestoppt.
  - Die übrigen bekommen `is_error: true` und den Text „Not executed: an earlier computer action in this turn failed.“
  - **Jedes tool_use braucht ein tool_result**, sonst kommt `invalid_request_error`.
- **Regeln für den Verlauf:**
  - Thinking-Blöcke unverändert zurückschicken.
  - Keinen Text-Block direkt hinter tool_results setzen, sonst beendet Claude oft den Turn.
  - Leere Antworten (2–3 Tokens, `end_turn`) nicht unverändert wiederholen.

## 4. Eine Aktion pro `decide`
- **Belegt:** Mit `tool_choice.disable_parallel_tool_use: true` liefert Claude höchstens ein tool_use pro Turn. Die Doku empfiehlt das ausdrücklich für Schleifen mit einer Aktion pro Durchlauf.
- **Einschätzung, Adapter mit Zustand:**
  - Der Adapter ist pro Lauf zustandsbehaftet und merkt sich das offene `tool_use`.
  - Im nächsten `decide` beantwortet er es je nach `history[-1].outcome`:
    - `EXECUTED`: mit dem aktuellen Bild.
    - `DENIED` und `EXECUTION_ERROR`: mit `is_error` und Begründung.
  - Eine leere `history` bedeutet: neues Gespräch.
- **Ende und Rückfrage:** Die Doku kennt nur das Ende per Text ohne Tool-Aufruf. Ein Signal, das „fertig“ von „Rückfrage“ unterscheidet, gibt es nicht.
  - **Einschätzung:** eigene Tools `finish` und `ask_human` neben dem Toolset. Das ist erlaubt (TR).

## 5. Usage und Kosten (belegt: API, PC, PR)
- **Felder in `usage`:**
  - `input_tokens` zählt nur die Tokens nach dem letzten Cache-Breakpoint.
  - Dazu kommen `cache_creation_input_tokens` und `cache_read_input_tokens`, aufgeteilt in `cache_creation.{ephemeral_5m_input_tokens, ephemeral_1h_input_tokens}`.
  - `output_tokens` enthält das Thinking.
  - `output_tokens_details.thinking_tokens` dient nur zur Information.
  - Bei Compaction wird über `iterations[]` summiert.
- **Preise in $/MTok:**

  | Modell | Input | Cache-Schreiben 5 min | Cache-Schreiben 1 h | Cache-Lesen | Output |
  |---|---|---|---|---|---|
  | Sonnet 5.5 | 2 | 2,50 | 4 | 0,10 | 10 |
  | Haiku 5.5, Prompt ≤ 100k | 0,10 | 0,125 | 0,20 | 0,01 | 0,50 |
  | Haiku 5.5, Prompt > 100k | 0,50 | 0,625 | 1 | 0,05 | 2,50 |

  Die 100k-Grenze bei Haiku gilt pro Request, gerechnet mit dem gesamten Input einschließlich Cache.
- **Einschätzung zur Kostenformel:**
  - `cost = (in·P_in + c5m·P_5m + c1h·P_1h + read·P_read + out·P_out) / 1_000_000` mit einer `Decimal`-Preistabelle.
- **Caching:**
  - höchstens 4 Breakpoints, Mindestlänge 512 Tokens, Lookback 20 Blöcke.
  - `cache_control` auf oberster Ebene cacht automatisch bis zum letzten Block.
  - Empfehlung: ein Breakpoint am Ende von `system` und dazu das automatische Caching.

## 6. Mehr als 20 Bilder (belegt: VI, CU, CO, CE)
- **Belegt:** Ab mehr als 20 Bildern pro Request gilt ein strengeres Limit pro Bildseite. Laut Doku ist man sicher, wenn **keine Seite 3.000 px übersteigt**.
  - Insgesamt höchstens 600 Bilder pro Request, Request-Größe höchstens 128 MB.
  - **Folge:** Unser `MAX_IMAGE_SIZE` von 1280×800 bleibt weit darunter, ein vollständiger Verlauf ist damit unproblematisch.
- **Einschätzung zum Umfang:** 30 Schritte ergeben etwa 60–90k Tokens. Bei Haiku liegt das nahe an der 100k-Preisstufe.
- **Belegt, Doku-Empfehlung für Sonnet und Haiku 5.5:** Den Verlauf nicht auf Client-Seite kürzen. Ausweg: Bilder verkleinern, Tool Result Clearing (bricht den Cache) oder Compaction (verliert die Bilder). Beides lässt sich nicht kombinieren.
- **Einschätzung für M1:** nur anhängen, nicht kürzen.

## 7. Fehler und Retries (belegt: ER, SDK)

| Status | Exception |
|---|---|
| 400 | `BadRequestError` |
| 401 | `AuthenticationError` |
| 403 | `PermissionDeniedError` |
| 413 | `ContentTooLargeError` |
| 429 | `RateLimitError` |
| 529 | `OverloadedError` |
| 5xx | `InternalServerError` |
| Timeout | `APITimeoutError` (Unterklasse von `APIConnectionError`) |

- Basisklassen: `APIStatusError` und `APIError`.
- **SDK-Default:** `max_retries=2`, Timeout 10 Minuten.

## 8. Testen ohne API (belegt: SDK)
- Das SDK nutzt **`httpx2`**: `Anthropic(api_key="test", max_retries=0, http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)))`.
- respx und pytest-httpx greifen erst nach `httpx2.alias_httpx()`.
- Fixtures lassen sich mit `anthropic.types.Message.model_validate(json)` bauen.
- Vorlagen aus der Doku:
  - Antwort mit `text` und `tool_use`
  - Batch
  - Thinking mit `signature`
  - Compaction
  - Fehler-JSON
- `anthropic` steht noch nicht in `pyproject.toml`.

## 9. Sicherheit (belegt: CU)
- **Klassifikatoren** prüfen Screenshots in tool_results. Bei Verdacht auf Prompt Injection lenken sie das Modell zu einer Rückfrage.
  - Es gibt dafür kein Feld in der Antwort. Die Rückfrage erscheint als normaler Text.
- **`refusal`** ist etwas anderes, nämlich eine Ablehnung nach Policy (`stop_details`).
- **Einschätzung:** Das sollte auch in der eigenen Schleife greifen. Ausdrücklich belegt ist es nicht.

## Unsicher
- Das genaue Limit für mehr als 20 Bilder steht nur in der Fehlermeldung.
- Ob `is_error`-Ergebnisse Bilder tragen dürfen, ist ungeklärt.
- Wie viele Tokens das Abschalten weiterer Member spart, ist unbekannt. Prüfen mit `count_tokens`.
- Ob fehlgeschlagene Requests (429/529) abgerechnet werden, ist nicht belegt. Annahme: nein.
