# Spezifikation: Web-Ziel über den DOM prüfen (M1, Baustein 10)
Version 1.2 · Stand 2026-12-07 (Container-Befunde: `--no-sandbox` nötig, Paket `libatomic1`, Region neu vermessen)

**Grundlagen:**
- Entscheidungen des Nutzers vom 2026-12-07 (`docs/PROTOKOLL.md`):
  - kein Chat
  - das Web-Ziel wird über den DOM geprüft, und zwar auf der Danke-Seite mit allen Werten
  - der DOM-Check **ersetzt** die Prüfung über die Datei `/out/bestellung.txt`
- Frühere Entscheidung: Chromium statt Firefox ESR (`docs/RECHERCHE-ANTHROPIC-QUICKSTART.md`, Abschnitt 4).
- Prozess: schlank, Test-first, ein gemeinsamer Commit, kein Mutation Testing.

**Abgrenzung:** Das Modell sieht weiter nur Screenshots. Den DOM liest **nur der Harness**, um das Ergebnis zu prüfen. Das kostet keine Tokens und ist fair gegenüber GUI-Owl. `browser_toolset` kommt später.

## 1. Idee
- Chromium läuft sichtbar auf `:99`, mit Remote Debugging nur auf `127.0.0.1:9222` im Container.
- Meldet das Modell Erfolg, verbindet sich der Harness mit Playwright über CDP mit dem laufenden Browser. Er liest den **gerenderten Text** der offenen Seiten und trennt die Verbindung wieder.
- Die Prüfung ist **zerstörungsfrei**: Der Browser läuft weiter, kein Tab wird geschlossen oder neu geladen. Grund: Der Laufkern kann mehrmals pro Lauf prüfen (siehe `docs/SPEC-RECHNER.md`, Abschnitt 1).

## 2. Aufgabendatei (`cli.py`)
Neues Modell `DomGoal`, frozen, `extra="forbid"`:
- `kind: Literal["dom"]`
- `cdp_url: str`, Muster `^http://127\.0\.0\.1:[0-9]{2,5}$`. Nur localhost, damit sich keine fremde Adresse eintragen lässt.
- `heading: str`, 1–200 Zeichen, getrimmt.
- `lines: tuple[str, ...]`, mindestens 1 Eintrag, jeder 1–200 Zeichen und getrimmt.

`GoalSpec = FileGoal | ClipboardGoal | DomGoal`. `FileGoal` bleibt als Typ erhalten, keine mitgelieferte Vorlage nutzt ihn mehr.

## 3. Prüfung (`sandbox/dom.py`)
- **`PageText`:** frozen Dataclass mit `headings: tuple[str, ...]` (Texte aller `h1`) und `text: str` (sichtbarer Text von `body`).
- **`PageReader`:** Protocol mit `read_pages() -> Sequence[PageText]`. Die Methode darf Ausnahmen werfen.
- **`DomGoalCheck(reader, heading, lines)`:** erfüllt `GoalCheck`. `check(task)` ist `True` genau dann, wenn **eine** Seite folgende Bedingungen erfüllt:
  - Eine ihrer Überschriften ist nach dem Trimmen gleich `heading`.
  - **Jeder** Eintrag aus `lines` ist gleich einer getrimmten Zeile ihres `text`, also ganze Zeile statt Teilstring. Sonst würde `menge: 2` auch auf `menge: 20` passen.
- **Fehler:** Jede Ausnahme des Readers führt zu `False` (fail closed).
- **`CdpPageReader(cdp_url, *, timeout_ms=5000)`** ist der echte Reader:
  - `sync_playwright()`, dann `chromium.connect_over_cdp(cdp_url, timeout=timeout_ms)`.
  - Für jede Seite aller Kontexte: `page.locator("h1").all_inner_texts()` und `page.locator("body").inner_text(timeout=timeout_ms)`.
  - Danach die Verbindung trennen, **ohne** den Browser oder Tabs zu schließen. Der Smoke-Test muss das zeigen (Abschnitt 6).
  - Ohne Bildschirm nicht testbar: `pragma: no cover` mit Begründung. Er wird im Container geprüft.
- **`build_goal_check`** in `sandbox/goal.py` bekommt `DomGoal` → `DomGoalCheck(CdpPageReader(spec.cdp_url), spec.heading, spec.lines)`.

## 4. Oberfläche und Sitzung
- `RunPlan.goal` nimmt auch `DomGoal` auf.
- `load_templates`: Die `/out/`-Regel gilt weiter nur für `FileGoal`.
- Die Sitzung löscht vor dem Lauf nur bei `FileGoal` eine Datei. Bei `DomGoal` gibt es nichts zurückzusetzen, denn der Browser startet pro Lauf neu.

## 5. Sandbox
- **Dockerfile:** `firefox-esr` raus, `chromium` (bookworm) rein.
- **Abhängigkeiten:** `playwright` als Laufzeit-Abhängigkeit in `pyproject.toml` (`uv add`). **Kein** `playwright install`, wir nutzen das System-Chromium.
- **`demo_server.py`:** Die Bestellung wird nicht mehr in eine Datei geschrieben (`ORDER_FILE` entfällt). Die Danke-Seite bleibt, wie sie ist.
- **`web.json`:**
  - title: „Bestellformular (Chromium)“
  - launch:
    ```
    ["chromium", "--kiosk", "--no-first-run", "--no-default-browser-check",
     "--user-data-dir=/tmp/chromium-profile", "--remote-debugging-address=127.0.0.1",
     "--remote-debugging-port=9222", "http://127.0.0.1:8000/"]
    ```
  - `--no-sandbox` nur, falls Chromium im Container sonst nicht startet. Dann mit Begründung in der Spezifikation festhalten. Der Container ist die Sandbox.
  - goal:
    ```
    {"kind": "dom", "cdp_url": "http://127.0.0.1:9222", "heading": "Danke für Ihre Bestellung",
     "lines": ["name: Max Muster", "email: max@example.com", "produkt: Kaffee", "menge: 2", "agb: ja"]}
    ```
  - **`confirm_rules`:** Die Region des „Bestellen“-Knopfs am Screenshot aus Chromium **neu vermessen**, denn das Layout kann von Firefox abweichen. Die Regel für die Enter-Taste bleibt.
- **`entrypoint.sh`:** Den Smoke-Test bzw. Start auf Chromium umstellen (`smoke-web.png`).

## 6. Tests
**Mit Fakes, ohne Bildschirm:**
- `DomGoalCheck`:
  - passende Seite → `True`
  - falsche oder fehlende Überschrift → `False`
  - eine Zeile fehlt → `False`
  - Zeile nur als Teilstring (`menge: 20`) → `False`
  - Leerraum am Zeilenrand ist egal
  - mehrere Seiten, nur eine passt → `True`
  - keine Seiten → `False`
  - Reader wirft → `False`
  - Werte über zwei Seiten verteilt → `False`
  - Property-Test: Reihenfolge der Zeilen ist egal
- `DomGoal`:
  - gültige Werte laden
  - `cdp_url` mit anderem Host, Schema oder Pfad wird abgelehnt
  - fremde Felder werden abgelehnt
  - leere `lines` werden abgelehnt
- `build_goal_check` liefert für `DomGoal` den Typ `DomGoalCheck`.
- Vorlagen: `web.json` lädt mit `DomGoal`, `launch[0] == "chromium"`, Port 9222 nur an 127.0.0.1.
- `demo_server`, getestet über den Handler mit Fake-Streams:
  - Ein POST schreibt keine Datei mehr.
  - Die Danke-Seite enthält Überschrift und Zeilen.
  - Eingeschleustes HTML bzw. Zeilenumbrüche in Werten täuschen den Check nicht.

**Im Container (developer, ohne API-Kosten):**
1. Chromium startet mit dem Formular.
2. Formular per xdotool ausfüllen und absenden, dann `DomGoalCheck` mit `CdpPageReader` → `True`.
3. Danach läuft Chromium weiter, ein zweiter Check liefert wieder `True`.
4. Auf dem Formular ohne Absenden → `False`.
5. Nach einem Neustart von Chromium zeigt der Browser das Formular, nicht die alte Danke-Seite.

## 7. Sicherheit
- Der CDP-Port ist nur im Container und nur an 127.0.0.1 erreichbar und wird nicht veröffentlicht (`EXPOSE` bleibt 8080).
- Der Harness liest nur Text und führt kein JavaScript aus.
- Die gelesenen Inhalte gehen nicht ans Modell, sie sind nur ein Vergleichswert.

## 8. Klarstellungen 1.1 (Fragen des test-writers)
1. `cdp_url` wird **nicht** getrimmt. Leerraum am Rand führt zur Ablehnung.
2. `DomGoalCheck` trimmt `heading` und `lines` nicht selbst, das erledigt schon `DomGoal`.
3. Zeilen trennen: `text.split("
")`, jede Zeile danach mit `strip()`. Kein `splitlines`.
4. Die Tests für den `demo_server` sind neu und gewollt.

## 9. Befunde aus dem Container (Version 1.2)
- **`--no-sandbox`:** Chromium startet im Container als Benutzer `agent` ohne diese Option nicht („No usable sandbox“, Prozess endet sofort). Der Container ist die Sandbox, deshalb steht die Option in `web.json` und im Smoke-Test des `entrypoint.sh`.
- **`libatomic1`:** Der Node-Treiber von Playwright braucht `libatomic.so.1`, sonst startet `connect_over_cdp` nicht. Das Paket steht im Dockerfile. Ohne es lieferte `DomGoalCheck` still `False` (fail closed).
- **Region „Bestellen“:** Am Chromium-Screenshot (1280x800) liegt der Knopf bei x 60–270, y 573–630. Die Region in `web.json` ist `x=50, y=565, width=230, height=75`.
- **Trennen:** `with sync_playwright()` ruft nur `playwright.stop()`. Browser und Tab bleiben offen, ein zweiter Check liefert wieder `True`.
- **Offen:** Chromium blendet oben rechts eine Übersetzen-Leiste („German / English“) ein. Sie ist harmlos für den Check, könnte aber das Modell ablenken (`--disable-features=Translate`, nicht umgesetzt).

**Nachtrag (Hauptagent):** `--disable-features=Translate` ist in `web.json` und im Smoke-Test ergänzt. Die Übersetzen-Leiste soll das Modell nicht ablenken.
