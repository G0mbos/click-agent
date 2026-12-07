---
paths:
  - "src/**"
  - "tests/**"
  - "scripts/**"
  - ".claude/hooks/**"
---
# Regeln für Code (laden nur, wenn Code-Dateien berührt werden)

Code wird von BDS421 begutachtet. Was ein Werkzeug erzwingt, steht nur als Verweis da.

## Erzwungen (pre-commit, CI, Hooks)
- ruff (inkl. Annotationen `ANN`, Security `S`), `mypy --strict` mit Pydantic-Plugin, pytest: Konfiguration in `pyproject.toml`, Hooks in `.pre-commit-config.yaml`.
- Test-first und Rollen (`test-writer` → `developer` → `verifier`): durchgesetzt von `.claude/hooks/guard.py`, siehe [docs/HARNESS-REGELN.md](../../docs/HARNESS-REGELN.md) und [docs/TEST-STRATEGIE.md](../../docs/TEST-STRATEGIE.md).
- Ausnahmen (`# type: ignore`, `Any`, `cast`) nur mit Fehlercode und Begründung.

## Nicht maschinell prüfbar
- Daten von außen (Modell-Antworten, `.env`, gespeicherte Abläufe) mit Pydantic validieren, bevor sie verarbeitet werden.
- Fehler sauber behandeln, fail closed bei allem Sicherheitsrelevanten. Konfiguration über `.env` mit `.env.example`.
- Lieber einfach und solide als überladen; keine Features ohne Bedarf.

## Harness-Code: Kosten und Grenzen (immer)
- Jeder Lauf endet in genau einem Endzustand (`ERFOLG`, `BRAUCHT_INPUT`, `FEHLGESCHLAGEN`, `ABGEBROCHEN`); harte Budgets für Schritte, Kosten und Zeit; Token-Limit optional, weil das Kostenlimit die Tokens schon begrenzt (Entscheidung des Nutzers 2026-12-04).
- Sicherheit als ausführbare Policy zwischen Modell und Ausführung, nicht nur im Prompt.
- Kontext-Management liegt im Modell-Adapter, nicht im Kern (Recherche 2026-12-04, [docs/RECHERCHE-HARNESS.md](../../docs/RECHERCHE-HARNESS.md) A1): Claude (Sonnet 5.5) bekommt den Verlauf nur ergänzt, nie gekürzt, dazu Compaction; GUI-Owl bekommt die letzten 4 Bilder, ältere Schritte als Text.
- Prompt Caching für System-Prompt und Tool-Definitionen.
- Screenshots nicht größer als nötig.
- Deterministische Schritte und Action-Caching vor Modell-Aufrufen.
- Tokens und Kosten pro Schritt loggen (Messwert Cost per Task).
