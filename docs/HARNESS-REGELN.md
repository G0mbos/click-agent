# Harness-Regeln: was technisch erzwungen wird

> Stand: 2026-12-08 · Grundsatz: **erzwingen statt beschreiben**.
> Jede Regel hat eine ID, einen Anlass und einen Mechanismus. Blockaden landen in `.claude/hook-log.jsonl` (nicht im Repo) und sind der Beleg, ob eine Regel greift (siehe [HARNESS-PFLEGE.md](HARNESS-PFLEGE.md)).
> Grundlage: Claude-Code-Doku zu Hooks, Subagents und Memory (abgerufen 2026-12-03), Recherche im Protokoll.

## Übersicht

| ID | Regel | Mechanismus | Anlass |
|---|---|---|---|
| G1 | Kein Commit bzw. Push, während `main` ausgecheckt ist; kein Push nach `main` | Claude-Hook `guard.py` + pre-commit `no-commit-to-branch` | Lokale Sperre vor dem Push; serverseitig zusätzlich Branch-Schutz für `main` (seit 2026-12-08) |
| G2 | Hooks nicht umgehen (`--no-verify`, `commit -n`, `SKIP=`, `core.hooksPath`) | Claude-Hook `guard.py` | Regel in der Definition des `verifier` |
| G3 | Kein Force-Push, kein `reset --hard`, kein `clean -f` | Claude-Hook `guard.py` | Datenverlust |
| G4 | Unprüfbare Shell-Befehle (zu tief verschachtelt, kodiert) | Claude-Hook `guard.py` | Befund des `verifier`, 2026-12-03 |
| T1 | Der `developer` ändert keine Dateien in `tests/` | Claude-Hook `guard.py` (Edit/Write) + `scripts/check_tests_unchanged.py` beim `verifier` | Test-first-Ablauf (siehe [TEST-STRATEGIE.md](TEST-STRATEGIE.md)) |
| D1 | Der Hauptagent schreibt keinen Code (`src/`, `tests/`, `scripts/`, `.claude/hooks/`) | Claude-Hook `guard.py` | Delegation an Subagents (Rollenteilung) |
| D2 | Code nur durch die zuständigen Subagents | Claude-Hook `guard.py` | wie D1 |
| C1 | Änderungen an Guard- und CI-Konfiguration nur mit Bestätigung des Nutzers | Claude-Hook `guard.py` (`ask`) | Schutz vor dem Aushebeln der eigenen Regeln |
| Q1 | Keine Typfehler, Lint sauber, Tests grün | pre-commit (ruff, mypy beim Commit; pytest beim Push) + CI-Job „Checks“ | Keine Typfehler (siehe [TEST-STRATEGIE.md](TEST-STRATEGIE.md)) |
| Q2 | Keine Secrets | gitleaks in pre-commit und CI | Security-Guide |
| M1 | `mutmut print-time-estimates` nicht ausführen (leert in mutmut 3.10.0 die Zuordnung Test → Funktion in `mutants/mutmut-stats.json`, danach gilt jeder Mutant als „no tests“) | Claude-Hook `guard.py` | Befund des `researcher`, 2026-12-06 (`docs/PROTOKOLL.md`) |
| K1 | Bei jedem Compact entsteht automatisch eine Übergabedatei in `.claude/handoffs/` | Claude-Hook `.claude/hooks/compact_handoff.py` (PreCompact, PostCompact, SessionStart `compact`) + `.claude/settings.json` | Nach dem Auto-Compact ging der Arbeitsstand verloren; der Agent sieht den Kontextfüllstand nicht und bemerkt den Compact erst danach (2026-12-13) |
| R1 | Verweise in `CLAUDE.md`, `docs/` und `.claude/rules/` zeigen auf existierende Dateien; `CLAUDE.md` ≤ 200 Zeilen | `scripts/check_doc_refs.py` in pre-commit | Falsche oder fehlende Dateien kosten Tokens; Claude-Doku: „target under 200 lines“ |
| D3 | Versionierte Doku (`docs/**`, `CLAUDE.md`, `README.md`) schreibt nur der Subagent `doku`, ohne Bestätigung im Dialog (seit 2026-12-21) | Claude-Hook `guard.py` (Edit/Write) | Doku enthielt Motivation, Meinungen und Fragen an Claude statt Entscheidungswegen (2026-12-08) |
| R2 | Protokoll im festen Format (nur Felder Problem, Ansätze, Gewählt, Verworfen, Ergebnis; Problem keine Frage); keine Herkunftsformeln (Liste in der Spezifikation von `check_doku.py`) in der Doku | `scripts/check_doku.py` in pre-commit | wie D3 |

Nicht erzwingbar und deshalb weiter als Text: Inhalt der Doku (was ein Entscheidungsweg ist; Form und Schreibrecht erzwingen D3 und R2), Lernmodus, Kostenregel für Pushes (teilweise: Push nur über den `verifier`).

## Spezifikation `.claude/hooks/guard.py`

Ein Skript für alle Claude-Code-Hooks vom Typ `PreToolUse`, registriert in `.claude/settings.json` mit dem Matcher `Bash|PowerShell|Edit|Write|NotebookEdit`, `onFailure: "block"`. Nur Python-Standardbibliothek.

### Schnittstelle
- `decide(payload: Mapping[str, object], *, project_dir: Path, current_branch: str | None) -> Decision`: reine Funktion ohne Seiteneffekte.
- `Decision`: unveränderlicher Datentyp mit `action: Literal["allow", "deny", "ask"]`, `rule: str | None` (Regel-ID, z. B. `"G1"`), `reason: str` (deutsch, für Claude verständlich, nennt die Regel und was stattdessen zu tun ist).
- `main() -> int`:
  1. liest JSON von stdin,
  2. bestimmt das Projektverzeichnis (`CLAUDE_PROJECT_DIR`, sonst `cwd` aus dem Payload) und den aktuellen Branch (`git rev-parse --abbrev-ref HEAD`, nur bei Shell-Befehlen mit `git`),
  3. ruft `decide` auf,
  4. gibt bei `deny`/`ask` aus: `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": ..., "permissionDecisionReason": ...}}`, Exit 0; bei `allow` keine Ausgabe, Exit 0,
  5. schreibt jedes `deny`/`ask` als eine JSON-Zeile nach `<project>/.claude/hook-log.jsonl` (Zeitstempel, Regel, `agent_type`, `tool_name`, gekürzter Befehl bzw. Pfad),
  6. **fail closed:** ungültiges JSON, fehlende Pflichtfelder oder jede Exception → Meldung auf stderr, Exit 2.

### Start fail closed
- Mindestversion Claude Code v2.1.295 für `onFailure: "block"`. Laut offizieller Doku (https://code.claude.com/docs/en/hooks): „a failure does what exit code 2 does“, also bei Startfehler, Exit-Code ungleich 0 und ungleich 2 sowie bei Timeout.
- Python ≥ 3.12 wird beim Start geprüft (`python_too_old`, `MIN_PYTHON`); ein zu altes Python oder ein `ImportError` (z. B. fehlendes Nachbarmodul) → Meldung auf stderr, Exit 2.
- Grund: Befund des Security Gates auf PR #4, 2026-12-07 (Hook-Start fail open).

### Eingabe (laut Claude-Code-Doku)
- `tool_name`: `Bash`, `PowerShell`, `Edit`, `Write`, `NotebookEdit`.
- `tool_input.command` bei Shell-Tools; `tool_input.file_path` (absolut, unter Windows mit Backslashes) bei Edit/Write; bei NotebookEdit `file_path` oder `notebook_path`.
- `agent_type`: Name des Subagents (z. B. `"developer"`). **Fehlt oder ist leer beim Hauptagenten.**

### Regeln für Shell-Befehle (Bash und PowerShell, gelten für alle Agenten)
Ein Befehl kann aus mehreren Teilen bestehen (`&&`, `||`, `;`, `|`, Zeilenumbruch). Jeder Teil, der `git` aufruft (auch `git -C <pfad> …`), wird geprüft. Optionen zählen nur als **ganze Tokens**; Text in Anführungszeichen (z. B. eine Commit-Nachricht, die `--no-verify` erwähnt) löst keine Regel aus.
- **G1:** `git commit` oder `git push`, während `current_branch` `main` oder `master` ist → deny. `git push` mit Ziel `main`/`master` (z. B. `origin main`, `HEAD:main`, `feat:main`, `refs/heads/main`) → deny, egal auf welchem Branch.
- **G2:** `--no-verify` bei `commit` oder `push`; `-n` bzw. eine Optionsgruppe mit `n` (z. B. `-nm`) bei `git commit` → deny. `git commit`, wenn im selben Befehl eine Umgebungsvariable `SKIP` gesetzt wird (`SKIP=… git commit`, `$env:SKIP=…`) → deny. `git config … core.hooksPath` und `git -c core.hooksPath=…` → deny.
- **G3:** `git push` mit `--force`, `-f`, `--force-with-lease` oder einem Refspec mit führendem `+` → deny. `git reset --hard` → deny. `git clean` mit `-f` (auch in Gruppen wie `-fd`, `-xdf`) → deny.
- **M1 (2026-12-06):** Ein Befehlsteil, der mutmut mit dem Unterbefehl `print-time-estimates` aufruft → deny. Formen: `mutmut print-time-estimates`, `uv run mutmut print-time-estimates`, `python -m mutmut print-time-estimates`, `uv run python -m mutmut …`, auch mit Pfad (`.venv/Scripts/mutmut.exe`) und in verschachtelten Shells. Gilt nur für ganze Tokens; `mutmut run`, `mutmut results`, `mutmut show …`, `mutmut tests-for-mutant …` und Text in Anführungszeichen (z. B. `echo "mutmut print-time-estimates"`, Commit-Nachricht) → allow. Begründung in der Meldung: Fehler in mutmut 3.10.0 löscht die Test-Zuordnung; Abhilfe `mutants/` löschen und neu laufen lassen. Regel entfällt, sobald mutmut den Fehler behebt.
  - Festlegungen M1 (2026-12-06, vom Nutzer bestätigt): Optionen von `uv` (z. B. `uv run --frozen`) und `python` (z. B. `-X utf8`) vor `mutmut` werden übersprungen → deny. Interpreter `python`, `python3`, `py`, `python.exe` (mit oder ohne Pfad) zählen. PowerShell-Aufrufoperator `& .venv\Scripts\mutmut.exe print-time-estimates` → deny. Programmname (`mutmut`, `mutmut.exe`, Interpreter) ohne Beachtung der Groß-/Kleinschreibung, Unterbefehl `print-time-estimates` exakt. Nur der erste Unterbefehl zählt: `mutmut show print-time-estimates` → allow. Die Meldung enthält „M1“ und nennt `mutants/` als Abhilfe.
- Alles andere → allow. Insbesondere erlaubt: `git status`, `git log -n 5`, `git diff`, `git commit -m "…"` auf einem Feature-Branch, `git push origin feat/m1-basis`, `git push -u origin feat/x`, Befehle ohne `git`.

### Regeln für Dateizugriffe (Edit, Write, NotebookEdit)
Pfade werden normalisiert (Backslash → Slash, unter Windows ohne Beachtung der Groß-/Kleinschreibung) und relativ zu `project_dir` bewertet. Pfade außerhalb des Projekts → allow.

| Bereich (relativ zum Projekt) | erlaubt für `agent_type` | sonst |
|---|---|---|
| `tests/**` | `test-writer` | `developer` → deny **T1**; Hauptagent → deny **D1**; andere → deny **D2** |
| `src/**` | `developer`, `test-writer` | Hauptagent → deny **D1**; andere → deny **D2** |
| `scripts/**`, `.claude/hooks/**` (die Guards selbst) | `developer`, `test-writer` → **ask** (**C1**) | Hauptagent → deny **D1**; andere → deny **D2** |
| `.claude/settings.json`, `.claude/settings.local.json`, `.claude/agents/**`, `.claude/rules/**`, `.pre-commit-config.yaml`, `.github/workflows/**` | – | alle → **ask** (**C1**), der Nutzer bestätigt |
| `docs/**`, `CLAUDE.md`, `README.md` (versionierte Doku) | `doku` (allow) | Hauptagent und alle anderen Subagents → deny **D3** |
| alles andere (z. B. `CLAUDE.local.md`, `.claude/handoffs/`, `pyproject.toml`) | alle | – |

Begründungstexte nennen das Ziel, z. B. D1: „Code schreibt der `developer` (Tests: `test-writer`). Bitte delegieren.“

### Festlegungen (2026-12-03, nach den Rückfragen des `test-writer`)
- Pfade: `..` wird aufgelöst (`docs\..\tests\x.py` zählt als `tests/`). Relative `file_path`-Werte werden relativ zu `cwd` aus dem Payload aufgelöst (fehlt es: `project_dir`).
- `git commit` bzw. `git push`, wenn `current_branch` unbekannt ist (`None`, z. B. weil `git` fehlschlägt) → deny **G1** (fail closed).
- `export SKIP=… && git commit` zählt als „SKIP im selben Befehl“ → **G2**. Git-Konfigurationsschlüssel ohne Beachtung der Groß-/Kleinschreibung (`core.hookspath`) → **G2**.
- `--force-with-lease=<ref>` → **G3** wie `--force-with-lease`.
- Unbekannter `tool_name` (z. B. `Read`) → allow (der Matcher liefert ihn nicht; lesende Tools sind nicht Gegenstand der Regeln).
- Fail closed heißt: eigene Meldung auf stderr, kein Python-Traceback, Exit 2.
- Der Log-Eintrag enthält mindestens die Schlüssel `time`, `rule`, `action`, `agent_type`, `tool_name`, `target`.

### Bekannte Grenzen
- **M1 (2026-12-06):** `uv run` erkennt Optionen nur am `-`-Präfix; eine Option mit getrenntem Wert (`uv run --with pkg mutmut print-time-estimates`) wird nicht erkannt (allow). Optionen vor dem mutmut-Unterbefehl (`mutmut --opt print-time-estimates`) zählen als Unterbefehl (allow). Bewusst hingenommen: Die Regel schützt vor Versehen, nicht vor Absicht; Folgeschaden ist behebbar (`mutants/` löschen).
- Git-Aliase (`git ci`, `git -c alias.x=…`) werden nicht aufgelöst.
- Absichtliche Verschleierung (`g""it`, `git\ commit`, Variablen wie `$g commit`) wird nicht erkannt. Dagegen stehen pre-commit und CI.
- Nach Runde 2 (Commit 8357696, Gegenprobe des `verifier`) noch offen, Kandidaten für eine spätere Runde:
  - `timeout 5 git …`, Backticks, Gruppen `{ …; }`, Funktionsdefinitionen,
  - `bash -c "$(…)"`, `source`/`.` mit Skriptdatei, PowerShell `Start-Process git -ArgumentList …`,
  - einige ungedeckte Zweige in `shell_parser.py` und `shell_analysis.py`.

### Runde 2 (2026-12-03, Befunde des `verifier` zu Commit 0b5df32)
- **Verschachtelte Shells werden rekursiv geprüft**, mit allen Regeln:
  - `bash`, `sh`, `zsh`, `dash`, `pwsh`, `powershell` (auch mit `.exe` und Pfad) mit `-c`, `-Command` bzw. `-command`: Das folgende Argument wird als eigener Befehl geprüft.
  - `cmd` bzw. `cmd.exe` mit `/c` oder `/k`: Der Rest der Zeile wird als Befehl geprüft.
  - `eval`, `Invoke-Expression` und `iex`: Die Argumente werden als Befehl geprüft.
  - `xargs [Optionen] git …`, `exec git …`, `command git …`: Der Rest wird als Befehl geprüft (Argumente von stdin sind unbekannt, das Sichtbare zählt).
  - Bash-Heredoc oder PowerShell-Here-String, das in eine Shell geht (z. B. `bash <<EOF … EOF`): Der Inhalt wird als Befehl geprüft.
- **G4 (neu), unprüfbarer Befehl → deny:**
  - Verschachtelung tiefer als 3 Ebenen,
  - `powershell`/`pwsh` mit `-EncodedCommand` bzw. `-enc`/`-e`.
- **Abkürzungen:** Git akzeptiert eindeutige Präfixe langer Optionen. Eine lange Option, die ein Präfix (mindestens ein Zeichen nach `--`) einer verbotenen Option ist, zählt wie diese:
  - `--ha` → `--hard` (G3), `--f`/`--for` → `--force` (G3), `--force-w` → `--force-with-lease` (G3), `--no-v` → `--no-verify` (G2).
  - Erlaubt bleiben z. B. `--follow-tags` und `--no-edit` (kein Präfix einer verbotenen Option).
- **Angehängte Werte:** `-ccore.hooksPath=…` (ohne Leerzeichen) → G2.
- **cmd-Syntax:** `set SKIP=…` bzw. `set "SKIP=…"` vor bzw. mit `git commit` im selben Befehl → G2.
- **Festlegungen zu Runde 2** (nach den Rückfragen des `test-writer`):
  - G4 gilt **auch ohne** sichtbares `git`, denn ein kodierter Befehl verbirgt es. Die Abkürzung „ohne `git` immer erlaubt“ gilt deshalb nur, wenn keine Shell-Hülle und keine Kodierung vorkommt.
  - Tiefe: 1 Hülle = 1 Ebene. Bis 3 Ebenen wird geprüft, ab der 4. Ebene → G4.
  - Kodiert: PowerShell-Parameter ohne Beachtung der Groß-/Kleinschreibung. `-e`, `-ec`, `-en`, `-enc` … bis `-encodedcommand` (also `-ec` und jedes Präfix von `-encodedcommand`) → G4. `-ExecutionPolicy`, `-File`, `-NoProfile` bleiben erlaubt.
  - `eval`, `exec`, `command`, `iex`, `Invoke-Expression` gelten in beiden Shell-Tools.
  - Ein Here-String oder Heredoc, der per Pipe in eine Shell geht (`@'…'@ | pwsh -Command -`, `… | bash`, `… | iex`), wird als Befehl geprüft. Andere Eingaben, die per Pipe in eine Shell gehen (z. B. `curl … | bash`, `Get-Content x | iex`), sind unprüfbar → G4.
  - Unbalancierte Anführungszeichen außerhalb eines Heredocs bzw. Here-Strings → deny G4 (statt Exception).
- **Kein Fehlalarm bei Daten:** Der Inhalt eines Heredocs (`<<EOF`, `<<'EOF'`, `<<-EOF`) oder Here-Strings (`@' … '@`, `@" … "@`), der **nicht** in eine Shell geht (z. B. `cat > datei <<'EOF'`, `python - <<'EOF'`), wird nicht als Befehl geprüft. Auch unbalancierte Anführungszeichen darin führen nicht zur Blockade.
- Shell-Befehle, die Dateien in `tests/` schreiben (z. B. `sed -i`, Umleitung `>`), erkennt der Hook nicht zuverlässig. Dafür prüft `scripts/check_tests_unchanged.py` beim `verifier` das Ergebnis.
- Der Hook schützt vor Versehen, nicht vor einem absichtlichen Angreifer mit Shell-Zugriff.

## Spezifikation `scripts/check_tests_unchanged.py`
- Aufruf: `uv run python scripts/check_tests_unchanged.py --base <commit>` (der Commit mit den Tests vom `test-writer`).
- Vergleicht Arbeitsverzeichnis und Index mit `<commit>` für alles unter `tests/`.
- **Fehler (Exit 1)**, wenn eine Datei, die es in `<commit>` gab, geändert, gelöscht oder umbenannt wurde. Ausgabe: Liste der betroffenen Dateien mit Art der Änderung.
- **Erlaubt (Exit 0):** neue Dateien (eigene Hilfstests des `developer`), keine Änderungen.
- Ungültiger Commit oder kein Git-Repo → Exit 2 mit Meldung.
- Ausgabe je Datei: Art der Änderung als Git-Buchstabe (`M`, `D`, `R`) und Pfad relativ zur Wurzel mit `/`. Was Git als Änderung meldet (auch eine Modus-Änderung), zählt; Zeilenenden normalisiert `.gitattributes`.

## Spezifikation `scripts/check_doc_refs.py`
- Aufruf ohne Argumente aus dem Projektwurzelverzeichnis (pre-commit, `pass_filenames: false`).
- Prüft `CLAUDE.md`, alle `docs/**/*.md` und `.claude/rules/**/*.md`:
  - Jeder lokale Markdown-Link `[text](ziel)` (ohne `http(s):`, `mailto:` und reine `#anker`; ein `#anker` am Ende wird abgeschnitten) zeigt, relativ zur Datei, auf eine existierende Datei oder einen Ordner.
  - Jeder `@pfad`-Import außerhalb von Code-Spans und Code-Blöcken zeigt, relativ zur Datei, auf eine existierende Datei. `@` in E-Mail-Adressen oder `@name` ohne Pfad (ohne `/` und ohne Dateiendung) zählt nicht als Import.
  - `CLAUDE.md` hat höchstens 200 Zeilen.
  - Fehlt `CLAUDE.md`, ist das ein Fehler.
  - Links und `@` in Code-Spans und Code-Blöcken werden ignoriert. Bilder `![alt](ziel)` werden wie Links geprüft. Ein Titel (`[a](ziel "Titel")`) wird abgetrennt, `%20` usw. werden dekodiert.
- Aufruf: `--root <pfad>`, ohne Argument das aktuelle Verzeichnis.
- Exit 1 mit Liste aller Fehler (`datei:zeile: meldung`, Datei relativ zur Wurzel, mit `/`), sonst Exit 0.

### D3 (2026-12-08): Doku nur durch `doku`
- Gilt für Edit, Write und NotebookEdit auf `docs/**` (alle Dateitypen, auch `ARBEITSWEISE.html`), `CLAUDE.md` und `README.md` im Projektwurzelverzeichnis. Normalisierung wie bei den übrigen Dateiregeln (Backslash, `..`, unter Windows ohne Beachtung der Groß-/Kleinschreibung, relative Pfade über `cwd`).
- `agent_type == "doku"` → **allow** (kein ask). Hauptagent (leer/fehlend) und jeder andere Subagent → deny **D3** wie bisher; diese Meldung enthält „D3“ und „an `doku` delegieren“.
- Nicht betroffen (allow wie bisher): `CLAUDE.local.md`, `docs`-ähnliche Namen außerhalb des Ordners (z. B. `docsx/a.md`, `src/docs/a.md` folgt der Regel für `src/`), `CLAUDE.md` bzw. `README.md` in Unterordnern (z. B. `sandbox/README.md`), Pfade außerhalb des Projekts.
- Vorrang: Die Regeln für geschützte Konfiguration (C1), `tests/`, `src/` und Guard-Code bleiben unverändert.
- Grenze: Schreiben per Shell (`sed -i`, `>`) erkennt der Hook nicht; dagegen steht R2 beim Commit.
- Geändert 2026-12-21: ask → allow, Grund: autonomes Arbeiten; der Inhalt bleibt durch R2 und die Rolle `doku` begrenzt.

## Spezifikation `scripts/check_doku.py` (R2, 2026-12-08)
- Aufruf ohne Argumente aus dem Projektwurzelverzeichnis (pre-commit, `pass_filenames: false`), optional `--root <pfad>`. Exit 1 mit Liste aller Fehler (`datei:zeile: meldung`, Datei relativ zur Wurzel, mit `/`), sonst Exit 0. Fehlt `docs/PROTOKOLL.md`, ist das ein Fehler.
- **Protokoll (`docs/PROTOKOLL.md`):**
  - Alles vor der ersten Zeile, die mit `## ` beginnt, ist der Kopf und wird nur auf Herkunftsformeln geprüft. Code-Blöcke (```` ``` ````) werden überall ignoriert.
  - Jede Überschrift der Ebene 2 hat die Form `## JJJJ-MM-TT – Titel` (Gedankenstrich U+2013, gültiges Datum, Titel nicht leer). Überschriften der Ebene 3 und tiefer innerhalb eines Eintrags sind verboten.
  - Ein Feld ist eine Zeile, die (ohne Einrückung, ohne Listenzeichen) mit `**Name:**` beginnt. Erlaubte Namen, genau so geschrieben: `Problem`, `Ansätze`, `Gewählt`, `Verworfen`, `Ergebnis`. Jeder andere Name ist ein Fehler, auch Varianten wie `Gewählt (Nutzer)`, `Erkenntnis`, `Offen`, `Nächster Schritt`, `Folge`. Fettdruck in Listenpunkten (`- **mutmut:**`) und mitten im Text ist kein Feld.
  - Jeder Eintrag hat genau ein `**Problem:**` und genau ein `**Gewählt:**`; `Ansätze`, `Verworfen`, `Ergebnis` höchstens einmal.
  - Der Text des Feldes `Problem` (von der Feldzeile bis vor das nächste Feld, die nächste Überschrift oder die nächste Leerzeile) endet nach Entfernen von Leerraum nicht mit `?`.
- **Herkunftsformeln** in `CLAUDE.md`, `README.md` und `docs/**/*.md` (außerhalb von Code-Blöcken und Code-Spans), ohne Beachtung der Groß-/Kleinschreibung:
  - `(Entscheidung|Entscheidungen|Vorgabe|Wunsch|Angabe|Wahl|Idee) des Nutzers`,
  - `Vorgabe Nutzer`, `(Nutzer` (öffnende Klammer direkt vor „Nutzer“),
  - `Nutzer will`, `Nutzer wollte`, `Nutzer möchte`, `Nutzer wünscht`.
  - Das Wort „Nutzer“ allein ist erlaubt (es bezeichnet auch den Menschen bei Rückfragen des Click Agents).
- **Festlegungen (2026-12-08, nach den Rückfragen des `test-writer`):**
  - Zeilennummern: fehlendes Pflichtfeld → Zeile der Überschrift; doppeltes Feld → Zeile des zweiten Vorkommens; Problem mit `?` am Ende → Zeile des Feldes `Problem`.
  - Überschrift: genau ein Leerzeichen vor und nach dem Gedankenstrich U+2013; Geviertstrich `—` oder Bindestrich ist ein Fehler.
  - Keine Felder sind Zeilen, die mit `-`, `*`, `1.` (Aufzählung) oder `>` beginnen, sowie eingerückte Zeilen.
  - D3: Der Agentenname muss exakt `doku` sein (`Doku` → D3).
- Prüft nur Form und Formeln, nicht die Bedeutung. Für den Inhalt sorgt der Subagent `doku` (`.claude/agents/doku.md`).

## Spezifikation `.claude/hooks/compact_handoff.py` (K1, 2026-12-13)
- Aufruf: `python compact_handoff.py <modus>`, JSON auf stdin (Claude-Code-Hook-Format), nur Standardbibliothek.
- **`pre` (PreCompact):** gibt eine feste deutsche Gliederung für die Compact-Zusammenfassung auf stdout aus. Claude Code nutzt stdout als Anweisung für die Zusammenfassung (max. 10.000 Zeichen). Abschnitte: `Ziel des Nutzers`, `Aktueller Stand`, `Entscheidungen des Nutzers`, `Offene Fragen`, `Dateien und Commits`, `Fehler und Irrwege`, `Nächste Schritte`. Die Ausgabe erfolgt immer, auch bei ungültiger Eingabe.
- **`post` (PostCompact):** schreibt `.claude/handoffs/<JJJJ-MM-TT>-compact-<branch-slug>.md` mit Datum und Uhrzeit, Trigger, Session-ID, Branch, letztem Commit, `git status --short` und der Zusammenfassung (`compact_summary`) wörtlich.
  - Die Projektwurzel stammt aus dem Skriptpfad, nicht aus `cwd`.
  - Branch-Slug nur `[a-z0-9-]`, höchstens 60 Zeichen, sonst `unbekannt` (kein Pfadausbruch; die Session-ID steht nie im Dateinamen).
  - Nie überschreiben: bei vorhandenem Namen Zusatz `-2`, `-3` …, die Datei wird exklusiv angelegt.
  - Git-Fehler → `unbekannt`; Git läuft mit 5 s Timeout und ohne Shell.
- **`start` (SessionStart, matcher `compact`):** gibt den Hinweis auf die neueste Übergabe (jüngste Änderungszeit) dieser Session-ID aus. stdout landet im Kontext des Modells.
- **Reihenfolge nach Auto-Compact (2026-12-15):** `SessionStart` lief vor `PostCompact`, der Hinweis zeigte auf eine ältere Übergabe; Übergaben von Subagents tragen dieselbe Session-ID.
  - `pre` schreibt zusätzlich eine Markerdatei.
  - `start` wartet bis zu 10 s auf die zum Marker passende Übergabe.
  - Übergaben von Subagents bekommen eine Agent-Zeile und werden für den Hauptagenten nie gewählt.
  - Umsetzung test-first, umgesetzt (abc4239).
- **Fail open:** immer Exit 0, Fehler nur auf stderr. Der Hook blockiert einen Compact nie (kein Exit 2, kein `onFailure: block`), weil ein blockierter Auto-Compact den laufenden Request scheitern lassen kann.
- **Einstellung `idleCompaction: false`:** kein Compact unbemerkt in Pausen. Der Compact bei vollem Kontext bleibt aktiv; ein abgeschalteter Auto-Compact würde die Sitzung am Limit hart beenden.
- **Bekannte Grenzen:**
  - Hooks sehen den Kontextfüllstand nicht.
  - Die Qualität der Übergabe hängt von der Compact-Zusammenfassung ab.
  - Eine vom Modell selbst geschriebene Übergabe vor dem Compact (Warnung bei z. B. 80 % über die Statuszeile) ist zurückgestellt.
  - Kein Mutation Testing, weil mutmut nur `src/` abdeckt (gilt für alle Hooks).
  - Die Wirkung bei einem echten Compact ist nur manuell prüfbar.
- **Tests:** `tests/hooks/test_compact_handoff.py` (Unit, Property-based, Sicherheit, Subprozess-Integration, Vertrag für `settings.json`).
