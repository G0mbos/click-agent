# Click Agent

Ein KI-Agent, der Programme selbstständig bedient: Er sieht die Oberfläche über Screenshots, entscheidet über die nächste Aktion (klicken, tippen, scrollen) und prüft das Ergebnis.

> **Status:** Planung und Recherche. Code folgt.

## Überblick
- **Eigener Agent Harness** mit einem modellunabhängigen Kern (Schleife, Beobachtung, Sicherheit, Verifikation, Logging)
- **Modelle:** Claude Sonnet 5.5 (API) und GUI-Owl-1.5-8B (lokal über vLLM)
- **Ausführung:** isolierte Linux-Desktop-Umgebung in Docker
- **Sicherheit:** mehrschichtiger Schutz gegen Prompt Injection über Bildschirminhalte
- **Messung:** Task Success Rate, Action Accuracy, Execution Time, Number of Steps, Recovery Rate, Cost per Task

## Dokumentation
- [`CLAUDE.md`](CLAUDE.md): Projektkontext, Architektur, Entscheidungen
- [`docs/`](docs/): Lernplan, Leseliste, Recherchen, Entscheidungsprotokoll
