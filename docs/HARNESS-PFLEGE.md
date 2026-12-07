# Harness-Pflege („Garden your harness“)

> Stand: 2026-12-03 · Grundlage: Recherche zum Reddit-Thread „57 papers“ und Marmelab, „The State Of AI Harness Engineering 2026“ (siehe [PROTOKOLL.md](PROTOKOLL.md)).
> Grundsatz: **erst streichen, dann ergänzen.** Eine Regel bleibt nur, wenn sie belegt hilft oder präventiv gegen seltene, teure Schäden schützt (Sicherheit).

## Automatisch (bei jedem Commit)
- Link- und Größenprüfung der Doku (`scripts/check_doc_refs.py`): Regel R1 in [HARNESS-REGELN.md](HARNESS-REGELN.md).
- `.claude/hooks/guard.py` schreibt jede Blockade nach `.claude/hook-log.jsonl` (nicht im Repo). Das ist der Beleg, welche Regel greift.

## Checkliste pro Meilenstein (ca. 15 Minuten, Hauptagent mit dem Nutzer)
1. **Hook-Log auswerten:** Welche Regel-IDs aus [HARNESS-REGELN.md](HARNESS-REGELN.md) haben wie oft gegriffen? Fehlalarme (legitime Aktion blockiert)? → Regel bzw. Test schärfen.
2. **Nie gegriffen?** Regel prüfen: präventive Sicherheitsregel → bleibt. Sonst: Ist der Anlass noch aktuell? Wenn nicht → streichen (Protokoll-Eintrag mit Grund).
3. **Nur Text, aber erzwingbar?** Für jede Regel in `CLAUDE.md`, `~/.claude/CLAUDE.md`, den Agent-Dateien (Kopie in `.claude/agents/`) und `.claude/rules/` fragen: Hook, pre-commit, Linter, CI oder Skript möglich? Dann umsetzen und den Text auf einen Verweis kürzen.
4. **Nur an einer Stelle?** Dieselbe Regel darf nicht in mehreren Dateien ausführlich stehen (Drift). Eine Quelle, sonst Verweise.
5. **Aktuell?** Modelle, Versionen, Pfade, Branch, Status und „Als Nächstes“ in `CLAUDE.md`; `autoMode.environment` in `~/.claude/settings.json`; Modelle in den Agent-Dateien (Kopie in `.claude/agents/`).
6. **Pipeline-Nutzen:** Hat der `verifier` echte Fehler gefunden? Wie viele Übergaben zwischen Agenten waren nötig? Lohnt sich der Aufwand? (Ergebnis ins Protokoll.)
7. **Ergebnis** als kurzen Eintrag „Harness-Pflege Mx“ in [PROTOKOLL.md](PROTOKOLL.md).

## Regeln für neue Regeln
- Jede neue Regel bekommt eine ID in [HARNESS-REGELN.md](HARNESS-REGELN.md) mit **Anlass** (Vorfall, Vorgabe des Nutzers oder präventiv) und, wenn möglich, einem Mechanismus.
- Bei Harness-Änderungen am Click Agent selbst: messen statt annehmen. Gleiche Aufgaben, gleiches Modell, gleiche Startumgebung, mehrere Läufe mit und ohne Änderung; auch Aufgaben prüfen, für die die Regel nicht gedacht war.
