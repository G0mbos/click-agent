# Teststrategie – Click Agent

> Stand: 2026-12-08 · Grundsatz: alle sinnvollen Testarten, **Tests vor dem Code**.

## Grundsatz: Test-first mit getrennten Rollen
Tests, die nach dem Code entstehen, prüfen oft nur, was der Code ohnehin tut. Deshalb:
1. Spezifikation und öffentliche Schnittstelle festlegen (Hauptagent bzw. Nutzer).
2. Der `test-writer` schreibt die Tests **ohne die Implementierung zu kennen** und belegt, dass sie aus dem richtigen Grund rot sind.
3. Die Tests werden als eigener Commit festgehalten (Nachricht beginnt mit `Tests:`), noch rot. Deshalb läuft pytest in pre-commit erst beim **Push** (`pre-push`), ruff und mypy schon beim Commit. Gepusht wird nur grün.
   - Weil mypy beim Commit läuft, braucht ein **neues Modul** einen **typisierten Platzhalter** im selben Commit: öffentliche Namen und Signaturen aus der Spezifikation, jedes Verhalten wirft `NotImplementedError` (Muster: `cdad7a5`). Den Platzhalter schreibt der `developer`. Die Tests sind dann rot mit `NotImplementedError` statt mit einem Importfehler.
4. Der `developer` macht sie grün und darf sie **nicht ändern**.
5. Der `verifier` prüft, dass die Testdateien unverändert sind, alle Tests grün sind und die Tests stark genug sind (Coverage, Mutation Testing).

## Testarten

| Art | Was wird geprüft (Beispiele im Click Agent) | Werkzeug | Wann läuft es |
|---|---|---|---|
| **Statisch** | Stil, Fehlerquellen, Typen | `ruff`, `mypy` (strict) | jeder Commit (pre-commit) |
| **Unit** | Aktions-Parser, Allowlist, Abbruchregeln, Schleifen-Erkennung, Kostenberechnung | `pytest` | jeder Commit |
| **Property-based** | Koordinaten-Umrechnung (Skalierung hin und zurück), Klicks immer im Bildschirm, Schwärzung entfernt jedes Muster | `hypothesis` | jeder Commit |
| **Contract** | Claude- und GUI-Owl-Adapter gegen das dokumentierte API-Format, mit aufgezeichneten Antworten, ohne API-Kosten | `pytest` + gemockter HTTP-Transport | jeder Commit |
| **Integration** | Schleife + Ausführungsschicht + Logging mit Fake-Modell (feste Aktionsfolge) | `pytest` | jeder Commit |
| **Golden / Replay** | Record & Replay (USP 1): aufgezeichneter Ablauf wird identisch abgespielt, Abweichung wird erkannt | `pytest` + gespeicherte Läufe | jeder Commit |
| **Sicherheit** | Prompt Injection (präparierte Testseiten), Zielabgleich, Bestätigung bei irreversiblen Aktionen, fail closed, keine Secrets oder Personendaten in Logs | `pytest`, präparierte HTML-Seiten | jeder Commit bzw. vor dem PR |
| **E2E** | kompletter Ablauf in der Docker-Sandbox, Erfolg über prüfbaren Endzustand | `pytest` mit Marker `e2e`, Docker | vor dem PR, kostet ggf. API-Kosten |
| **Mutation** | Sind die Tests stark genug? Überlebende Mutanten = Testlücke | `mutmut` | vor dem PR, auf geänderten Modulen |
| **Coverage** | Welche Zweige ungetestet sind (Hinweis, kein Selbstzweck) | `pytest-cov` (Branch-Coverage) | jeder Testlauf |
| **Messung / Benchmark** | die 6 Messwerte (Erfolgsquote, Genauigkeit, Zeit, Schritte, Recovery, Kosten), 10–20 Läufe | eigener Mess-Runner | Meilenstein 5 |

**Mutation Testing unter Windows (Entscheidung 2026-12-06):** mutmut läuft seit 3.9 nativ unter Windows (Prozess pro Mutant per `spawn`, langsamer als `fork`). Konfiguration in `pyproject.toml` (`[tool.mutmut]`): `only_mutate` umfasst `src/click_agent/{domain,core,record,deciders}/*`, `planfile.py`, `taskfile.py` und `ui/plan.py`. Getestet wird mit `tests/{core,domain,record,deciders}` und den Plan-Tests (`test_planfile.py`, `test_taskfile_plan.py`, `ui/test_ui_plan_decider.py`, `ui/test_plan.py`, `sandbox/test_plan_files.py`); Coverage pro Mutant aus. `also_copy = ["sandbox"]`, weil die Tests `sandbox/tasks` und `sandbox/plans` lesen. Maßgeblich ist die Konfiguration in `pyproject.toml` (dort erzwungen). Befehle: `uv run mutmut run --max-children 4` (ganz) bzw. `uv run mutmut run "click_agent.domain.task*"` (ein Modul). Bei gefiltertem Lauf (z. B. `uv run mutmut run "click_agent.planfile.*" --max-children 4`) zeigt die Fortschrittsanzeige die Gesamtzahl aller Mutanten des Projekts; gelaufen sind nur die gefilterten. Weiter: `uv run mutmut results`, `uv run mutmut show <name>`. Überlebende Mutanten: echte Lücke → `test-writer`; äquivalent → `# pragma: no mutate` mit Grund; unwichtig (Texte) → `do_not_mutate_patterns`. Ist es lokal zu langsam: manuell gestarteter Linux-Job in GitHub Actions (`workflow_dispatch`). Quelle: [RECHERCHE im PROTOKOLL 2026-12-06](PROTOKOLL.md).

**Achtung (2026-12-06):** `mutmut print-time-estimates` nicht benutzen: In mutmut 3.10.0 leert der Befehl die Zuordnung Test → Funktion in `mutants/mutmut-stats.json`, danach zählt jeder Mutant als „no tests“ (erzwungen: Regel M1 in `guard.py`). Ist es passiert: `mutants/` löschen und `mutmut run` neu starten. Tests bauen Domänenobjekte nicht auf Modulebene, sondern in Fixtures bzw. Funktionen; sonst scheitert ein Mutant schon beim Laden der Tests und mutmut meldet ihn als „suspicious“ (Exit 35) statt als getötet.

Nicht vorgesehen (mit Grund): visuelle Regressionstests der Demo-Oberfläche (sie ist ein Hilfsmittel, geprüft werden Verhalten und Schnittstellen, nicht Pixel), Lasttests (ein Agent pro Sandbox).

## Keine Typfehler
Python prüft Type Hints zur Laufzeit nicht. Deshalb zwei Ebenen:
1. **Statisch:** `mypy --strict` über das ganze Paket, inklusive Tests. Läuft im pre-commit-Hook, in CI und beim `verifier`. Ein einziger Typfehler blockiert Commit bzw. Merge.
2. **Zur Laufzeit an den Grenzen:** Alles, was von außen kommt (Modell-Antworten, `.env`-Konfiguration, gespeicherte Abläufe), wird mit **Pydantic** validiert, bevor es weiterverarbeitet wird. Ungültige Modell-Aktionen werden abgelehnt, nicht ausgeführt.

Ausnahmen (`# type: ignore`, `Any`, `cast`) nur mit konkretem Fehlercode und Begründung, z. B. `# type: ignore[import-untyped]  # pyautogui hat keine Stubs`.

**Umgesetzt in Meilenstein 1** (Recherche vom 2026-12-03):
- `uv add --dev mypy types-PyAutoGUI` (weitere Stubs nach Bedarf).
- `pyproject.toml`:
  - `[tool.mypy]` mit `strict = true`, `plugins = ["pydantic.mypy"]` und `python_version = "3.12"`,
  - `[tool.pydantic-mypy]` mit `init_typed`, `init_forbid_extra` und `warn_required_dynamic_aliases` (alle `true`).
- pre-commit als **lokaler Hook** (`entry: uv run mypy`, `pass_filenames: false`) statt `mirrors-mypy`. Grund: `mirrors-mypy` läuft ohne die Projekt-Abhängigkeiten und setzt still `--ignore-missing-imports`.
- CI-Job „Typecheck“: `uv sync --locked`, danach `uv run mypy src tests`. Er ist kostenlos, weil er kein API aufruft.
- mypy und pydantic sind in `uv.lock` gepinnt und werden **gemeinsam** aktualisiert, weil das Plugin an internen mypy-APIs hängt.
- Fehlende Typinfos nur pro Modul über `[[tool.mypy.overrides]]` mit Begründung freigeben, nie global.
- Zusätzlich ruff-Regel `ANN` (fehlende Annotationen).

## Regeln
- Tests prüfen beobachtbares Verhalten über öffentliche Schnittstellen, keine Interna.
- Kein echter API-Aufruf in Unit-, Contract- oder Integrationstests. Echte Aufrufe nur in E2E, per Marker getrennt.
- Jeder Bugfix beginnt mit einem Regressionstest, der den Fehler reproduziert.
- Ein Test wird nur geändert, wenn sich die Spezifikation ändert, und dann bewusst in einem eigenen Commit.
