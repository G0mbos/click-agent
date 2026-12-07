# Recherche: Abgleich mit Anthropics `computer-use-best-practices`, Chat und DOM
Stand 2026-12-06 · Recherche des `researcher` · Anlass: Abgleich mit Anthropics Computer-Use-Quickstart, inklusive Chat-Varianten sowie DOM bzw. Accessibility Tree (siehe `docs/PROJEKT.md`, Abschnitt 4).

**Quellen und Stand:**
- `anthropics/claude-quickstarts`:
  - `computer-use-best-practices` (Commit `930ad10`, 2026-10-23)
  - `computer-use-demo` (`12349bb`, 2026-10-29)
- Blog „Best practices for computer and browser use“ (2026-05-13)
- Plattform-Doku: computer-use-tool, browser-use-tool, browser-use-sdk
- Playwright 1.65.3 (PyPI)

Gelesen wurden die Dateien per WebFetch, also als Zusammenfassung. Die Bezeichner sind exakt.

## 1. Einordnung des Repos
- Das Best-Practices-Repo läuft nur auf **macOS ohne Docker** (pyautogui) und zielt auf die **4.6/4.7-Modelle**. Für Docker und Linux verweist es auf `computer-use-demo`.
- Wir nutzen das **gehostete** `computer_toolset_20260801`. Anthropic nimmt standardmäßig ein selbst definiertes Schema. Nur beim gehosteten Tool laufen die Klassifikatoren gegen Prompt Injection. Unsere Wahl ist also bewusst anders, und besser.

## 2. Abgleich (Kurzfassung)
| Thema | Anthropic | wir | Bewertung |
|---|---|---|---|
| Verlauf kürzen | die letzten 3 Bilder behalten (für 4.x) | nur anhängen | **richtig für 5.5:** Laut Doku verwirft Kürzen bei Sonnet und Haiku 5.5 alle späteren Thinking-Blöcke |
| Compaction | ab 150k (`compact_20260112`) | fehlt | später, bei langen Läufen bzw. Chat |
| Prompt Caching | system plus 3 wandernde Breakpoints | system plus automatisch | passt (wir hängen nur an) |
| Thinking | medium | adaptiv, medium | passt; für Haiku eventuell `low` messen |
| Fehler 429/5xx | 5 Versuche mit exponentiellem Backoff | **kein Warten**, nach 3 Fehlern Abbruch | **übernehmen** |
| Wartezeit nach Aktionen | kurze Pausen | **keine** (`sandbox/x11.py`, geprüft) | **übernehmen**: warten, bis der Bildschirm ruhig ist, mit Obergrenze |
| System-Prompt | Datum, Firefox-Hinweise, „Koordinaten = letzter Screenshot“ | kurz | **übernehmen** (klein) |
| Bild | höchstens 1568 px, JPEG 75, Mindestgröße gegen schwarze Bilder | 1280×800 PNG | passt; Prüfung auf schwarzes Bild optional |
| Bestätigung, Policy, Sandbox | keine bzw. nur „VM benutzen“ | Docker, Policy, Bestätigung | wir sind weiter |
| Batching | `computer_batch` | eine Aktion pro Schritt | bewusst anders; später als Kostenhebel messen |
| Zoom | an | aus | erst bei Fehlklicks auf kleine Ziele |
| Oberfläche | Trajektorien-Viewer; Demo: Streamlit-Chat mit noVNC | Starlette, noVNC, Ringe, Begründung, Stopp | Viewer für gespeicherte Läufe übernehmen; Chat siehe Abschnitt 3 |

## 3. Chat wie in der Anthropic-Demo
> **Verworfen am 2026-12-07** (siehe [PROTOKOLL.md](PROTOKOLL.md)). Die Varianten A, B und C bleiben als Entscheidungsgrundlage stehen, umgesetzt wurde kein Chat.

**So macht es Anthropic:**
- Folgenachrichten werden an **dieselbe** `messages`-Liste angehängt.
- `max_iters` gilt pro Nachricht. Ein Sitzungsbudget gibt es nicht.
- Eine neue Nachricht während eines Laufs unterbricht ihn: Offene `tool_use` bekommen ein Fehler-Ergebnis.
- Tool-Aufrufe, Screenshots und Thinking erscheinen im Chat.
- Rückfragen des Modells sind nur normaler Text.

**Varianten für uns:**
- **A, jede Nachricht ein neuer Lauf** mit Textzusammenfassung der Vorläufe:
  - Vorteile: einfach, kleiner Kontext, geht auch mit GUI-Owl.
  - Nachteil: Bilder und Thinking der Vorläufe gehen verloren.
- **B, Fortsetzung auf demselben Claude-Verlauf** (Empfehlung des researcher):
  - Jede Nachricht ist ein eigener Lauf mit Budget und Endzustand.
  - Der Decider behält den Verlauf. Die Antwort auf `ask_human` wird zum `tool_result`.
  - Dazu kommt ein hartes **Sitzungsbudget**.
  - Heute setzt `_next_user_content` den Verlauf bei leerem `ctx.history` zurück (`deciders/claude.py`). Das muss sich ändern.
- **C, Nachrichten in den laufenden Lauf einspeisen:**
  - Gibt es bei Anthropic nicht. Bricht die Vorhersagbarkeit, weil sich die Aufgabe mitten im Lauf ändert.
  - Nicht empfohlen. Stattdessen: Stopp, dann eine neue Nachricht.

**Sicherheit:**
- Chat-Text ist eine Anweisung des Menschen und kommt nur aus der UI, als eigener, gekennzeichneter `text`-Block. Der Bildschirm bleibt Daten.
- Die Policy prüft gegen die Aufgabe plus die Nachträge.
- Folgeläufe mit Freitext bleiben „ungeprüft“.

## 4. DOM bzw. Accessibility Tree
**Anthropics offizielles `browser_toolset_20260801`:**
- stable, unterstützt Sonnet und Haiku 5.5
- `read_page` liefert den Accessibility Tree mit `[ref_N]`. Klicks gehen auf Ref oder Koordinate. Dazu `find`, `get_page_text`, `form_input`.
- Klassifikatoren laufen auch hier.
- Die Definition kostet etwa 6.600 Tokens, mit Cache billig.
- Es lässt sich zusammen mit dem Computer-Toolset deklarieren.
- Doku: „read the tree before you screenshot“. Nur gerenderten Baum bzw. sichtbaren Text weitergeben, kein HTML-Rohformat, damit versteckter Text Claude nicht erreicht.
- Domain-Allowlist, nur http und https, Bestätigung.

**Zugang in Docker:**
- **Empfehlung:** Playwright 1.65.3 (Apache-2.0) mit **Chromium sichtbar auf `DISPLAY=:99`**.
  - `page.aria_snapshot(mode="ai")` liefert Refs, `page.get_by_ref()` gibt es seit 1.64.
  - Screenshots, xdotool und noVNC funktionieren weiter.
- **Firefox ESR:** Playwright braucht einen eigenen, gepatchten Firefox. BiDi mit Standard-Firefox ist noch experimentell. Ob `aria_snapshot(mode="ai")` damit voll geht, ist unbelegt.
- **AT-SPI** für Desktop-Programme wie Mousepad: möglich, aber aufwendig und nicht erprobt. Kandidat für M4.

**Nutzung:**
1. `browser_toolset_20260801` für Claude mit einem eigenen Playwright-Executor.
2. Zusätzlich ein `DomGoalCheck` im Harness: Er prüft das Ziel über den DOM, ohne Tokens und modellunabhängig, also auch fair gegenüber GUI-Owl.

**Aufwand:**
- Playwright-Umgebung mit `DomGoalCheck`: 1 Baustein
- `browser_toolset` im Adapter: 1–2 Bausteine
- AT-SPI: groß

## 5. Empfohlene Reihenfolge (researcher)
1. Wartezeit nach Aktionen und Backoff bei 429, 529 und 5xx
2. System-Prompt ergänzen
3. Chat, Variante B (verworfen am 2026-12-07)
4. Playwright mit Chromium und `DomGoalCheck`
5. `browser_toolset` mit A/B-Messung gegen „nur Screenshots“
6. Viewer für Läufe; Zoom, Batching und Compaction nach Bedarf; AT-SPI in M4

## Unsicher bzw. offen
- Firefox mit `aria_snapshot(mode="ai")`
- Wie stark die fehlende Wartezeit unsere Läufe stört
- AT-SPI im Image
