# Recherche: Computer Use – Probleme und Lösungsansätze

**Stand:** 2026-11-27

## Quelle: Anthropic, „Developing a computer use model"
- URL: https://www.anthropic.com/news/developing-computer-use
- **Veröffentlicht am 22.10.2024** (nicht am 28.08.2025: Dieses Datum gehört zu einem verlinkten Artikel über die Datenschutzrichtlinie).
- Thema: Claude 3.5 Sonnet, damals Public Beta, 14,9 % auf OSWorld (Menschen: 70–75 %).

### Im Artikel genannte Probleme
| # | Problem | Zitat / Inhalt |
|---|---|---|
| 1 | **Verpasste Notifications** | Wegen der „Daumenkino“-Sicht (einzelne Screenshots statt Video) können kurze Aktionen oder Benachrichtigungen übersehen werden. |
| 2 | Ziehen, Zoomen u. Ä. | Damals noch nicht möglich. |
| 3 | Langsam und fehleranfällig | „slow and often error-prone“ |
| 4 | Mauspositionen | Ohne Pixel-Zählen fällt dem Modell das Klicken schwer. |
| 5 | Versehentliche Aktionen | In der Demo wurde eine Bildschirmaufnahme gestoppt, das Material ging verloren. |
| 6 | Ablenkung | Der Agent schaute sich plötzlich Yellowstone-Fotos an, statt die Aufgabe zu erledigen. |
| 7 | Prompt Injection | Bildschirminhalte können Anweisungen enthalten, die das Modell vom Ziel abbringen. |
| 8 | Missbrauch | Absichtlicher Missbrauch, z. B. rund um Wahlen. |

## Updates seit 2024 (Stand Nov. 2026)
Ja, es gibt viele. Größtenteils stammen die Angaben aus Sekundärquellen; offizielle Quelle ist die Doku.

- **Offizielle Doku:** https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool
  - Aktuelle Version `computer_toolset_20260801`, laut Suchergebnis **ohne Beta-Header**.
  - Aktionen: Screenshot, **Zoom**, Klicks, **Drag**, Mausbewegung, Scrollen, Tippen, Tasten, Tasten halten, **Warten**. Problem 2 ist damit gelöst.
  - Die SDKs (Python/TS) bringen Klassen mit, um einen eigenen Desktop anzubinden, und ein Muster, um sensible Aktionen vorher bestätigen zu lassen.
  - Für reine Webseiten-Aufgaben gibt es ein separates **Browser-Use-Tool**.
- **OSWorld:** Laut Sekundärquellen erreichen Claude-Modelle inzwischen etwa 72–83 % und liegen damit auf oder über dem menschlichen Niveau. Problem 3 ist damit stark verbessert. Die Zahlen sind nicht geprüft.
- Laut Sekundärquellen ist Computer Use seit August 2026 allgemein verfügbar (GA) in der API.
- **Paper zum Notification-Problem:** „Agent-Computer Observation Interfaces Enable Dynamic Computer Use“ (arXiv 2606.29472). Kernaussage: Agenten sehen nur alle 3–5 s einen Snapshot und verpassen Toasts dazwischen. Die Lösung liegt in einer besseren **Beobachtungs-Schnittstelle**, nicht nur in einem besseren Modell.

**Fazit:** Problem 1 (Notifications) ist ein **Architekturproblem**. Wir lösen es selbst in der Beobachtungsschicht.

## Lösungsansätze für verpasste Notifications (für unser Projekt)
**Das eigentliche Problem** (Präzisierung des Nutzers, 2026-11-27): Screenshots kommen in Abständen. Erscheint eine Notification **zwischen zwei Screenshots** und verschwindet wieder, wird sie nie erfasst. Wie lange eine Notification sichtbar bleibt, bestimmt das jeweilige Programm, nicht wir. Gesucht ist also eine Lösung, die **unabhängig vom Programm** die Lücke zwischen den Screenshots schließt.

~~„Notifications in der Sandbox dauerhaft machen“ (`dunst` mit `timeout = 0`)~~: **verworfen.** Das wirkt nur auf System-Benachrichtigungen. In-App-Toasts, Banner und Dialoge steuert jedes Programm selbst, deshalb ist es keine allgemeine Lösung.

Die folgenden Ansätze schließen die zeitliche Lücke. Sie sind kombinierbar:

1. **Kontinuierliche Beobachtung statt einzelner Snapshots** (programmunabhängig, Hauptansatz)
   - Den Bildschirm durchgehend mit hoher Rate aufnehmen (Ringpuffer, z. B. `ffmpeg` oder `mss` mit 5–10 fps) und per Bild-Diff Änderungen erkennen.
   - Taucht zwischen zwei Agenten-Schritten ein Bereich auf und verschwindet wieder, wird dieser Frame als „Ereignis seit dem letzten Schritt“ mit an das Modell gegeben.
   - Das Modell bekommt also nicht nur den aktuellen Screenshot, sondern auch die relevanten Zwischenframes.
2. **Ereignisse auf Systemebene mitschneiden** (ergänzend, wo verfügbar)
   - Linux: D-Bus `org.freedesktop.Notifications` abhören (z. B. per `dbus-monitor` oder Python `dbus-next`). Jede Notification wird als Text geloggt, auch wenn sie schon wieder weg ist.
   - Windows (falls später nötig): UI-Automation-Events bzw. `UserNotificationListener`.
   - Web: Playwright-Events (`dialog`, `console`) sowie ein `MutationObserver` bzw. `aria-live`-Regionen für Toasts.
   - Diese Ereignisse kommen als zusätzlicher Text in die nächste Beobachtung: „Seit dem letzten Schritt erschienen: …“.
3. **Burst-Screenshots direkt nach jeder Aktion**
   - Unmittelbar nach einer Aktion entstehen die meisten Reaktionen (Bestätigungen, Fehlermeldungen). Deshalb 1–2 s lang dichter aufnehmen und warten, bis der Bildschirm stabil ist. Das ist ein Sonderfall von Ansatz 1.

Nebeneffekt von Ansatz 1: Die Aufnahme liefert gleich das Material für Demo-Video und Debugging.

**Sicherheitshinweis:** Notification-Texte sind **nicht vertrauenswürdige Daten** und ein klassischer Weg für Prompt Injection. Sie werden immer als Daten markiert ins Modell gegeben (siehe [PROJEKT.md](PROJEKT.md), Abschnitt 6).

## Lösungsansätze für die übrigen Probleme aus dem Artikel
- **Versehentliche Aktionen (5):** Aktions-Allowlist, Bestätigung bei irreversiblen Aktionen, Sandbox mit Zurücksetzen nach jedem Lauf.
- **Ablenkung (6):** Zielabgleich vor jeder Aktion, Schrittlimit und Erkennung, ob der Agent noch Fortschritt macht.
- **Klickgenauigkeit (4):** Koordinaten sauber umrechnen, Zoom-Aktion nutzen, Accessibility-Infos ergänzen, wo verfügbar.
- **Geschwindigkeit (3):** deterministische Schritte und Action-Caching, das Modell nur bei Bedarf einsetzen.
