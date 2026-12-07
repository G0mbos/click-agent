# Spezifikation: Website über den Accessibility Tree (M1, Baustein 11)
Version 1.1 · Stand 2026-12-07 (Präzisierungen nach dem test-writer, Abschnitt 12)

**Grundlagen:**
- Entscheidungen des Nutzers vom 2026-12-07 (`docs/PROTOKOLL.md`, Einträge „Claude bekommt auf der Website den Accessibility Tree“ und „Zuschnitt von `browser_toolset`“).
- Fakten zur API: `docs/RECHERCHE-BROWSER-TOOLSET.md` (im Folgenden kurz „Recherche“).
- Prozess: schlank, Test-first, ein gemeinsamer Commit über den verifier, kein Mutation Testing.

**Grundsatz:** Im Web liest Claude zuerst den Baum und handelt über Refs. Reicht das nicht, macht es einen Screenshot und klickt auf Koordinaten. Der Taschenrechner bleibt bei Screenshots und `computer_toolset`. Es gibt **keinen** Modus „nur Screenshots“ für das Web mehr.

## 1. Idee
- Die Vorlage legt fest, welches Toolset gilt: `"toolset": "browser"` (Web) oder `"computer"` (Rechner, Standard).
- **Beobachtung:** Im Browser-Modus liefert die Umgebung zusätzlich zum Desktop-Screenshot eine `PageSnapshot`: Baum mit Refs, sichtbarer Text, Liste der Elemente.
- **Lesen kostet keinen Schritt.** Ruft Claude `read_page`, `get_page_text` oder `screenshot` auf, antwortet der Adapter aus der aktuellen Beobachtung und fragt Claude erneut, wie heute beim Screenshot.
- **Handeln:** Klick und Formularwert über Ref führt Playwright aus. Klick auf Koordinate, `type`, `key` und `wait` laufen wie bisher über xdotool.
- **Refs vergibt der Harness selbst**, nicht Playwright. Sie sind pro Lauf stabil und werden nie neu vergeben. Grund: Playwrights Refs (`e12`) hängen an einer CDP-Verbindung, ihr Verhalten in 1.65.3 ist nicht belegt (Recherche, Abschnitt 4).

## 2. Domäne (`domain/actions.py`, `domain/task.py`)
**Neue Aktionen** (frozen, `extra="forbid"`, beide ausführbar):
- `ActionKind.CLICK_REF = "click_ref"` und `ActionKind.FILL_REF = "fill_ref"`.
- Gemeinsame Felder (`_ElementTarget`):
  - `ref: str`, Muster `^ref_[1-9][0-9]{0,5}$`
  - `role: str`, Muster `^[a-z]{1,30}$`
  - `name: str`, 0–200 Zeichen
  - `nth: int`, `ge=0`: Position unter gleichen `(role, name)` in Dokument-Reihenfolge
- `ClickRef`: nur die gemeinsamen Felder plus `expectation: str | None = None`.
- `FillRef`: zusätzlich `value: str | bool`. Zahlen von Claude macht der Adapter zu `str`.
- Beide kommen in `ExecutableAction` und `Action`.

**Neue Bestätigungsregel** `ConfirmElement(role: str, name: str)` in `ConfirmRule`. `name` wird beim Anlegen normalisiert: NFKC, Leerraum zusammengefasst und getrimmt, `casefold()`.

## 3. Policy (`core/policy.py`)
- `allowed_kinds` prüft die neuen Arten wie alle anderen.
- `FillRef` mit `str`-Wert: dieselben Regeln wie `TypeText` (verbotene Steuerzeichen, `max_text_length`).
- `ConfirmElement` trifft genau dann, wenn die Aktion `ClickRef` oder `FillRef` ist, `role` gleich ist und der normalisierte `name` gleich ist.
- Bestehende Regeln gelten unverändert: `ConfirmRegion` für `Click` auf Koordinaten, `ConfirmKey(enter)` für `Key` und `TypeText` mit Zeilenumbruch.
- `ConfirmRegion` trifft `ClickRef`/`FillRef` nicht, denn sie haben keinen Punkt.

## 4. Beobachtung (`core/protocols.py`)
Neue Typen, frozen:
- `PageElement(ref: str, role: str, name: str, nth: int)`
- `PageSnapshot(tree: str, text: str, elements: tuple[PageElement, ...])`
- `Observation.page: PageSnapshot | None = None`. Der Rechner liefert `None`.

Der Fingerabdruck bleibt der des Screenshots.

## 5. Refs vergeben (`sandbox/page_tree.py`, reine Funktionen)
**Eingabe:** Text von Playwrights `page.locator("body").aria_snapshot()` (Standardmodus, ohne Playwright-Refs). Zeilen haben die Form `- role "name"` mit optionalem Rest (`: Wert`, `:`, Attribute in `[...]`).

**`RefRegistry`:** hält pro Lauf `dict[(role, name, nth), int]` und den nächsten freien Zähler (Start 1).

**`annotate(snapshot: str, registry: RefRegistry) -> PageSnapshot` ohne `text`** (den Text setzt die Umgebung):
- Nur Zeilen mit einer **interaktiven Rolle** bekommen eine Ref: `button`, `link`, `textbox`, `searchbox`, `spinbutton`, `checkbox`, `radio`, `combobox`, `listbox`, `option`, `slider`, `switch`, `tab`, `menuitem`.
- `nth` zählt gleiche `(role, name)` in Dokument-Reihenfolge ab 0.
- Bekannter Schlüssel → alte Nummer. Neuer Schlüssel → nächste Nummer. **Nummern werden nie wiederverwendet.**
- Die Ref steht direkt hinter dem Namen (bzw. der Rolle, falls kein Name): `- button "Bestellen" [ref_7]`. Der Rest der Zeile bleibt erhalten.
- Namen mit `\"` werden für `name` entschlüsselt, in `tree` bleibt die Zeile, wie sie war.
- Zeilen, die nicht dem Muster entsprechen, bleiben unverändert und bekommen keine Ref.
- **Höchstens 50.000 Zeichen** für `tree`. Bei Kürzung endet er mit der Zeile `[gekürzt: Baum länger als 50.000 Zeichen]`. Elemente aus dem abgeschnittenen Teil fehlen in `elements`.

## 6. Umgebung (`sandbox/browser.py`)
**`PageDriver`** (Protocol, darf Ausnahmen werfen):
- `aria_snapshot() -> str`
- `visible_text() -> str` (sichtbarer Text von `body`, wie im DOM-Check)
- `click(role: str, name: str, nth: int) -> None`
- `fill(role: str, name: str, nth: int, value: str | bool) -> None`

**`BrowserEnvironment(x11: X11Environment, driver: PageDriver)`** erfüllt `Environment`:
- `observe()`: Screenshot von `x11.observe()`, dazu `annotate(driver.aria_snapshot(), registry)` und `driver.visible_text()`. Wirft der Driver, kommt `page=None` (der Lauf geht mit Screenshot weiter, der Adapter meldet Claude dann einen Fehler beim Lesen).
- `execute(ClickRef | FillRef)`: `driver.click` bzw. `driver.fill`, danach `x11.settle()`. Jede Ausnahme des Drivers wird `ExecutionError`.
- Alle anderen Aktionen gibt sie an `x11.execute` weiter.
- `X11Environment._settle` wird öffentlich (`settle`), sonst keine Änderung an x11.

**`CdpPageDriver(cdp_url, *, timeout_ms=5000)`** ist der echte Driver (`pragma: no cover` mit Begründung, geprüft im Container):
- Pro Aufruf: verbinden über CDP, die **eine** offene Seite nehmen (mehr als eine → Fehler), arbeiten, Verbindung trennen, ohne Browser oder Tab zu schließen (wie `CdpPageReader`).
- Element finden: `page.get_by_role(role, name=name, exact=True)`. Gibt es weniger als `nth + 1` Treffer → Fehler „veraltete Ref“. Dann `.nth(nth)`.
- `click`: `locator.click(timeout=timeout_ms)`.
- `fill`, je nach Rolle:
  - `checkbox`, `radio`, `switch`: nur `bool`, `set_checked(value)`
  - `combobox`, `listbox`: nur `str`, `select_option(label=value)`, bei Fehlschlag `select_option(value=value)`
  - `textbox`, `searchbox`, `spinbutton`: nur `str`, `fill(value)`
  - andere Rolle oder falscher Typ → Fehler

## 7. Claude-Adapter (`deciders/claude.py`)
**Konfiguration:** `ClaudeConfig.toolset: Literal["computer", "browser"] = "computer"`.

**Tools im Browser-Modus:** `{"type": "browser_toolset_20260801", "configs": ...}` **statt** `computer_toolset`, dazu `finish` und `ask_human`.
- Aktiv bleiben nur: `read_page`, `get_page_text`, `screenshot`, `left_click`, `form_input`, `type`, `key`, `wait`.
- Alle anderen Member, auch die 4 optionalen, stehen in `configs` mit `{"enabled": false}`.
- Kein Beta-Header.

**Abbildung** der Eingaben (`toolset_name == "browser"`):
- `left_click` mit `target.type == "ref"` → Ref im `elements` der aktuellen Beobachtung suchen → `ClickRef`. Unbekannt → `DecisionError` mit dem Text `ref_N is stale or not found on the current page. Re-read the page to get fresh references.`
- `left_click` mit `target.type == "coordinate"` → `Click` über `ScreenGeometry.to_display`, wie heute (Bildpixel → Bildschirmpixel). `modifiers` nicht leer → `DecisionError`.
- `form_input` → nur `RefTarget`, sonst `DecisionError`. `value`: `bool` bleibt, Zahl → `str`, Text bleibt.
- `type`, `key`, `wait`: wie heute. `key` mit Leerzeichen (Tastenfolge) → `DecisionError`.
- `finish`, `ask_human`: wie heute.

**Lesen im Adapter** (kein Schritt):
- `read_page` → Text `page.tree`. `filter`, `depth`, `ref` werden ignoriert.
- `get_page_text` → Text `page.text`.
- `screenshot` → Bild wie heute.
- `page is None` bei `read_page` oder `get_page_text` → Ergebnis mit `is_error: true` und Text „Die Seite konnte nicht gelesen werden.“
- **Höchstens 3** Lese-Antworten pro `decide`. Die vierte führt zu `DecisionError` (bisher: höchstens 1 Screenshot).
- Im Computer-Modus bleibt das Verhalten unverändert (nur `screenshot`, höchstens 1).

**Ergebnisse** im Browser-Modus:
- Jedes Result zu einem Member trägt `toolset_name: "browser"`.
- Nach einer ausgeführten Aktion nur kurzer Text, kein Bild:
  - `Clicked element ref_N.`, `Set ref_N.`, `Clicked.`, `Typed.`, `Pressed key.`, `Waited.`
  - Claude liest danach selbst nach. Das spart pro Schritt ein Bild.
- Fehler: wie heute nur Text mit `is_error: true`.
- Abgebrochene weitere Aufrufe: `Not executed: an earlier action in this turn failed.`
- Erste Nachricht: nur der Aufgabentext, ohne Bild.

**Prompt:** Im Browser-Modus kommt ein Satz dazu: „Lies die Webseite zuerst mit `read_page` und handle über Refs. Nutze `screenshot` und Koordinaten nur, wenn der Baum nicht reicht.“

## 8. Vorlage und Verdrahtung
- `cli.py`: neues optionales Feld `toolset: Literal["computer", "browser"] = "computer"` in der Vorlage. Es steuert `ClaudeConfig.toolset` und die Umgebung (`BrowserEnvironment` mit `CdpPageDriver(goal.cdp_url)` bzw. `X11Environment`). `toolset: "browser"` verlangt ein `DomGoal`, sonst Fehler beim Laden.
- Dieselbe Verdrahtung in `ui/live.py`.
- **`web.json`:**
  - `"toolset": "browser"`
  - `allowed_kinds` zusätzlich `click_ref` und `fill_ref`
  - `confirm_rules` zusätzlich `{"role": "button", "name": "Bestellen"}`
  - Region und Enter-Regel bleiben.
- `rechner.json` bleibt unverändert.

## 9. Messung
Wie oft Claude ausweicht, steht im Ablauf: `Click` ist ein Klick auf Koordinaten, `ClickRef` ein Klick über den Baum. Kein neuer Messwert-Code in diesem Baustein.

## 10. Tests (test-writer)
- **Unit:**
  - `annotate`: Rollenfilter, `nth`, Stabilität über zwei Aufrufe, keine Wiederverwendung nach Verschwinden, Escapes, Kürzung.
  - Policy: `ConfirmElement` mit Normalisierung, `FillRef` mit Steuerzeichen und Länge.
  - Adapter: Abbildung aller 8 Member, Ref unbekannt, Lesen ohne Schritt, Grenze 3, `toolset_name`, Texte der Ergebnisse, `configs`.
  - `BrowserEnvironment` mit Fake-Driver: Weiterleitung, `ExecutionError`, `page=None` bei Driver-Fehler.
- **Property-based:** `annotate` wirft bei keinem Text. Gleiche Eingabe ergibt gleiche Refs, und jede Ref in `tree` steht in `elements`.
- **Sicherheit:**
  - Klick über Ref auf „Bestellen“ braucht eine Bestätigung, auch in anderer Schreibweise (` bestellen `).
  - Ein Klick auf Koordinaten in der Region braucht weiter eine Bestätigung.
  - Text der Seite landet nur im Result, nie im System-Prompt.
- **Contract:** Ein Request im Browser-Modus validiert gegen die SDK-Typen (`BrowserToolset20260801Param`, `ToolResultBlockParam`).
- **Container-Smoke (developer, ohne API-Kosten):**
  - `CdpPageDriver` liest den Baum des Formulars.
  - Das Formular wird über Refs ausgefüllt und mit dem Knopf „Bestellen“ abgeschickt, danach meldet `DomGoalCheck` `True`.
  - Der Viewport ist 1280×800 (`window.innerWidth/innerHeight`), damit Region und Koordinaten zum Bildschirm passen. Weicht er ab, die Region neu vermessen und hier festhalten.

## 11. Nicht in diesem Baustein
- GUI-Owl mit Baum (M2).
- Netzwerk-Sperre für das Absenden.
- `find`, Tabs, `scroll_to`, `navigate`.
- Messwert-Code zum Ausweichen.

## 12. Präzisierungen (Version 1.1, nach Hinweisen des test-writers)
1. **Freitext im Browser-Modus:** Der Freitext bleibt erlaubt (Entscheidung des Nutzers, nur im gewählten Programm). Die Umgebung nimmt `cdp_url` aus dem `DomGoal` der **Vorlage**, auch wenn der Freitext die Zielprüfung entfallen lässt (`RunPlan.goal = None`). Dafür bekommt `RunPlan` das Feld `cdp_url: str | None`. Im Computer-Modus ist es immer `None`, auch wenn die Vorlage ein `DomGoal` hat.
2. **`expectation`** gibt es bei `ClickRef` **und** `FillRef` (`str | None = None`).
3. **`FillRef` und Enter:** Ein `str`-Wert mit Zeilenumbruch (`\n` oder `\r`) zählt für `ConfirmKey(enter)` wie bei `TypeText`, ein Tabulator (`\t`) zählt als `tab`. Ein `bool`-Wert drückt keine Taste.
`) zählt für `ConfirmKey(enter)` wie bei `TypeText`, ein Tabulator (`	`) zählt als `tab`. Ein `bool`-Wert drückt keine Taste.
4. **Fehler im Browser-Modus:** nur Text mit `is_error: true`, **kein** Bild dahinter. Claude liest selbst nach.
5. **50.000-Grenze:** Der Marker zählt mit. Gekürzt wird nur an ganzen Zeilen. Abgeschnittene Zeilen bekommen keine Ref und verbrauchen keine Nummer.
6. **Escapes im Namen:** `\"` wird zu `"` und `\\` wird zu `\`. Andere Backslash-Folgen bleiben unverändert.
7. **Refs im Seitentext** (z. B. „[ref_9]“ in einem Absatz) haben keine Wirkung. Maßgeblich ist nur `elements`.
8. **Lesefehler** (`page is None`) zählen zur Grenze von 3 Lese-Antworten pro `decide`.
9. **Reihenfolge von `elements`:** Dokument-Reihenfolge, wie die Zeilen im Baum.
10. **Ref-Überlauf:** Ist die Nummer 999.999 vergeben, bekommen neue Elemente keine Ref mehr (die Zeile bleibt ohne Ref). Praktisch kommt das nie vor. Für Tests ist die Grenze ein Parameter: `RefRegistry(limit: int = 999_999)`.
11. **`role`** wird nicht normalisiert, das Muster `^[a-z]{1,30}$` reicht.
12. **Darstellung in UI und Ablauf:** `ClickRef` → `Klick auf ref_N (role "name")`, `FillRef` → `Wert für ref_N (role "name")`. Den Wert selbst zeigt die UI nicht, er steht nur im Ablauf. Die genaue Stelle im Action-Dict der UI wählt der developer passend zu den bestehenden Aktionen.
13. **Prompt-Satz:** Er steht am Ende des System-Prompts. Tests vergleichen ohne Backticks und mit normalisiertem Leerraum.
14. **ImageScaler:** Er wird nur aufgerufen, wenn ein Bild wirklich gesendet wird, also bei `screenshot` (Browser-Modus) bzw. in jedem Schritt (Computer-Modus, wie heute).
15. **Steuerzeichen in `FillRef`:** dasselbe Urteil wie bei `TypeText`.
