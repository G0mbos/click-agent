# Recherche: `browser_toolset_20260801` für den Claude-Adapter
Stand 2026-12-07 · Recherche des `researcher` · Grundlage: Entscheidung des Nutzers, auf der Website den Accessibility Tree zu nutzen (`docs/PROTOKOLL.md`, Eintrag 2026-12-07)

## Quellen (abgerufen 2026-12-07)
- **[A]** Tool-Referenz, Status stable: https://platform.claude.com/docs/en/agents-and-tools/tool-use/browser-use-tool
- **[B]** SDK-Toolsets, Status beta: https://platform.claude.com/docs/en/agents-and-tools/tool-use/browser-use-sdk
- **[C]** Beispiel-Treiber: https://github.com/anthropics/claude-quickstarts/tree/main/browser-toolset
  - README und `python/cdp_browser.py`, Branch main
- **[D]** Lokales SDK anthropic 2.17.0, `anthropic/types/` in der lokalen Umgebung:
  - `browser_toolset_20260801_param.py`
  - `tool_use_block.py`
  - `tool_result_block_param.py`
  - `browser_state_block_param.py`
- **[E]** Playwright Python, API der Klasse `Page`: https://playwright.dev/python/docs/api/class-page
- **[F]** Playwright Release Notes: https://playwright.dev/python/docs/release-notes
- **[G]** Playwright-Quelle `packages/injected/src/ariaSnapshot.ts`
  - Nur auf main geprüft, nicht am Tag v1.65.3.

## 1. Tool-Definition (gesichert, [A], [D])
- **Eintrag:** `{"type": "browser_toolset_20260801"}`, **ohne `name`**.
  - Erlaubt sind sonst nur `configs`, `cache_control` und `allowed_callers`.
  - `name`, `strict`, `input_examples` und `defer_loading` direkt am Eintrag führen zu `invalid_request_error`.
- **`configs`:** `{<member>: {enabled, defer_loading}}`.
  - Ein unbekannter Schlüssel ist ein Fehler.
  - Mindestens ein Member muss aktiv bleiben.
- **Kein Beta-Header nötig,** die Referenz ist GA bzw. stable.
  - Verboten ist der Header `fine-grained-tool-streaming-2025-05-14`.
  - Nur die SDK-Helfer (`anthropic.tools.browser`, Runner, `url_policy`, `confirm`) sind beta. Wir brauchen sie nicht.
- **SDK 2.17.0 kann alles schon über das normale `client.messages`:**
  - `BrowserToolset20260801Param`
  - `ToolUseBlock.toolset_name`
  - `ToolResultBlockParam.toolset_name`
  - `BrowserStateBlockParam`
- **Domain-Allowlist:** Es gibt **kein Feld im Tool**. Der Betreiber setzt sie durch:
  - im Netzwerk,
  - im `navigate`-Handler, auch nach Redirects,
  - private Bereiche und Loopback gesperrt, außer die Aufgabe braucht sie.
- **Modelle:** unter anderem `claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`.
- **Mit dem Computer-Toolset kombinierbar:**
  - Jedes Toolset hat seinen eigenen Koordinatenraum: Viewport beim Browser, Desktop beim Computer.
  - Gleichnamige Member unterscheidet man über `toolset_name`.
  - Pro Request ist nur ein Browser-Eintrag erlaubt.
  - Eigene Tools (`finish`, `ask_human`) machen keine Probleme.
- **Kosten der Definition:**
  - etwa 6.610 Tokens bei 27 Standard-Membern,
  - die 4 optionalen Member kosten etwa 880 mehr,
  - deaktivierte Member senken die Kosten.

## 2. Member und Eingaben ([A], Typen aus [D])
- **Grundregeln:**
  - `input` hat **kein `action`-Feld**. Der Member-Name steht in `name`, dazu kommt `"toolset_name": "browser"`.
  - `tab_id?` ist überall optional.
  - **Grenzen erzwingt die API nicht.** Der Executor muss sie selbst prüfen.
- **Ziele:**
  - `RefTarget = {"type":"ref","ref":"ref_2"}`
  - `CoordinateTarget = {"type":"coordinate","x":int,"y":int}` in Viewport-Pixeln
- **Navigation und Aufnahme:**
  - `navigate {url}`: auch `back`, `forward`, `reload`. Ohne Schema gilt https, andere Schemata werden abgelehnt.
  - `screenshot {}`
  - `zoom {region:[x0,y0,x1,y1]}`
- **Zeiger:**
  - `left_click`, `right_click`, `middle_click`, `double_click`, `triple_click`: je `{target, modifiers?}`
  - `hover {target}`
  - `left_click_drag`, `left_mouse_down`, `left_mouse_up`, `mouse_move`: nur Koordinaten
  - `scroll {target: Coordinate, scroll_direction, scroll_amount? 1–10}`
  - `scroll_to {target: Ref}`
- **Tastatur und Zeit:**
  - `type {text}`
  - `key {text, repeat? 1–100}`: eine Taste, eine Kombination (`ctrl+a`) oder eine Folge mit Leerzeichen
  - `hold_key {text, duration 0–30}`
  - `wait {duration 0–30}`
- **Seite lesen:**
  - `read_page {filter?: "interactive"|"all", depth? (Standard 15), ref?}`
  - `find {query}`: Suche in natürlicher Sprache, den Abgleich baut der Executor
  - `get_page_text {}`
- **Formulare:** `form_input {target: Ref, value: str|number|bool}` setzt den Wert direkt.
  - Checkboxen bekommen einen bool.
  - Selects bekommen den Wert der Option oder ihren sichtbaren Text.
- **Standardmäßig aus:** `file_upload`, `read_console`, `read_network`, `javascript_exec`.
- **Tabs:** `new_tab`, `list_tabs`, `switch_tab`, `close_tab`.

## 3. Tool-Results ([A])
- **Jedes Result** braucht `toolset_name: "browser"`.
  - Erlaubte Inhaltsblöcke sind nur `text`, `image` und `browser_state`.
- **`read_page`:** Text, jedes Element mit `[ref_N]`, flach, z. B.:
  ```
  textbox "Search docs" [ref_3]
  button "Search" [ref_4]
  ```
  - Ohne `filter`: sichtbare Elemente.
  - `interactive`: nur sichtbare interaktive Elemente.
  - `all`: auch außerhalb des Viewports.
  - **Höchstens 50.000 Zeichen.** Wird gekürzt, muss das im Text stehen.
- **Refs:**
  - Sie gelten pro Tab, bis navigiert wird oder sich der DOM wesentlich ändert.
  - Nicht vorher neu nummerieren.
  - Veraltete Refs meldet der Executor als Fehler, z. B. `Error: ref_3 is stale or not found on the current page. Re-read the page to get fresh references.`
- **Fehler:** `is_error: true`, Text, `toolset_name`, kein `browser_state`.
  - Bei abgebrochenen Folgeaufrufen lautet der Text wörtlich `Not executed: an earlier action in this turn failed.`
  - Das ist ein anderer Text als `_NOT_EXECUTED` für Computer Use.
- **Bilder:**
  - `screenshot` und `zoom` müssen ein `image` liefern, andere Member dürfen eins anhängen.
  - **Die API skaliert nicht.** Wir skalieren selbst und rechnen die Koordinaten zurück.
- **Bestätigungen:** kurzer Text, z. B. `Clicked element ref_2.`
- **`browser_state`:** `{type, tabs:[{tab_id,title,url,active?}], state_changes?}`
  - Pflicht und einziger Block bei Tab-Membern.
  - Empfohlen bei `navigate`.
  - `state_changes: []` ist verboten.
  - Titel und URL sind Angriffsfläche für Injection.

## 4. Ausführung beim Client
- **Keine Playwright-Referenz von Anthropic:**
  - [C] nutzt rohes CDP und kann nur 5 Member.
  - Laut README ist es „not production code“.
- **Playwright** ([E], [F]):
  - `page.aria_snapshot(mode="ai")` gibt es seit 1.59. Es liefert Refs im Format **`[ref=e2]`**, in Iframes z. B. `f1e3`.
  - `page.get_by_ref("e2")` gibt es seit 1.64. Es löst die Ref gegen den neuesten Snapshot auf.
  - Seit 1.65 fehlt nicht gerenderter Text im Snapshot. Das passt zur Sicherheitsvorgabe.
- **Das Format passt nicht direkt:** Der Executor übersetzt `ref_12` in `e12` und zurück. Iframe-Refs lehnen wir ab.
- **Stabilität laut [G] (main, für 1.65.3 unsicher):**
  - Die Ref hängt am Element und bleibt über Snapshots gleich.
  - Der Zähler wird nicht neu vergeben.
- **Selbst bauen:**
  - die Filter `interactive` und `all`
  - die Grenze von 50.000 Zeichen
  - Ob der Snapshot Elemente außerhalb des Viewports enthält, ist offen.
- **Koordinaten:**
  - Viewport-Pixel aus `page.screenshot()`, nicht der Desktop.
  - xdotool und der Desktop-Screenshot passen dafür nicht.

## 5. Sicherheit ([A], [B])
- Container mit wenig Rechten und frischem Profil.
- Allowlist im Netzwerk und im `navigate`-Handler, nur http und https. `javascript:` ablehnen.
- Seiten-Lesungen nur aus Gerendertem, kein Roh-DOM.
- `javascript_exec` und `file_upload` bleiben aus.
- **Folgenreiche Aktionen** (Kaufen, Nachrichten, AGB akzeptieren) bestätigt ein Mensch, und zwar im Executor vor jedem Aufruf.
  - Der Tool-Name allein reicht dafür nicht, denn ein Kauf ist ein normaler `left_click`.
- **Klassifikatoren:**
  - Sie prüfen automatisch alles, was der Browser zurückgibt.
  - Bei Verdacht lenken sie das Modell zur Rückfrage.

## 6. Kosten
- Die Definition kostet etwa 6,6 k Tokens. Mit `cache_control` liegt sie im Cache-Präfix, unser Adapter cacht schon.
- Laut Doku ist ein Baum-Read oft billiger als ein Screenshot.
- **Schätzung, nicht belegt:**
  - Unser Formular mit `interactive` ergibt etwa 150–400 Tokens.
  - Erst die Messung im ersten Lauf über `usage` macht das belastbar.

## 7. Empfehlung des researcher für unseren Zuschnitt
- **Aktive Member:**
  - `read_page`, `get_page_text`, `form_input`, `left_click`, `type`, `key`, `scroll_to`, `screenshot`, `wait`
  - optional `navigate`, nur `reload` bzw. `back`
  - Alles andere schalten wir per `configs` ab.
- **Policy in Schichten (fail closed):**
  1. **Netzwerk:** `context.route` hält den Absende-Request zurück, bis der Harness ihn freigibt. Das greift unabhängig davon, ob per Klick, Enter oder Script abgesendet wird.
  2. **Ref-Regel:**
     - Der Executor merkt sich zu jeder Ref `(role, name)`.
     - Ein Klick auf `button "Bestellen"` braucht eine Bestätigung.
     - Unbekannte Refs ergeben einen Fehler.
  3. **Koordinaten-Klicks:** im Browser-Modus ablehnen oder das Element unter dem Punkt bestimmen.
  4. **Enter bzw. `type` mit `\n`:** Ist ein Formularfeld fokussiert, braucht es eine Bestätigung.
  5. **`navigate`:** Allowlist, URL-Parser, nur http und https.
- **Risiken:**
  - Das Ref-Format `ref_N` ist eine Konvention, die wir übernehmen.
  - Das Verhalten von `get_by_ref` bei veralteter Ref ist undokumentiert. Wir fangen den Fehler ab.
  - Die Demo (noVNC) zeigt den Desktop, Claude dagegen Viewport-Bilder.
  - `form_input` umgeht Tastatur-Events, manche Formulare validieren dann nicht.
  - Klassifikatoren können öfter `ask_human` auslösen. Das muss in der Messung sichtbar sein.

## Offen
- `get_by_ref` bei unbekannter Ref und das Ref-Caching in v1.65.3: im Container ausprobieren.
- Die tatsächliche Größe von `read_page` beim Formular: im ersten Lauf messen.
