# Recherche: Kontextgröße, Compaction und Übergaben bei Subagents

**Stand:** 2026-12-13 · Recherche durch den `researcher`, Quellen abgerufen am 2026-12-04 · Entscheidungen in [PROTOKOLL.md](PROTOKOLL.md)

## Kernaussagen
- **„Ab 200k Tokens funktioniert Claude nicht mehr“ ist nicht belegt.** Belegt ist ein **allmählicher** Qualitätsverlust mit wachsendem Kontext („context rot“, [Anthropic Context windows](https://platform.claude.com/docs/en/build-with-claude/context-windows), [Chroma, Juli 2025](https://research.trychroma.com/context-rot)). Eine feste Schwelle nennt keine Anthropic-Quelle. Die Zahl geht (Einschätzung) auf frühere 200k-Fenster zurück; Opus 5.5 und Sonnet 5.5 haben 1M.
- Claude Code kompaktiert auf 1M-Modellen standardmäßig bei etwa 367K (`auto`, [Model config](https://code.claude.com/docs/en/model-config)). Projektempfehlung: `autoCompactWindow: 200000` (strenger, günstiger, fokussierter).
- Wichtiger als die genaue Zahl: **eine Aufgabe pro Kontext** und **saubere Übergaben** ([Best practices](https://code.claude.com/docs/en/best-practices)).

## Subagents
| Mechanismus | Subagent |
|---|---|
| Kontextfenster | eigenes, getrennt vom Hauptagenten; zurück kommt nur der Bericht |
| Auto-Compaction | eigene; Frontmatter `autoCompactWindow` (Ganzzahl ≥ 100000) wirkt nur unterhalb des geerbten Fensters |
| Harter Stopp | nur `maxTurns` im Frontmatter; danach ist die Ausgabe „partial“ und per Nachricht fortsetzbar |
| Token-Limit | **gibt es nicht** |
| Fortsetzen | Nachricht an denselben Agenten (voller Verlauf) oder neuer Agent mit Übergabebericht (empfohlen bei langem Kontext) |
| Hooks | `SubagentStop` kann den Abschluss blockieren (Agent muss weiterarbeiten, max. 8-mal); `SubagentStart` kann Kontext einfügen; `PreCompact` steuert die Zusammenfassung (sein stdout wird zur Anweisung für die Zusammenfassung); `PostCompact` erhält den Text der Zusammenfassung (`compact_summary`); `SessionStart` mit `source`/matcher `compact` kann Text in den neuen Kontext einspeisen ([Hooks](https://code.claude.com/docs/en/hooks), Stand 2026-12-13). Kein Hook liefert den Kontextverbrauch eines Subagents. |

Quellen: [Subagents](https://code.claude.com/docs/en/sub-agents), [Hooks](https://code.claude.com/docs/en/hooks), [Context window](https://code.claude.com/docs/en/context-window), [Env vars](https://code.claude.com/docs/en/env-vars).

**Unklar, Live-Test geplant:** ob `PreCompact`/`PostCompact` in Subagents feuern und `agent_type` liefern; wie `maxTurns` und `SubagentStop` zusammenwirken; ob das globale `autoCompactWindow` an Subagents vererbt wird.

## Umsetzung (2026-12-04)
- In den Agent-Definitionen (`.claude/agents/*.md`, Kopie des globalen Satzes in `~/.claude/agents/`): `maxTurns` (researcher 80, test-writer 100, developer 120, verifier 40; kalibriert an den Läufen vom 2026-12-04: researcher 46–59, test-writer 30–55, verifier ~5 Tool-Aufrufe) und Abschnitt „Kontext und Übergabe“ mit Pflichtfeldern des Übergabeberichts.
- **Kein** experimenteller Kontext-Hook (hängt an undokumentiertem Transkriptformat).
- **Übergaben** speichert der Hauptagent in `.claude/handoffs/<datum>-<agent>-<thema>.md` (gitignored); Dauerhaftes kommt ins Protokoll.
- **Später, Test-first:** `SubagentStop`-Hook im Projekt, der prüft, dass jeder Bericht mit `Status:` beginnt und bei `pausiert`/`blockiert` die Pflichtabschnitte enthält.
