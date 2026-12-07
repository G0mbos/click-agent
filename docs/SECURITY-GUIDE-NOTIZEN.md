# Notizen: „The enterprise guide to securing coding agents“

- **Quelle:** https://claude.com/de/resources/articles/enterprise-guide-to-securing-coding-agents
- **Datum:** 23.11.2026 · vollständig gelesen am 2026-12-01 · Seite auf Englisch
- **Zielgruppe:** Claude Team/Enterprise. Die Prinzipien gelten allgemein, auch auf AWS, Google Cloud und Azure.

## Kernidee
Die Sicherheit kommt aus **zwei Schichten, die sich gegenseitig absichern**:
1. **Urteils-Schicht** (funktioniert nur mit Wahrscheinlichkeit): Training des Modells, Injection-Probes auf Tool-Ergebnisse, Auto-Mode-Klassifikator.
2. **Feste Grenzen** (deterministisch): Permission-Regeln, Befehlsanalyse, Hooks, Sandbox, Egress-Allowlist.

Training macht schlechte Ergebnisse unwahrscheinlicher, **begrenzt aber nicht, wie schlimm sie werden können**. Das tun nur die festen Grenzen.

## Kapitel 1: Die Messlatte (6 Fragen an jeden Agenten)
| # | Frage | Gute Antwort | Schwache Antwort |
|---|---|---|---|
| 1 | Verweigert das Modell, wenn es soll? | Verweigerung im Training verankert, Raten veröffentlicht | „Der System-Prompt sagt, es soll ablehnen“ |
| 2 | Werden Aktionen **außerhalb** des Modells geprüft? | Statische Befehlsanalyse, separates Prüfmodell, Injection-Probes | „Das Modell ist sehr fähig“ |
| 3 | Begrenzt die **Umgebung** den Schaden? | Sandbox auf Kernel-Ebene mit fail closed oder eine VM pro Session, dazu Egress-Allowlist | „Es wurde angewiesen, im Ordner zu bleiben“ |
| 4 | Lässt sich die Policy **zentral sperren**? | Managed Settings mit Deny-Regeln, die nicht überschreibbar sind | Konfiguration pro Entwickler, „Ehrensystem“ |
| 5 | Ist der vom Agenten geschriebene Code sicher? | **Automatisches Security-Review**, ein Mensch gibt riskante Änderungen frei | „Es wurde trainiert, sicheren Code zu schreiben“ |
| 6 | Lässt sich ein Vorfall **rekonstruieren**? | Telemetrie-Export, Audit-API, bekannte Lücken benannt | „Logs auf Anfrage“ |

Anforderungen an den Anbieter: SSO/RBAC, kein Training auf Code oder Prompts, Verschlüsselung mit eigenen Schlüsseln, SOC 2 Type 2, ISO 27001.

## Kapitel 2: KI-spezifische Risiken (#chapter-2)
### 1. Geleakte Zugangsdaten und Rechte-Missbrauch
- **Keine dauerhaften Secrets** in der Umgebung des Agenten. Stattdessen schlüssellose Anmeldung (Workload Identity/OIDC) mit kurzlebigen Tokens pro Job. Muss ein Token sein, dann kurzlebig und eng begrenzt.
- **Hooks blockieren Commits mit Secrets. Secret Scanning beim Push.**
- „Least agency“: das Prinzip der minimalen Rechte, angewendet auf Agenten.
- **CI/CD: Der Agent bekommt eine eigene Identität**, die man begrenzen und widerrufen kann, ohne ein Entwicklerkonto anzufassen. Die GitHub Action von Claude Code läuft als eigene GitHub App.
- Agenten-Identitäten werden auditiert wie andere überprivilegierte Konten. Transkripte aufbewahren, OpenTelemetry exportieren.

### 2. Ungeprüfte Abhängigkeiten und Erweiterungen
- Agenten fügen Pakete in Minuten hinzu, auch ungeprüfte.
- **MCP-Server, Plugins, Skills, Subagent-Definitionen und die CLAUDE.md eines Repos sind Abhängigkeiten.** Ihre Anweisungen gelangen in den Kontext, bevor die eigentliche Arbeit beginnt.
- Gegenmaßnahmen: eine interne Registry mit geprüften Paketen, **Versionen pinnen**, automatische Upgrade-PRs (damit Sicherheitspatches schnell ankommen), Marketplace-Allowlist.

### 3. Datenabfluss
- Eine Domain-Allowlist unterscheidet nicht zwischen deinem Konto und dem eines Angreifers (github.com erlaubt auch den Push in ein Angreifer-Repo).
- DNS ist ein zweiter Kanal, denn Daten lassen sich in Hostnamen kodieren.
- Ein geleaktes Token funktioniert von überall, Egress-Filter sehen es nicht.
- Gegenmaßnahmen: die Allowlist pro Agent so eng wie möglich (bis auf Org- bzw. Pfad-Ebene), gefiltertes und geloggtes DNS, Cloud-Storage nach Rolle und IP beschränken, DLP.

### 4. Prompt Injection
- Platz 1 der OWASP Top 10 für LLM-Anwendungen seit 2023.
- **Einfallswege:** Issue- und PR-Kommentare, READMEs und Changelogs von Abhängigkeiten, abgerufene Webseiten, MCP-Tool-Antworten, Kommentare im Quellcode.
- Keine einzelne Kontrolle reicht, man braucht mehrere Hürden: Inhalte getrennt lesen, Injection-Probes, Training, Klassifikator, Sandbox mit maskierten Zugangsdaten.

## Kapitel 3: Die Urteils-Schicht
- Training: Claude bevorzugt vorsichtige, umkehrbare Aktionen und fragt nach, statt zu improvisieren. Anweisungen in abgerufenen Inhalten behandelt es nicht als Nutzeranweisungen.
  - Ohne Produktions-Schutzmaßnahmen verweigerte Claude 81–85 % bösartiger Anfragen und erledigte 98–100 % legitimer Dual-Use-Anfragen.
- **Indirekte Injection (Gray Swan, bis zu 15 Versuche):** Opus 5.5 lag bei 1,0 % Erfolgsrate für Angreifer, Fable 5.2 bei 4,1 % (jeweils ohne Probes).
- **Injection-Probes:** markieren verdächtige Anweisungen in Tool-Ergebnissen. Opus 5.5: von 54,6 % auf 11,1 % erfolgreiche Angriffe. Fable 5.2: von 89,8 % auf 28,2 %.
- **Auto-Mode-Klassifikator:** prüft Tool-Aufrufe gegen die Absicht des Nutzers. **Tool-Ergebnisse werden dabei entfernt**, damit eingeschleuster Text den Prüfer nicht manipulieren kann.
  - Studie (Juli 2026): 0 von 720 Injection-Versuchen gegen Claude Code im Auto-Mode waren erfolgreich.
  - Studie (August 2026): Menschen erkannten 13,6 % der gefährlichen Befehle, der Auto-Mode blockte 89 %.
  - **Headless (`claude -p`), Agent SDK und HIPAA laufen standardmäßig im manuellen Modus**, der Auto-Mode gilt nur für interaktive Sessions.
- **Menschliche Freigabe** ist nötig, wenn eine Aktion **irreversibel** ist **und** ein Fehler mehr kostet als die Prüfung jeder einzelnen Instanz. Beispiele: DB-Migrationen in Produktion, IAM-Änderungen, Infrastruktur-Definitionen.

## Kapitel 4: Feste Grenzen
- **Permission-Regeln:** Allow, Ask und Deny. Geprüft wird in der Reihenfolge Deny → Ask → Allow. Managed Deny-Regeln lassen sich nicht überschreiben. Keine breiten Allow-Regeln wie `Bash(python:*)`. Subagents erben Regeln und Modus.
- **Bash-Analyse:** `git status && curl angreifer.example` wird in Teile zerlegt, jeder Teil wird einzeln geprüft. Deny und Ask gelten in jedem Modus, auch in `bypassPermissions`.
- **Hooks:** `PreToolUse` kann blocken, erlauben, nachfragen oder (headless) die Entscheidung zurückstellen. `ConfigChange` erkennt, wenn Einstellungen gelockert werden. Ein Hook kann keine Deny-Regel aushebeln. `allowManagedHooksOnly`.
  - **Standardmäßig lässt ein fehlschlagender oder hängender Hook den Aufruf durch.** Für harte Regeln deshalb `onFailure: "block"` setzen (**fail closed**). Mindestversion Claude Code v2.1.295.
- **Sandbox:** Isolation auf OS-Ebene, Schreibzugriff nur im Projektordner, Netzwerk nur zu erlaubten Seiten. Strenger Modus plus `failIfUnavailable`. Läuft auf macOS, Linux und WSL2, **nicht unter nativem Windows**. Read-Deny-Regeln für Pfade mit Zugangsdaten, Credential Masking.
- **Cloud-Sessions:** eine eigene VM pro Aufgabe, GitHub-Zugangsdaten bleiben außerhalb der VM. Gut für unbeaufsichtigte Arbeit und nicht vertrauenswürdige Inhalte. Keys als „Network Secrets“, nicht als Umgebungsvariablen.

## Kapitel 5: Zentrale Policy (Einstellungen)
| Frage | Baseline | Gesperrt |
|---|---|---|
| Eingeschlossen? | `sandbox.enabled` | `failIfUnavailable`, `allowUnsandboxedCommands: false` |
| Wohin darf er sich verbinden? | `sandbox.network.allowedDomains` | `allowManagedDomainsOnly` (WebFetch separat per Regel begrenzen) |
| Was darf er lesen? | `permissions.deny` (Read) | `permissions.blockReadsOutsideWorkingDirectories`, `sandbox.filesystem.denyRead` |
| Welche Zugangsdaten? | Read-Deny auf Dateien mit Zugangsdaten, `sandbox.credentials` (Masking) | – |
| Welche MCP-Server? | `allowedMcpServers` | `allowManagedMcpServersOnly` |
| Was darf er ohne Nachfrage? | Managed Deny/Ask | `allowManagedPermissionRulesOnly`, `allowManagedHooksOnly`, `permissions.disableBypassPermissionsMode` |

- Quellen in Prioritätsreihenfolge: server-managed → MDM/OS → Managed-Settings-Datei → HKCU. **Standardmäßig gilt nur die höchste Quelle, die anderen werden stillschweigend ignoriert.** Mit `managedSourcesBehavior: "merge"` werden sie kombiniert. Mit `/status` prüfen.

## Kapitel 6: Einstieg (Pilot)
1. Repos nach Sensibilität einstufen.
2. Mit einem Repo der niedrigsten Stufe starten.
3. Eine Baseline ausrollen: Sandbox im strengen Modus, Deny auf Zugangsdaten, Masking, Egress-Allowlist, Auto-Mode, das Plugin `security-guidance` und Hooks für harte Regeln.
4. Aufzeichnung einschalten (OpenTelemetry sowie Sandbox- und Egress-Logs).
5. Zwei Wochen laufen lassen, ohne die Policy zu ändern.
6. Auswerten: Blockaden des Klassifikators und der Sandbox, abgewiesene Egress-Versuche. Lieber Allowlist-Einträge ergänzen als Deny-Regeln lockern.
7. Gegen die Fragen aus Kapitel 1 bewerten.

## Was das Kapitel über CI/CD sagt (und was nicht)
- Gesagt wird: Der Agent bekommt **in CI eine eigene, widerrufbare Identität** (Claude GitHub App), **Secret Scanning beim Push**, **Versionen pinnen** plus automatische Upgrade-PRs, und headless läuft standardmäßig im **manuellen Modus**.
- **Nicht** enthalten: ein konkretes Workflow-YAML. Die Umsetzung in unserem Repo leitet die Empfehlungen ab (siehe unten).

## Umsetzung in unserem Projekt
| Empfehlung | Umsetzung |
|---|---|
| Automatisches Security-Review, Mensch gibt Riskantes frei (Frage 5) | `pr-security-gate.yml`: Claude prüft PRs nach `main`, die das Label `security-review` tragen. Der Status-Check gibt den Merge frei oder lehnt ihn ab. |
| Secret Scanning beim Push | `gitleaks` bei jedem PR und bei jedem Push auf `main` (`secret-scan.yml`) |
| Least agency / eigene Identität in CI | Token nur mit `contents: read` und `pull-requests: write` (für den Kommentar). Nur PRs aus dem eigenen Repo, keine Forks. |
| Feste Grenzen statt Vertrauen ins Modell | Managed Settings im Runner: Deny für Bash, Write, Edit, NotebookEdit, WebFetch und WebSearch, `allowManagedPermissionRulesOnly`, `allowManagedHooksOnly`, `allowManagedMcpServersOnly`, Bypass gesperrt, `denyInsteadOfPrompting` |
| CLAUDE.md, Agents, Skills und MCP sind Abhängigkeiten | Diese Dateien werden vor dem Lauf aus dem Checkout **entfernt**, damit sich ein PR keine Rechte geben kann. Ihr Diff wird trotzdem geprüft (über die GitHub-API). |
| Prüfregeln nicht vom geprüften Code steuern lassen | `scan-instructions.txt` wird aus `main` geladen, nicht aus dem PR-Branch |
| Pinnen plus Upgrade-PRs | Alle Actions auf Commit-SHA gepinnt, `dependabot.yml` |
| Fail closed | Die Action selbst ist fail open (Fehler = 0 Befunde). Unser Entscheidungsschritt lehnt bei Fehler, fehlendem Ergebnis oder fehlendem Key ab. `run-every-commit: true`, damit jeder neue Stand geprüft wird. |
| Vorfall rekonstruieren | PR-Kommentar, Job-Zusammenfassung, Artefakt mit den Rohergebnissen |

**Bekannte Restrisiken:**
- Die Action installiert `@anthropic-ai/claude-code` **ungepinnt** per npm (nur durch einen Fork änderbar).
- Bei `pull_request` gilt der Workflow aus dem PR-Branch. Wer `.github/` ändert, kann das Gate verändern. Solche Änderungen werden als hochkritisch geprüft, technisch verhindern lässt sich das aber nur mit Branch Protection bzw. Rulesets. Die gibt es im privaten Repo erst mit **GitHub Pro**.
- Keine Egress-Allowlist auf dem Runner. Optional per `step-security/harden-runner`.
