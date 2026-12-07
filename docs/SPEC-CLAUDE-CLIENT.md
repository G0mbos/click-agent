# Spezifikation: echter Claude-Client (M1, Baustein 5)
Version 1.3 · Stand 2026-12-06 · Grundlage: Entscheidungen des Nutzers 2026-12-06 (siehe `docs/PROTOKOLL.md`), Recherche des `researcher` vom 2026-12-06 (SDK-Code 2.17.0, pydantic-settings 2.16.4)

## 1. Ziel
Der Adapter (`docs/SPEC-CLAUDE-ADAPTER.md`) arbeitet mit einem `MessagesClient` und liest bewusst keinen Key. Dieser Baustein ergänzt drei Teile:
- **Einstellungen:** Der API-Key wird geprüft aus der Umgebung bzw. aus `.env` geladen.
- **Fabrik:** Sie baut den echten `anthropic.Anthropic`-Client mit festen, sicheren Optionen.
- **Wrapper:** Er erfüllt das Protocol `MessagesClient`.

Dazu kommt ein manueller Live-Test (`e2e`) mit Haiku 5.5.

Nicht Teil davon: CLI, Docker, Messreihen.

## 2. Modul und öffentliche Namen
`src/click_agent/deciders/claude_client.py`:
- `ClaudeSettings`
- `API_BASE_URL`
- `build_anthropic`
- `AnthropicMessagesClient`

Abhängigkeiten:
- neu `pydantic-settings>=2.16,<3`, bringt `python-dotenv` mit
- `httpx2` als Dev-Abhängigkeit, weil die Tests es direkt importieren

## 3. `ClaudeSettings` (pydantic-settings)
- `class ClaudeSettings(BaseSettings)` mit dem Feld `anthropic_api_key: SecretStr`. Es ist Pflicht und hat keinen Präfix, passt also auf `ANTHROPIC_API_KEY`.
- `model_config`: `extra="ignore"`, `frozen=True`, `hide_input_in_errors=True`, `env_file_encoding="utf-8"`, **kein `env_file`**.
- **Woher der Key kommt:**
  - Die `.env` wird nur gelesen, wenn der Aufrufer `_env_file=<absoluter Pfad>` übergibt.
  - Grund: Normale Tests sollen die echte `.env` nie zufällig lesen, und das Ergebnis soll nicht vom Arbeitsverzeichnis abhängen.
- **Vorrang:** wie bei pydantic-settings, also Init-Argument vor Umgebungsvariable vor `.env`.
  - Fehlt die `.env`-Datei, ist das kein Fehler.
  - Fehlt der Key überall, gibt es einen `ValidationError`.
- **Prüfung des Keys:** nicht leer und keine Leerzeichen bzw. kein Leerraum, auch nicht am Rand. Eine Prüfung auf den Präfix `sk-ant-` gibt es nicht, weil sich das Format ändern kann.
- **Geheimhaltung, hart:** Der Klartext-Key erscheint in **keiner** dieser Ausgaben:
  - `repr`, `str`, `model_dump_json()`
  - `str(ValidationError)` und `repr(ValidationError)`, auch bei ungültigem Key (leer, mit Leerraum, Zeilenumbruch)
  - Meldungen eigener Validatoren, die den Wert nie enthalten
  - `exc.errors()` darf ihn enthalten, diese Ausgabe wird nie geloggt.
- Fremde Schlüssel in der `.env` werden ignoriert, ihre Werte erscheinen nicht in Fehlern.

## 4. `build_anthropic(settings, config) -> anthropic.Anthropic`
- `api_key=settings.anthropic_api_key.get_secret_value()`
- `base_url=API_BASE_URL` (`"https://api.anthropic.com"`). Grund: `ANTHROPIC_BASE_URL` aus der Umgebung darf den Key nicht an einen fremden Host lenken.
- `max_retries=API_MAX_RETRIES` (öffentliche Konstante, 3). Das SDK wiederholt vorübergehende Fehler selbst; danach greifen die Fehler in Folge des Laufkerns (Spezifikation Robustheit, Abschnitt 3).
- `timeout=config.timeout_seconds` (`ClaudeConfig`).
- `open_telemetry=False`. Screenshots sollen nicht in Traces landen.
- Optionales Schlüsselwort `http_client: httpx2.Client | None = None`, nur für Tests (`MockTransport`). Ohne Angabe gilt der SDK-Standard.
- Das SDK liest dabei den Key nie selbst aus der Umgebung, denn `api_key` ist immer gesetzt.

## 5. `AnthropicMessagesClient(client: anthropic.Anthropic)`
- `create(params: Mapping[str, object]) -> Message` ruft `client.post("/v1/messages", cast_to=Message, body=dict(params))` auf.
- Grund: `messages.create(**params)` ist unter mypy --strict nicht sauber typisierbar, weil es Overloads gibt und für `computer_toolset_20260801` kein TypedDict existiert. `post` ist dokumentiert und behält Fehlerklassen, Header, `max_retries` und `timeout` bei. Es braucht kein `Any`, kein `cast` und kein `type: ignore`.
- Ein Schlüssel `stream` in `params` führt zu einem `ValueError`, ohne Request. Der Adapter sendet `stream` nie, das ist eine reine Schutzprüfung.
- SDK-Fehler (`APIStatusError`-Unterklassen, `APIConnectionError`) gehen **unverändert** durch. Die Einordnung macht der Adapter (Abschnitt 8 dort).
- Der Wrapper verändert `params` nicht.

## 6. Garantien (Tests ohne Netz)
1. Settings:
   - aus der Umgebung (`monkeypatch`)
   - aus `.env` (`tmp_path`)
   - Vorrang der Umgebung vor der `.env`
   - fehlende Datei mit Key in der Umgebung ist ok
   - fehlt der Key überall, gibt es einen `ValidationError`
   - leer, nur Leerraum oder Leerraum innen/am Rand ergibt einen `ValidationError`
   - fremde `.env`-Schlüssel werden ignoriert
2. Geheimhaltung wie in Abschnitt 3. Der Test prüft, dass ein markanter Test-Key in keiner der genannten Ausgaben vorkommt.
3. Fabrik:
   - `client.max_retries == API_MAX_RETRIES`
   - `client.timeout == config.timeout_seconds`
   - `client.api_key` ist gleich dem Key
   - `str(client.base_url)` beginnt mit `API_BASE_URL`, auch wenn `ANTHROPIC_BASE_URL` gesetzt ist
4. Wrapper mit `httpx2.MockTransport`:
   - genau ein `POST` auf `/v1/messages`
   - JSON-Body gleich `params`
   - Header `x-api-key` gleich dem Key und `anthropic-version` vorhanden
   - gibt eine `Message` zurück
5. Fehler:
   - Bleibt ein vorübergehender Fehler bestehen, gibt es genau `1 + API_MAX_RETRIES` Requests. Bei 401 und 400 genau 1 Request. Ein 429 mit folgendem 200 liefert eine `Message`; `retry-after-ms` wird beachtet (Spezifikation Robustheit, Abschnitt 3).
   - Die Fehlerklassen:
   - 401 → `AuthenticationError`
   - 429 → `RateLimitError`
   - 529 → `OverloadedError`
   - 500 → `InternalServerError`
   - Verbindungsfehler → `APIConnectionError`
   - Vertrag: Zusammen mit `ClaudeDecider` ergibt das die Einordnung aus Adapter, Abschnitt 8.
6. `stream` in `params` → `ValueError`, der Transport wird nicht aufgerufen.
7. Integration ohne Netz: `ClaudeDecider` mit `PillowImageScaler` und `AnthropicMessagesClient` über `MockTransport` liefert für eine gültige `tool_use`-Antwort genau eine Aktion.
8. Die normalen Tests lesen nie die echte `.env` und senden nie einen echten Request.

## 7. Live-Test (`e2e`, nur manuell)
- Datei `tests/e2e/test_claude_live.py`, Marker `e2e`. Er läuft nur mit `uv run pytest -m e2e`, nie im normalen Lauf, im pre-push oder in der CI.
- Eine Fixture baut `ClaudeSettings(_env_file=<Projektwurzel>/.env)`.
  - Fehlt der Key oder ist er ungültig, wird der Test mit `pytest.skip("ANTHROPIC_API_KEY fehlt oder ist ungültig")` übersprungen. `str(exc)` wird nicht ausgegeben.
  - Kein `load_dotenv()`, `os.environ` bleibt unverändert.
- **Ablauf:**
  1. Haiku 5.5 (`ClaudeConfig(model="claude-haiku-5-5")`)
  2. echter Client und `PillowImageScaler`
  3. ein in Pillow erzeugter Test-Screenshot mit 1280×800 Pixeln, zum Beispiel mit einem gut sichtbaren Knopf
  4. eine einfache, harmlose Aufgabe
  5. **genau ein** `decide`
- **Prüfungen:**
  - Es kommt genau eine gültige Aktion zurück, oder ein `DecisionError` mit Usage. Beides gilt als Erfolg des Durchstichs.
  - `ClaudeFatalError` ist ein Fehlschlag.
  - `usage.cost_usd < 0.02` $
  - Usage, also Tokens und Kosten, wird ausgegeben (`-s`), um die Kosten nachzuvollziehen.
- Kosten laut Recherche etwa 0,1–0,2 Cent pro Request. **Vor jedem Lauf fragt der Hauptagent den Nutzer.**
- Was der erste Lauf klären soll (Spezifikation Adapter, Abschnitt 11):
  - Thinking-Tokens bei `medium`
  - `is_error` mit Bild, das erst in einem zweiten Schritt nötig wird; dafür später ggf. ein zweiter Test

## 8. `.env.example`
Im Projektordner steht `ANTHROPIC_API_KEY=` ohne Wert, mit einem Kommentar. Durch `!.env.example` ist die Datei in `.gitignore` erlaubt. Die echte `.env` legt der Nutzer selbst an.

## 9. Restrisiken (bewusst akzeptiert)
- `ANTHROPIC_CUSTOM_HEADERS` und die Proxy-Variablen wirken trotz expliziter Argumente. Das ist in Docker unkritisch.
- `client.post` ist weniger „first-class“ als `messages.create`. Das SDK bleibt deshalb fest auf `==2.17.0` gepinnt.

## 10. Klarstellungen 1.1 (Rückfragen aus den Tests, vom Hauptagent nach Empfehlung festgelegt, 2026-12-06)
1. **Erlaubte Zeichen im Key:** nur sichtbare ASCII-Zeichen (`!` bis `~`, also 0x21–0x7E). Der Key muss außerdem mindestens 1 Zeichen lang sein.
   - Damit sind auch Unicode-Leerraum wie NBSP oder ` `, unsichtbare Zeichen wie `​` und Steuerzeichen ausgeschlossen.
   - Grund: Der Key steht in einem HTTP-Header, und alle API-Keys sind ASCII. Eine Positivliste ist einfacher und strenger als eine Liste von Leerraum-Zeichen.
2. **`ANTHROPIC_AUTH_TOKEN`:**
   - Ist diese Variable gesetzt, sendet der Client trotzdem **keinen** `Authorization`-Header, sondern nur `x-api-key`.
   - Das SDK 2.17.0 liest keine Variablen für Zugangsdaten, sobald `api_key` übergeben wird (`_client.py`, „Explicit ctor args are total“).
   - Der Test sichert das gegen spätere SDK-Updates ab.
3. Die Meldung des `ValueError` bei `stream` enthält das Wort `stream`.
4. Im e2e-Test darf die Ausgabe von pytest bei `ClaudeFatalError` die verkettete Ausnahme mit Statuscode und Fehlertyp zeigen. Den Key enthält sie laut Adapter, Abschnitt 8, nie.
5. **Auth-Header (Befund des developer, vom Hauptagent im SDK-Code bestätigt, 2026-12-06):** SDK 2.17.0 sendet `api_key` als `Authorization: Bearer …` (`_client.py`, `_api_key_auth`), nicht als `x-api-key`. Damit die Garantie aus 6.4 und 10.2 gilt, liefert die Fabrik die private Unterklasse `_XApiKeyAnthropic`. Sie überschreibt `auth_headers` und gibt nur `{"x-api-key": key}` zurück. `x-api-key` ist der dokumentierte Header der Messages API. Erst der Live-Test zeigt, ob die API ihn annimmt.

**Hinweis:** Baustein 8 (`docs/SPEC-ROBUSTHEIT.md`, Abschnitt 3) ändert Abschnitt 4 und die Garantien 6.3 und 6.5 (Wiederholungen durch das SDK, `API_MAX_RETRIES`).
