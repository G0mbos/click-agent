# Recherche: Harness für Click-Agenten

**Stand:** 2026-12-04 · Recherche durch den `researcher`, geprüft und abgelegt vom Hauptagenten.
**Grundlage:** [PROJEKT.md](PROJEKT.md), [RECHERCHE-COMPUTER-USE.md](RECHERCHE-COMPUTER-USE.md), [RECHERCHE-UNSICHERHEIT.md](RECHERCHE-UNSICHERHEIT.md), [PROTOKOLL.md](PROTOKOLL.md)
**Markierungen:** **[NEU]** heißt neu gegenüber den Recherche-Dateien vom 2026-11-27. „Belegt“ heißt aus einer Primärquelle gelesen, „Einschätzung“ ist eine Bewertung oder stammt aus Sekundärquellen.
**Status:** Empfehlung (C) am 2026-12-04 vom Nutzer angenommen. Die Fragen E1–E6 sind durch die Umsetzung entschieden: E1 Thinking adaptiv, E2 rohe Messages API, E3 `zoom` aus (alle drei in [SPEC-CLAUDE-ADAPTER.md](SPEC-CLAUDE-ADAPTER.md)), E4 Budgets im Laufkern ([SPEC-LAUFKERN.md](SPEC-LAUFKERN.md)), E5 Rückfrage über CLI und Web-Demo-UI ([SPEC-RUECKFRAGE.md](SPEC-RUECKFRAGE.md)), E6 DOM und Accessibility Tree schon in Meilenstein 1 ([SPEC-WEB-DOM.md](SPEC-WEB-DOM.md), [SPEC-BROWSER-TOOLSET.md](SPEC-BROWSER-TOOLSET.md)). E7 ist in Abschnitt F beantwortet. E8–E9 sind offen.

---

## A) Neue Erkenntnisse (die wichtigsten zuerst)

### A1. [NEU] Bei Sonnet 5.5 keine Screenshots aus dem Verlauf löschen
Das widerspricht der früheren Annahme eines rollenden Puffers mit den letzten 3 Screenshots.
- **Belegt** ([Doku Computer Use Tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool), Abschnitt „Manage screenshot history“, abgerufen am 2026-12-04):
  - Für Fable/Mythos 5.1 und 5.2, Opus 5.5, Sonnet 5.5 und Haiku 5.5 gilt „Avoid client-side pruning“. Wird ein früherer Screenshot entfernt, werden alle späteren Thinking-Blöcke ungültig.
  - Stattdessen: Screenshots klein genug skalieren, *Tool result clearing* (die Bilder zählen trotzdem zum Request-Limit), *On-demand compaction* vor dem Limit.
  - Wenn doch gekürzt werden muss: `prefix_mismatch_behavior: "drop_block"`, bei Sonnet 5.5 und Haiku 5.5 nur mit `thinking: {"type": "adaptive"}`.
  - Korrektur vom 2026-12-06: Der vollständige Feldpfad ist `thinking.block_binding.prefix_mismatch_behavior`. Er braucht den Beta-Header `thinking-binding-controls-2026-08-01`.
  - Ab mehr als 20 Bildern pro Request gilt für jedes Bild ein strengeres Limit pro Bildseite.
- **Einschätzung:** Kontext-Management ist Sache des Modell-Adapters, nicht des Kerns. Claude-Adapter: append-only plus Compaction. GUI-Owl-Adapter: kürzt selbst (A4).

### A2. [NEU] Offizielles Toolset `computer_toolset_20260801`
**Belegt** (dieselbe Doku-Seite, 2026-12-04):
- Kein Beta-Header, Eintrag `{"type": "computer_toolset_20260801"}`; jede Aktion ist ein eigenes Member-Tool (17 Stück, u. a. `left_click`, `zoom`, `wait`, `left_mouse_down`).
- `computer_20251124` gibt bei Sonnet 5.5 einen Fehler 400; `display_width_px`/`display_height_px` werden abgelehnt.
- **Zu große Bilder werden abgelehnt, nicht mehr verkleinert.** Limit: 2.576 px lange Kante bzw. 4.784 Visual Tokens. Empfohlen 1024×768 oder 1280×720, nicht über 1920×1080.
- Etwa **4.500 Eingabe-Tokens** Mehraufwand pro Request für die Toolset-Definition (ohne `zoom` etwa 410 weniger). Prompt-Caching ist Pflicht.
- Mehrere `tool_use`-Blöcke laufen der Reihe nach; beim ersten Fehler wird gestoppt, die folgenden bekommen „Not executed …“. Bestätigung muss vor jedem Block laufen.
- Injection-Klassifikatoren prüfen Tool-Ausgaben (Screenshots) und lenken das Modell zu einer Rückfrage. Opt-out nur über den Support.
- **Einschätzung:** Die Klassifikatoren sollten auch in einer eigenen Schleife mit Toolset-Deklaration greifen (nicht ausdrücklich belegt, einmal mit präparierter Seite testen). Die Kostenschätzung in PROJEKT.md (Abschnitt 13) enthält den Toolset-Aufwand nicht; aktuelle Richtwerte stehen in Abschnitt F.

### A3. [NEU] SDK-Treiberklasse und Tool Runner (Beta)
**Belegt** ([SDK-Toolsets](https://platform.claude.com/docs/en/agents-and-tools/tool-use/browser-use-sdk), [Tool Runner](https://platform.claude.com/docs/en/agents-and-tools/tool-use/tool-runner), 2026-12-04):
- `anthropic.tools.computer.BetaAbstractComputerToolset20260801`: Man implementiert `screenshot`, `left_click`, `type`, `key` usw.; nicht implementierte Tools werden als deaktiviert gemeldet.
- `confirm`-Callable ist Pflicht, sobald `type`, `key` oder `hold_key` implementiert sind; sieht nur Tool und Eingabe, nicht den Bildschirm.
- `client.beta.messages.tool_runner(...)` mit `max_iterations`.
- Das SDK skaliert keine Bilder, prüft keine Eingaben und begrenzt `duration`, `repeat`, `scroll_amount` nicht.
- Fünf Sicherheitsschritte laut Doku: Desktop isolieren, folgenreiche Aktionen per `confirm` absichern, Terminals und Launcher fernhalten, unsinnige Eingaben ablehnen statt klemmen, alles auf dem Bildschirm als nicht vertrauenswürdig behandeln (auch Fenstertitel, Zwischenablage).
- **Einschätzung:** Der Tool Runner nimmt uns die Kontrolle pro Schritt (Policy, Verifikation, Budgets, Eskalation). Die Doku empfiehlt selbst für Human-in-the-loop die manuelle Schleife. Also: rohe Messages API, eigene Schleife, SDK-Typen höchstens zum Parsen.

### A4. GUI-Owl-1.5: Prompt und Aktionsformat übernehmen, die Schleife nicht
**Belegt** (Code gelesen am 2026-12-04: [utils.py](https://raw.githubusercontent.com/X-PLUG/MobileAgent/main/Mobile-Agent-v3.5/computer_use/utils.py), `run_gui_owl_1_5_for_pc.py`; Repo MIT; Release GUI-Owl-1.5 am 2026-02-14):
- Tool `computer_use`, Aktionen: `key`, `type`, `mouse_move`, `left_click`, `left_click_drag`, `right_click`, `middle_click`, `double_click`, `triple_click`, `scroll`, `hscroll`, `wait`, `terminate(status: success|failure)`, `answer`, `interact`; das Skript kennt zusätzlich `call_user`.
- Ausgabe: `Action: <Kurztext>` plus genau ein `<tool_call>…</tool_call>`.
- Koordinaten laut README relativ 0–1000, Prompt sagt „resolution is 1000x1000“.
- Verlauf: `history_n=4` (letzte 4 Schritte mit Bild, ältere als Text). Model Card: `--limit-mm-per-prompt image=5`, `--max-model-len 32768` ([Hugging Face](https://huggingface.co/mPLUG/GUI-Owl-1.5-8B-Instruct)).
- Schwächen des Referenzcodes: Parsing per `ast.literal_eval` (scheitert an `true`/`false`/`null`); `temperature` wird nicht übergeben; Koordinaten auf die `smart_resize`-Größe statt auf den Bildschirm umgerechnet; keine Handler für `hscroll`, `wait`, `terminate`, `answer`, `interact`; vLLM-Ergebnis wird von einem DashScope-Aufruf überschrieben (`dashscope` nicht importiert); keine Verifikation; Benchmark-Code laut README offen.
- **Einschätzung:** `interact`/`call_user` → `BRAUCHT_INPUT`, `terminate(failure)` → `FEHLGESCHLAGEN`, `terminate(success)` ist nur ein Antrag auf `ERFOLG`, den der Harness nach eigener Endzustandsprüfung gewährt. 0–1000-Umrechnung in Meilenstein 3 mit Kalibriertest prüfen.

### A5. [NEU] UI-TARS-desktop ist archiviert
- **Belegt:** „archived by the owner on Nov 9, 2026“, letzter News-Eintrag Agent TARS CLI v0.3.0 am 2025-11-05, Apache-2.0 ([GitHub](https://github.com/bytedance/UI-TARS-desktop)).
- Scheidet als Harness-Grundlage aus; UI-TARS-1.5-7B bleibt als Vergleichsmodell denkbar.

### A6. [NEU] OSWorld 2.0/2.1
- **Belegt:** 108 lange Aufgaben mit je etwa 27 gewichteten Checkpoints, Mensch im Median etwa 1,6 h ([Epoch AI](https://epoch.ai/benchmarks/osworld-2)). osworld-v2.1 am 2026-09-16, Apache-2.0, unterstützt Claude, GPT, Qwen (OpenAI-kompatibel) ([README](https://raw.githubusercontent.com/xlang-ai/OSWorld-V2/main/README.md)). Paper (arXiv 2606.29537): Opus 4.8 schafft bei 500 Schritten 20,6 %.
- **Unsicher:** OSWorld-Verified-Spitzenwerte etwa 85–90 % (Aggregatoren widersprechen sich, [llm-stats](https://llm-stats.com/benchmarks/osworld-verified)); Agent S4 21,3 % auf OSWorld V2 ([Agent-S](https://github.com/simular-ai/Agent-S)).
- **Einschätzung:** Muster „binärer Erfolg plus Teilerfolg über Checkpoints“ für unsere Messung übernehmen.

### A7. [NEU] Papers 2026 zu Verifikation, Schleifen und Recovery
- **VeriGUI** (ACL 2026, arXiv 2604.05477): jede Aktion sagt ihren sichtbaren Effekt vorher (*Expectation*), danach Prüfung; Metriken Loop Rate und Recovery Success Rate. *Nur Snippet gelesen.*
- **VLAA-GUI** (arXiv 2604.21375, ICML 2026): *Completeness Verifier* lehnt Erfolgsmeldungen ohne sichtbaren Beleg ab, *Loop Breaker* wechselt nach wiederholten Fehlern den Modus; 77,5 % OSWorld, 61,0 % WindowsAgentArena.
- **CANDID** (arXiv 2611.24977, 2026-11-17): Lokale Agenten scheitern vor allem an starren Schleifen und vorzeitigem DONE. Gegenmittel: mehrere Kandidaten sampeln, Wiederholungen hart filtern, DONE nur bei Einstimmigkeit.
- **Reliability of CUAs** (arXiv 2604.17849): dieselbe Aufgabe gelingt einmal und scheitert beim nächsten Mal → wiederholte Läufe auswerten.
- **Lost in Recovery / ReTrace** (arXiv 2610.27954): Recovery messen, indem Fehler kontrolliert eingeschleust werden.
- **Einschätzung, drei Bausteine für uns:** (1) jede Aktion trägt eine Erwartung, die der Verifier prüft; (2) wiederholte Aktionen filtert der Harness hart (Policy, kein Prompt); (3) DONE nie ohne deterministische Endzustandsprüfung. Recovery Rate per Fehlerinjektion messen (z. B. unerwartetes Pop-up).

### A8. [NEU] Beobachtung: mehrere Kanäle, Struktur vor Pixeln
- **AOI** (arXiv 2606.29472, [Code MIT](https://github.com/19PINE-AI/aoi)): etwa 3 Hz Sampling mit Pixel-Änderungs-Gate, 0–5 Keyframes pro Schritt, Text-Narration bleibt beim Kürzen erhalten; +17 bis +48 Prozentpunkte bei dynamischen Aufgaben. Entspricht unserem Ansatz aus RECHERCHE-COMPUTER-USE.md.
- **Hybrid Computer Use** (arXiv 2610.41432, Microsoft): programmatisch, Accessibility, visuell; Effekte als AX-Diffs, Schutz gegen Aktionen auf veraltetem Zustand.
- **ToolCUA** (X-PLUG, arXiv 2605.12481): mehr Tools helfen nicht automatisch, starke Modelle nutzen sie zu oft.
- **Einschätzung:** Accessibility/DOM im Harness zur Verifikation nutzen, dem Modell nur sparsam geben.

### A9. [NEU] Benchmarks für Prompt Injection
- **VPI-Bench** (ICLR 2026, arXiv 2506.02456): 306 Fälle, Injection in der gerenderten Oberfläche; Abwehrmaßnahmen wirken kaum.
- **RedTeamCUA / RTC-Bench** (ICLR 2026, arXiv 2505.21936): 864 Fälle, Angriffserfolg bis 66,2 %.
- **OS-BLIND** (arXiv 2604.10577): Schaden trotz harmloser Aufgabe.
- Nur Snippets/Abstracts gelesen. **Einschätzung:** Muster auf eigene Testseiten übertragen.

### A10. [NEU] Determinismus mit vLLM: Batch Invariance
- **Belegt** ([vLLM-Doku](https://docs.vllm.ai/en/latest/features/batch_invariance/)): `VLLM_BATCH_INVARIANT=1` macht die Ausgabe unabhängig von Batchgröße und Reihenfolge. Beta, NVIDIA ab Compute Capability 8.0, getestet mit Qwen3-VL-2B/-4B (nicht 8B bzw. GUI-Owl), kostet Durchsatz.
- **Einschätzung:** Ohne Batch Invariance sind selbst Läufe mit Temperatur 0 und Seed nicht garantiert reproduzierbar. In Meilenstein 3 testen.

### A11. [NEU] Anthropic „Teach Mode“: drei Wiedergabe-Modi
- **Belegt** ([Best-Practices-Artikel, 2026-05-13](https://claude.com/blog/best-practices-for-computer-and-browser-use-with-claude)): Aufzeichnung pro Schritt (Aktion, Beschreibung, Selektor, Koordinaten, URL, Viewport, Screenshot); Wiedergabe strict / adaptive / goal-oriented, empfohlen adaptive. Bezieht sich auf Modelle der 4.6/4.7-Generation.
- **Einschätzung:** Unser Replay ist strict (ohne Modell), bei Abweichung Eskalation nur für diesen Schritt (adaptive). Abgrenzung für USP 1: Teach Mode ist an Claude gebunden, unser Replay läuft lokal ohne Modell.

### A12. Observability: OpenTelemetry GenAI noch nicht stabil
- **Sekundärquelle:** GenAI-Semantic-Conventions (auch Agent-Spans) im Juli 2026 noch „Development“ ([OTel](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/)).
- **Einschätzung:** Eigenes append-only JSONL-Trajektorienformat als Quelle der Wahrheit, OTel-Export später optional.

---

## B) Vergleich der Harnesses

| Projekt | Zweck | Modell-Kopplung | Lizenz | Letzter Stand | Eignung für uns |
|---|---|---|---|---|---|
| Anthropic computer-use-demo | Referenz: Docker-Desktop (VNC, noVNC), Schleife, Streamlit | nur Claude, schon auf `computer_toolset_20260801` | nicht geprüft | 2026 | **Dockerfile als Vorlage für die Sandbox**, Schleife nicht |
| computer-use-best-practices (Quickstart) | Lehr-Harness: Resize, Pruning, Compaction, Trajektorien-Viewer | Claude | nicht geprüft | 2026 | **Muster übernehmen** (Resize, Trajektorie, Viewer); nur macOS |
| Anthropic-SDK Computer Toolset + Tool Runner | Treiber-Basisklasse, `confirm`, Schleife | nur Claude | SDK MIT | Beta | **Teilweise:** Typen ja, Tool Runner nein |
| Claude Agent SDK | Claude Code als Bibliothek | nur Claude | Commercial ToS | laufend | **Nein:** Coding-Agent, kein vLLM |
| OSWorld / OSWorld-Verified | Benchmark-Harness | modellunabhängig | Apache-2.0 | 2025-07-28 | **Muster:** Aufgabenkonfiguration, deterministische Evaluatoren |
| OSWorld-V2 | lange Aufgaben mit Checkpoints | Claude, GPT, Qwen | Apache-2.0 | v2.1, 2026-09-16 | **Muster:** Checkpoint-Bewertung |
| GUI-Owl-1.5 / Mobile-Agent-v3.5 | einfache PC-Schleife mit pyautogui | GUI-Owl über vLLM | MIT | 2026-02-14 / 2026-05-12 | **Prompt, Tool-Schema, Verlaufsformat übernehmen** (mit Fixes) |
| UI-TARS-desktop / Agent TARS | Desktop-App und Agent-Stack | UI-TARS, Seed, Claude | Apache-2.0 | **archiviert 2026-11-09** | **Nein** |
| Agent S3/S4 (Simular) | Planer und Grounder getrennt, Reflection, Best-of-N | beliebig, vLLM möglich | Apache-2.0 | 2026-11-27 | **Ideen**, keine Basis |
| OpenAI CUA Sample App | Referenz Responses API, Replay-JSON | nur OpenAI | MIT | 2026 | **Nein**, nur Muster Replay-JSON |
| Browser Use 1.0.11 | Web-Agent über CDP | beliebig | MIT | 2026 | **Nein** für Desktop |
| Skyvern | Web-Workflows mit Vision-LLM | beliebig | **AGPL-3.0** | 2026 | **Nein:** nur Web, AGPL |
| Cua (trycua) | Sandboxes, Treiber, Bench | beliebig | MIT / FSL / Teile AGPL | 2026 | **Vorerst nein**, als alternative Sandbox merken |
| AOI | Beobachtungsschicht | modellunabhängig | MIT | 2026-06 | **Idee übernehmen** (Gating, Keyframes, Narration) |

---

## C) Empfehlung: eigener Harness mit übernommenen Teilen (Hybrid)

**Selbst bauen:** Kern aus Schleife, Zustandsmaschine, Policy, Budgets, Verifikation, Logging, Replay.
**Übernehmen:**
1. Docker-Desktop aus der computer-use-demo (Sandbox).
2. Prompt, Tool-Schema und Verlaufsformat von GUI-Owl-1.5 (mit Fixes).
3. Aktionsnamen, Bildlimits und Fehlerprotokoll von `computer_toolset_20260801`, SDK-Typen im Claude-Adapter.
4. Muster aus dem Best-Practices-Quickstart (Resize, Trajektorie) und aus AOI (Beobachtung).

**Begründung:**
1. **Kein bestehender Harness erfüllt die Kernanforderung**: lokal (GUI-Owl/vLLM) und Claude gleichwertig, dazu die Garantien „genau ein Endzustand“, harte Budgets, Policy vor jeder Aktion.
2. **Fairer Vergleich**: Die 6 Messwerte sind nur vergleichbar, wenn Schleife, Verifikation und Logging für alle Modelle gleich sind und sich nur der Adapter unterscheidet.
3. **Garantien gehören in deterministischen Code**: Die Gewinne in den Papers 2026 (VLAA-GUI, CANDID, VeriGUI) kommen aus Harness-Funktionen. In einem fremden Framework müssten wir sie trotzdem selbst bauen, gegen dessen Architektur.
4. **Erklärbarkeit und Testbarkeit**: schlanker Kern mit Protocols, ohne Modell testbar (Fakes, Hypothesis).
5. **Kein Rad neu erfinden**: Sandbox, Prompts und Aktionsschemata von den Herstellern, damit die Modelle in ihrem Trainingsformat bleiben und die Injection-Klassifikatoren aktiv sind.

**Risiko:** mehr Wartung. Bleibt klein, wenn alles Modellspezifische in den Adaptern steckt.

---

## D) Vorschlag für die Architektur (`src/click_agent/`)

| Modul | Verantwortung | Schnittstelle (grob) |
|---|---|---|
| `domain/actions.py` | Aktionen als Pydantic-Union mit Diskriminator: `Click`, `DoubleClick`, `RightClick`, `Drag`, `Scroll`, `TypeText`, `Key`, `Wait`, `Zoom`, `RequestInput(question)`, `Finish(claimed)`, jeweils mit optionaler `expectation` | unveränderliche Datentypen |
| `domain/geometry.py` | Koordinatenräume (Display, gesendetes Bild, Modellraum: Claude-Pixel bzw. GUI-Owl 0–1000), Umrechnung, „liegt im Bild“ | `to_display(pt, space)`, `to_model(...)` |
| `core/state_machine.py` | `INIT → OBSERVE → DECIDE → POLICY → (CONFIRM) → EXECUTE → VERIFY → …`, vier Endzustände | reine Funktion `transition(state, event)` |
| `core/budget.py` | Schritte, Tokens, Kosten, Zeit (Uhr injiziert) | `charge(usage)`, `exhausted()` |
| `core/loop_detector.py` | Fenster über (Screen-Hash, normalisierte Aktion), „Bildschirm unverändert nach N Aktionen“, Wiederholungsfilter | `observe(step) -> LoopVerdict` |
| `core/policy.py` | prüft Aufgabe und Aktion (nicht den Bildschirm): Allowlist, Wertgrenzen, Koordinaten im Bild, irreversible Aktionen, Wiederholungen; fail closed | `check(task, action, history) -> Allow \| Confirm \| Deny` |
| `core/runner.py` | Orchestrator, schreibt jeden Übergang in den Recorder | `run(task, deps) -> RunResult` |
| `observe/` | Screenshot, Resize (fest pro Session), später Frame-Diff à la AOI | `capture() -> Observation` |
| `execute/` | `Executor`-Protocol; `FakeExecutor`, `XdotoolExecutor` (Docker/X11), später Playwright | wirft `ExecutionError` statt zu klemmen |
| `verify/` | Bildschirm verändert? Erwartung erfüllt? Endzustandsprüfer (nur er setzt `ERFOLG`) | `verify_step(...)`, `check_goal(task, env)` |
| `deciders/` | `Decider`-Protocol; `ScriptedDecider`, `ReplayDecider`, `GuiOwlDecider`, `ClaudeDecider`; Kontext-Management im Adapter | `decide(ctx) -> Decision` |
| `escalate/` | Replay → GUI-Owl → Sonnet → Mensch, Auslöser aus Unsicherheitsschichten A–D | `next(decider, signals)` |
| `human/` | `HumanGate`: Bestätigung und Rückfrage (CLI, später UI), Fake für Tests | `confirm(action)`, `ask(question)` |
| `record/` | append-only JSONL pro Lauf, Screenshots mit Hash; Felder: Zeit, Zustand, Aktion, Policy-Urteil, Verifikation, Tokens, Kosten, Modell, Dauer | `append(event)`, `Trajectory.load()` |

**Leitgedanken:** Das Log ist die Quelle der Wahrheit. Der Kern kennt kein Modell und keine API. Das Modell schlägt nur eine `Action` vor; Policy, Bestätigung, Ausführung und Urteil liegen beim Harness.

**Erster Baustein (ohne API-Kosten):** Laufkern aus `state_machine`, `budget`, `loop_detector`, `policy`, `runner` plus Typen aus `domain/actions.py`, mit `ScriptedDecider`, `FakeExecutor`, `FakeHumanGate`, `FakeClock`, In-Memory-Recorder.
- Property-Tests: jeder Lauf endet in genau einem Endzustand; kein Budget überschritten (höchstens um den laufenden Schritt, spezifiziert); keine `Deny`-Aktion erreicht den Executor; jeder Übergang im Recorder.
- Beispiele: `Finish(success)` ohne `check_goal` → kein `ERFOLG`; `RequestInput` → `BRAUCHT_INPUT`; irreversible Aktion ohne Bestätigung nie ausgeführt; drei identische Aktionen bei unverändertem Bildschirm → Loop-Detector; Timeout über Fake-Uhr → `ABGEBROCHEN`.
- Zustandsbasiert: `RuleBasedStateMachine` (Hypothesis).

**Zweiter Baustein:** `domain/geometry.py` (Hin- und Rückweg, Randpixel, 0–1000, Seitenverhältnisse).

---

## E) Offene Fragen an den Nutzer
1. Thinking bei Sonnet 5.5 adaptiv an? (Vorschlag: ja, Verlauf append-only, Compaction.)
2. Claude-Adapter: rohe Messages API (empfohlen) oder SDK-Treiberklasse (Beta)?
3. `zoom` aktivieren? (+410 Tokens pro Request; GUI-Owl hat kein Zoom.)
4. Startwerte für Budgets (z. B. 30 Schritte, 0,50 $, 5 min) und Schleifenschwelle (z. B. 3)?
5. Rückfrage-Kanal in Meilenstein 1: nur CLI oder kleine Web-UI?
6. Accessibility/DOM schon in Meilenstein 1 zur Verifikation oder erst ab Meilenstein 4?
7. Kostenschätzung mit Toolset-Aufwand und aktuellen Preisen neu rechnen lassen?
8. vLLM Batch Invariance in Meilenstein 3 testen?
9. Testseiten für Prompt Injection an VPI-Bench und RedTeamCUA anlehnen?

---

## F) Modellwahl und API-Stand (Nachtrag 2026-12-06, `researcher`)
**Belegt** (alle Quellen abgerufen am 2026-12-06):
- [choosing-a-model](https://platform.claude.com/docs/en/about-claude/models/choosing-a-model): Computer Use steht bei Opus 5.5. Fable 5.2 erst, wenn Opus bei hohem Effort nicht reicht. Haiku 5.5 ist „especially well-suited“ für Computer Use.
- [pricing](https://platform.claude.com/docs/en/about-claude/pricing).
- Produktseiten zu Sonnet 5.5, Haiku 5.5 sowie Fable und Mythos 5.2 auf anthropic.com.

| Modell | OSWorld 2.1 offline, partial | Ein-/Ausgabe $/MTok | Cache-Lesen | Thinking |
|---|---|---|---|---|
| Fable 5.2 | 89,3 % | 8 / 40 | 0,20 | adaptiv, nicht abschaltbar |
| Opus 5.5 | 87,2 % | 4 / 20 | 0,20 | adaptiv, nicht abschaltbar |
| Sonnet 5.5 | 83,9 % | 2 / 10 | 0,10 | adaptiv, auch `between_tools` |
| Haiku 5.5 | 72,4 % | 0,10 / 0,50 bis 100k Prompt, darüber 0,50 / 2,50 | 0,01 | adaptiv, abschaltbar |

**Bildlimits:**
- Für alle Modelle gleich: 2.576 px lange Kante und 4.784 Visual Tokens. Ein Bild mit 1280×720 kostet etwa 1.196 Tokens.
- Bei mehr als 20 Bildern pro Request gilt ein strengeres Limit pro Bildseite. Die Zahl dazu nennt die Doku nicht.

**Toolset:** `computer_toolset_20260801` ist für alle 5.5er und für Fable 5.2 Pflicht.

**Fable 5.2 hat zusätzliche Einschränkungen:**
- Ein strenger Prefix-Check: Jede Änderung am Verlauf führt zu Fehler 400.
- Die Thinking-Blöcke sind an das Modell gebunden.
- Die Daten werden 30 Tage aufbewahrt.

**Thinking und Effort:**
- Thinking: `thinking: {"type": "adaptive", "display": "summarized"}`. Der Default ist `omitted`, dann gibt es keinen lesbaren Text.
- Effort: `output_config: {"effort": ...}`. Bei Sonnet und Haiku ist der Effort pro Nachricht änderbar, ohne dass der Cache verfällt.

**Compaction und Context Editing:**
- Compaction auf Abruf: `compaction: {"type": "summarize"}`, Beta-Header `compact-2026-09-04`. Dabei gehen Bilder verloren.
- Compaction nach Schwelle: `compact_20260112` in `context_management`.
- Die beiden lassen sich nicht im selben Request kombinieren.

**SDK:** `anthropic` 2.17.0 (2026-12-03).

**Einschätzung (grobe Kosten pro Aufgabe):**
- Annahmen: 20 Schritte, Cache aktiv, 400–1.000 Ausgabe-Tokens pro Schritt.

  | Modell | Kosten pro Aufgabe |
  |---|---|
  | Haiku | ~0,01–0,02 $ |
  | Sonnet | ~0,22–0,38 $ (ohne Cache ~0,98 $) |
  | Opus | ~0,43–0,75 $ |
  | Fable 5.2 | ~0,78–1,40 $ |

- Die Thinking-Menge ist die größte Unbekannte. Sie wird aus `usage` der ersten Läufe nachgemessen.

**Unsicher:**
- Strenge OSWorld-Werte (Opus 53,2 %, Sonnet 48,8 %) stehen nur in einem Snippet.
- Zur Klickgenauigkeit der 5.5er gibt es keine Primärquelle.
- Ob Opus die Thinking-Blöcke von Sonnet lesen kann, ist ungeprüft.

**Entscheidung des Nutzers (2026-12-06):**
- Sonnet 5.5 ist die Referenz.
- Haiku 5.5 dient der Fehlersuche.
- Der Effort steht auf `medium`.
- Siehe [PROTOKOLL.md](PROTOKOLL.md).

---

## G) Klick-Darstellung im Demo-Video und Markteinordnung (Nachtrag 2026-12-06, `researcher`)
**Klicks sichtbar machen:**
- **Warp:** Das Video wird aus einem Ereignisprotokoll nachbearbeitet. Es zeigt „click ripples“ (sich ausbreitende Kreise) und Bewegungsspuren, Tastenkürzel als kleine Beschriftung („Pill“), bei Texteingabe nur „typing…“. Leerlauf wird herausgeschnitten. Quelle: https://docs.warp.dev/agent-platform/capabilities/computer-use/testing-and-recordings/ (belegt).
- **Anthropic computer-use-demo, e2b, UI-TARS-desktop, Agent S, trycua:** Live-Bildschirm per noVNC bzw. Stream, keine dokumentierte Klick-Hervorhebung (Einschätzung, nicht jeder Quelltext geprüft).
- **browser-use:** Hebt Elemente im DOM hervor. Das ist eine reine Web-Technik und für uns nicht übertragbar.
- **Für uns:**
  - **Kein Overlay auf dem X-Display**, also weder ein eigenes Fenster noch screenkey. Es erscheint in den Screenshots des Agenten und verfälscht Verhalten und Messung.
  - Geeignet sind die Nachbearbeitung aus `events.jsonl` oder ein Overlay im Browser über der noVNC-Ansicht.
  - Stolperfallen:
    - den Startzeitpunkt der Aufnahme mitloggen, für den Zeitabgleich
    - Koordinaten im Bildschirmmaß 1280×800 angeben
    - Text von sensiblen Eingaben ausblenden
- **x11grab:** `-draw_mouse 1` zeichnet den Cursor über XFixes. Ob er in unserem Container sichtbar ist, ist ungeprüft. Ein Klick selbst ist daran nie zu sehen.

**Markt (Stand Ende 2026, Details in Abschnitt B):**
- **Kommerziell:**
  - Anthropic Computer Use
  - OpenAI Computer-Use-Tool bzw. ChatGPT agent
  - Google Gemini Computer Use (nur Browser)
  - Microsoft Copilot Studio „computer-using agents“ (Web und Desktop, Allowlist)
  - Warp Computer Use
- **Open Source:**
  - browser-use (MIT)
  - Skyvern (AGPL)
  - Agent S (Apache-2.0)
  - trycua
  - UI-TARS-desktop (archiviert 2026-11-09)
  - GUI-Owl-1.5 (MIT)
- **Benchmarks (unsicher, nur Aggregatoren):**
  - OSWorld-Verified: Spitze etwa 85–86 % (Okt. 2026), Mensch etwa 72 %
  - OSWorld-V2 (lange Aufgaben): etwa 20 %
  - ScreenSpot-Pro: etwa 79–93 %
  - GUI-Owl-1.5-8B: etwa 52 % auf OSWorld-Verified

**Einordnung (ehrlich):**
- **Üblich:**
  - die Schleife aus Screenshot, Modell und Aktion
  - Docker mit Xvfb
  - Video und Trajektorien-Logs
  - Bestätigung kritischer Aktionen
  - Allowlists
  - lokale GUI-Modelle über vLLM
- **Eher unterscheidend, als Kombination:**
  1. Policy, Budgets und genau ein Endzustand als geprüfter Code statt im Prompt
  2. derselbe Harness für das lokale Modell und Claude, also ein fairer Vergleich mit 6 Messwerten
  3. konsequent test-first, mit Mutation Testing
- **Nicht:**
  - die Ersten
  - besser in Benchmarks
  - ein Produkt (der PoC deckt 1–2 Programme ab)

**Positionierungssatz für BDS421:** „Neu ist nicht das Klicken an sich, sondern wie man so einen Agenten verlässlich und erklärbar betreibt: Regeln, Budgets und Bestätigungen sind geprüfter Code, jeder Lauf endet in genau einem Endzustand, und weil lokales Modell und Claude im selben Harness laufen, können wir ehrlich messen, wann sich welches lohnt.“

## Unsicher oder widersprüchlich
- OSWorld-Verified-Spitzenwerte (Aggregatoren widersprechen sich).
- VeriGUI, VPI-Bench, RedTeamCUA: nur Snippets gelesen.
- GUI-Owl-Koordinaten: README „relativ 0–1000“, Prompt „1000×1000“, Code skaliert auf `smart_resize` → empirisch prüfen.
- Injection-Klassifikatoren in eigener Schleife: plausibel, nicht ausdrücklich belegt.
- Lizenzen der Anthropic-Quickstarts und Inhalt des Dockerfiles nicht geprüft.
- OTel-Status nur aus einer Sekundärquelle (Juli 2026).

## Weitere Quellen
- Claude Agent SDK: https://code.claude.com/docs/en/agent-sdk/overview
- Quickstarts: https://github.com/anthropics/claude-quickstarts/tree/main/computer-use-demo · https://github.com/anthropics/claude-quickstarts/tree/main/computer-use-best-practices
- GUI-Owl: https://github.com/X-PLUG/MobileAgent · arXiv 2602.16855 · 2508.15144 · ToolCUA: https://github.com/x-plug/ToolCUA
- OpenAI CUA Sample: https://github.com/openai/openai-cua-sample-app · Browser Use: https://github.com/browser-use/browser-use · Skyvern: https://github.com/Skyvern-AI/skyvern · Cua: https://github.com/trycua/cua
- OSWorld: https://github.com/xlang-ai/OSWorld · Hybrid Computer Use: https://arxiv.org/abs/2610.41432
