# Lernplan: Click-Agent-Projekt

In jeder Phase wird etwas selbst gebaut, nicht nur gelesen. Die Zeitangaben gehen von einigen Stunden pro Tag aus.
Fortschritt hier abhaken: `[ ]` wird zu `[x]`.

---

## Phase 0: Grundverständnis (1–2 Tage)
**Ziel:** Verstehen, was ein Computer-Use-Agent ist und warum er scheitert.

- [ ] Anthropic-Doku „Computer Use“ lesen (Schleife Screenshot → Aktion → Screenshot)
- [ ] Das ReAct-Prinzip (Reasoning + Acting) verstehen
- [ ] OSWorld-Paper bzw. -Website lesen, vor allem die Fehleranalyse
- [ ] **Hands-on:** Die Anthropic-Computer-Use-Demo (Docker) mit 3–4 Aufgaben ausprobieren und beobachten, wo sie scheitert

**Fertig, wenn:** Du die Schleife in 2 Minuten erklären kannst und drei typische Fehlerarten kennst.

## Phase 1: Web-Automatisierung, der deterministische Teil (3–4 Tage)
- [ ] Playwright: Locators (`get_by_role`, `get_by_label`), Waits, Screenshots
- [ ] `playwright codegen` ausprobieren
- [ ] Den Accessibility Tree in den Chrome DevTools ansehen (Elements → Accessibility)
- [ ] Stagehand: `act(...)` und Action-Caching
- [ ] **Hands-on:** Einen Ablauf erst mit Playwright, dann mit Stagehand automatisieren und Geschwindigkeit, Kosten und Zuverlässigkeit vergleichen

**Fertig, wenn:** Du für einen Web-Ablauf entscheiden kannst, welche Schritte fest skriptet und welche per KI laufen sollten.

## Phase 2: Desktop-Automatisierung (3–4 Tage)
- [ ] Eingaben simulieren: pyautogui, xdotool
- [ ] Accessibility-APIs: Windows UI Automation / pywinauto, Linux AT-SPI
- [ ] Isolierte Umgebung: VM (VirtualBox/QEMU) oder Docker mit Xvfb + VNC
- [ ] Koordinaten-Skalierung einmal selbst durchrechnen
- [ ] **Hands-on:** Einen Texteditor-Ablauf einmal per Koordinaten und einmal per pywinauto automatisieren

**Fertig, wenn:** Du weißt, ob ein Programm über Accessibility-APIs steuerbar ist oder nur per Screenshot.

## Phase 3: Modelle lokal betreiben (3–5 Tage)
- [ ] vLLM-Doku: Server starten, OpenAI-API, `--max-model-len`, `--gpu-memory-utilization`, Bildlimits
- [ ] VRAM-Rechnung für ein 8B-Modell in BF16, FP8 und 4-Bit
- [ ] Vision-Tokens: Was kostet ein Screenshot bei welcher Auflösung?
- [ ] Papers lesen: GUI-Owl / Mobile-Agent (X-PLUG, Alibaba) und UI-TARS (ByteDance), vor allem Aktionsformat und Benchmarks
- [ ] **Hands-on:** Eine GPU stundenweise mieten oder die eigene Grafikkarte nutzen, einen Screenshot an vLLM schicken und die zurückgegebene Klickposition prüfen

**Fertig, wenn:** Das lokale Modell eine verwertbare Aktion zurückgibt.

## Phase 3b: Agent Harness verstehen und Best Practices recherchieren (2–4 Tage)
**Ziel:** Wissen, wie man einen Agent Harness baut und was die bewährten Methoden sind, um danach fundiert zwischen eigenem und bestehendem Harness zu entscheiden.

- [ ] Grundlagen: Was gehört in einen Harness (Schleife, Tools, Kontext, Guardrails, Verifikation, Logging)?
- [ ] Bestehende Harnesses ansehen und vergleichen:
  - Anthropic Computer-Use-Demo bzw. Computer-Use-Toolset im SDK
  - Claude Agent SDK
  - Open-Source-Agenten aus der Forschung, z. B. die Harnesses von OSWorld, UI-TARS und GUI-Owl / Mobile-Agent
- [ ] Best Practices recherchieren: Kontext-Management (Screenshot-Historie kürzen), Fehlerbehandlung, Retries, Sicherheit und Prompt Injection, Evaluierung, Observability
- [ ] Die Artikel aus [LESELISTE.md](LESELISTE.md) lesen (Aktualität geprüft am 2026-11-27)
- [ ] Ergebnis in `docs/RECHERCHE-HARNESS.md` festhalten, mit einer Empfehlung „eigener Harness vs. bestehender“
- [ ] Entscheidung treffen und in `docs/PROTOKOLL.md` eintragen

**Fertig, wenn:** Du die Bausteine eines Harness erklären und begründen kannst, wie unserer aussehen soll.

## Phase 4: Eigenen Mini-Agenten bauen (4–5 Tage)
- [ ] Schleife: beobachten → Modell fragen → ausführen → prüfen
- [ ] Austauschbares Modell-Interface (Claude und lokales Modell)
- [ ] Logging pro Schritt (Screenshot, Antwort, Aktion, Dauer, Tokens)
- [ ] Verifikation nach jeder Aktion
- [ ] Abbruchregeln: maximale Schrittzahl, Erkennung von Kreisläufen

**Fertig, wenn:** Der Agent einen Ablauf mit 5–10 Schritten meistens schafft und du Fehlschläge im Log nachvollziehen kannst.

## Phase 5: Messen und Bewerten (2–3 Tage)
- [ ] Ein automatisch prüfbares Erfolgskriterium pro Ablauf festlegen
- [ ] Jeden Ablauf 10–20× laufen lassen
- [ ] Die 6 vorgegebenen Messwerte erfassen: Task Success Rate, Action Accuracy, Execution Time, Number of Steps, Recovery Rate, Cost per Task (siehe CLAUDE.md, Abschnitt 3)
- [ ] Break-even berechnen: Server (fixe Monatskosten) gegen API (Kosten pro Aufruf)

**Fertig, wenn:** Eine Tabelle „lokal vs. Sonnet vs. Hybrid“ vorliegt.
