# Leseliste: Harness, Computer Use, Sicherheit (nur aktuelle Quellen)

**Stand:** 2026-11-27 · Nur Artikel aus 2026 · `[ ]` → `[x]`, wenn gelesen
Ältere Grundlagenartikel (z. B. „Building effective agents“ von 12/2024, „Effective context engineering“ von 2025) sind bewusst **nicht** enthalten. Die Artikel hier lösen sie ab.

## Pflichtlektüre in empfohlener Reihenfolge

### [ ] 1. Best practices for computer and browser use with Claude, 13.05.2026 (42 Min.)
https://claude.com/resources/articles/best-practices-for-computer-and-browser-use-with-claude
**Der wichtigste Artikel für unser Projekt.** Er bezieht sich auf die Modelle 4.6 und 4.7. Die Prinzipien gelten weiter, die Zahlen für Sonnet 5.5 und das Toolset `computer_toolset_20260801` sind in der Doku zu prüfen.
- **Screenshots vorher selbst verkleinern.** Das ist die wirksamste Einzelmaßnahme. Zu große Bilder skaliert die API stillschweigend herunter, dann stimmen die Klickkoordinaten nicht mehr. Start mit 1280×720.
- **Koordinaten umrechnen:** `scale = Bildschirmgröße / gesendete Bildgröße`. Text-Anweisung **vor** das Bild setzen.
- **Kleine Ziele:** Zoom-Aktion, größere UI-Skalierung oder Tastaturnavigation. Ein Koordinatengitter oder das Zerlegen in Kacheln hat **nicht** geholfen.
- **Kontext:** pro Screenshot ca. 1.000–1.800 Tokens. Ein rollender Puffer mit den letzten 3 Screenshots, gekürzt wird in Blöcken (z. B. alle 25), damit der Cache stabil bleibt. Bei langen Läufen wird zusätzlich kompaktiert.
- **Caching:** 4 Breakpoints, einen auf System-Prompt und Tools, drei wandern mit den neuesten Tool-Ergebnissen.
- **Prompt Injection:** Die eingebauten **Injection-Klassifikatoren laufen nur mit dem offiziellen Computer-Use-Tool**, bei eigenen Tool-Definitionen nicht. Konsequenz: Unser Claude-Adapter sollte das offizielle Toolset nutzen.
- Bestätigung durch einen Menschen bei irreversiblen Aktionen nennt der Artikel „die wirksamste Einzelmaßnahme“ gegen Injection.
- Laut der (nicht wörtlich geprüften) Zusammenfassung erwähnt der Artikel einen **„Teach Mode“**, der Demonstrationen aufzeichnet und wieder abspielt. **Das ist relevant für USP 1:** prüfen, wie wir uns abgrenzen (lokales Modell, selbstheilendes Skript).
- Code dazu: https://github.com/anthropics/claude-quickstarts/tree/main/computer-use-best-practices

### [ ] 2. Scaling Managed Agents: Decoupling the brain from the hands, 08.04.2026
https://www.anthropic.com/engineering/managed-agents
- Session-Log (nur Anhängen), zustandsloser Harness und wegwerfbare Sandbox sind getrennt und einzeln austauschbar.
- Eine Schnittstelle zu den „Händen“: `execute(name, input) → string`.
- Das **Log ist die Quelle der Wahrheit**, nicht das Kontextfenster. Der Harness wählt aus, was ins Modell geht.
- Zugangsdaten bleiben außerhalb der Sandbox. Harness-Annahmen bei jedem Modellwechsel neu prüfen.

### [ ] 3. Agent harness design: 3 patterns for harnessing Claude's intelligence, 02.04.2026 (11 Min.)
https://claude.com/resources/articles/harnessing-claudes-intelligence
- Auf das Modell setzen, nicht auf einen komplizierten Harness. Regelmäßig fragen: „Was können wir weglassen?“
- **Cache:** Statisches zuerst, Dynamisches zuletzt. **Das Modell nicht mitten in der Session wechseln** (der Cache gilt pro Modell). Für ein günstigeres Modell lieber einen Sub-Agenten nehmen.
- **Eigene typisierte Tools** dort, wo man prüfen, sperren oder auditieren will. Umkehrbarkeit ist das Kriterium für Bestätigungen.

### [ ] 4. The new rules of context engineering for Claude 5 generation models, 24.07.2026 (7 Min.)
https://claude.dev/blog/the-new-rules-of-context-engineering-for-claude-5-generation-models/
- Ersetzt die Context-Engineering-Regeln von 2025. Neuere Modelle brauchen **weniger starre Regeln und mehr Urteilsspielraum**. Claude Code hat über 80 % seines System-Prompts ohne Qualitätsverlust gestrichen.
- Verhalten über **Tool-Parameter und Enums** steuern statt über lange Beispiele. Progressive Disclosure. CLAUDE.md schlank halten.
- Für uns: System-Prompt des Agenten knapp halten und die Aktionsdefinitionen sauber gestalten.

### [ ] 5. The enterprise guide to securing coding agents, 23.11.2026 (18 Min.)
https://claude.com/resources/articles/enterprise-guide-to-securing-coding-agents
- Eine Urteils-Schicht, die nur mit Wahrscheinlichkeit funktioniert, plus eine **feste Grenzschicht**, die den Schaden begrenzt.
- Der Aktions-Prüfer sieht **keine Tool-Ergebnisse**, also keinen Bildschirminhalt, und prüft nur gegen den Nutzerauftrag. **Fail closed.**
- Menschliche Freigabe allein reicht nicht (zitierte Studie: 13,6 % gegenüber 89 % beim Klassifikator; nicht geprüft). Keine dauerhaften Zugangsdaten, Egress-Allowlist, Vorfälle rekonstruierbar machen.

### [ ] 6. A harness for every task: dynamic workflows in Claude Code, 02.06.2026
https://claude.dev/blog/a-harness-for-every-task-dynamic-workflows-in-claude-code/
- **Quarantäne-Muster gegen Injection:** Ein Leser-Agent ohne Rechte verarbeitet nicht vertrauenswürdige Inhalte, ein Akteur mit Rechten handelt nur auf Basis strukturierter Zusammenfassungen. Das ist eine Idee für die Trennung Beobachtung/Handlung in unserem Harness.
- Benannte Fehlerbilder: vorzeitiges Aufhören, Bevorzugung der eigenen Ausgabe, Zielabdrift nach Kompaktierung.

### [ ] 7. Demystifying evals for AI agents, 09.01.2026
https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- Das **Ergebnis bewerten, nicht den exakten Weg**. Deterministische Prüfer bevorzugen. Jeder Lauf startet in einer sauberen Umgebung.
- **pass@k** (mindestens ein Erfolg) gegenüber **pass^k** (alle k erfolgreich). Für Zuverlässigkeit ist pass^k relevant und eine gute Ergänzung zur Task Success Rate.
- Mit 20–50 Aufgaben aus echten Fehlschlägen beginnen und Transkripte regelmäßig lesen.

### [ ] 8. The components of agent memory, 06.11.2026
https://www.anthropic.com/research/components-of-agent-memory
- Wissen über mehrere Sessions hinweg. **„Dreaming“** ist eine Offline-Auswertung der Logs, die Notizen korrigiert und verdichtet.
- Für uns ist das relevant für die **Schwachstellen-Karte** und für USP 1: aus vergangenen Läufen lernen.
- Nur speichern, was nicht ohnehin auf dem Bildschirm steht, und die immer geladene Schicht klein halten.

## Optional
| | Artikel | Datum | Warum |
|---|---|---|---|
| [ ] | [How the Claude Code team thinks about verification](https://claude.dev/blog/how-the-claude-code-team-thinks-about-verification/) | 16.11.2026 | Verifikation (Inhalt noch nicht geprüft) |
| [ ] | [Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps) | 24.03.2026 | Separater, skeptischer Evaluator, weil die Selbstbewertung unzuverlässig ist |
| [ ] | [Which Claude model should you build with?](https://claude.dev/blog/which-claude-model-should-you-build-with/) | 09.11.2026 | Modellwahl: Sonnet oder Haiku für Entwicklung und Tests |
| [ ] | [Computer use tool (Doku)](https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool) | laufend | aktuelles Toolset `computer_toolset_20260801` |
