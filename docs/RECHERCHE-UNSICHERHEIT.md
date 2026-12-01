# Recherche: Woran erkennt der Harness, dass GUI-Owl unsicher ist?

**Stand:** 2026-11-27 · Grundlage für USP 2 (Eskalation an Sonnet bzw. an einen Menschen)

## Kernaussagen aus der Recherche
- **Die Selbsteinschätzung des Modells taugt wenig.** Fragt man das Modell „Wie sicher bist du?“, passt die Antwort schlecht zur tatsächlichen Trefferquote (HyperClick, arXiv 2510.27266). Daraus folgt: messen statt fragen.
- **Konfidenz pro Klick aus Token-Wahrscheinlichkeiten:** PACE (arXiv 2609.24277) berechnet eine Konfidenz pro Klick aus der Entropie der Koordinaten-Tokens. Die Autoren verstehen das ausdrücklich als Baustein für Eskalation, menschliche Prüfung oder Abbruch.
- **Mehrfach-Sampling:** SafeGround (arXiv 2602.02419) und GUI-RC (arXiv 2508.05615) lassen das Modell mehrmals antworten. Streuen die Klickpunkte stark, ist es unsicher. Ein ACL-Paper von 2026 weist darauf hin, dass reines Clustering wegen dieser Streuung wenig bringt. Als Unsicherheitssignal ist die Streuung trotzdem brauchbar.
- **Entscheidungslogik:** Laut einem Überblicksartikel (arXiv 2610.30108) sind die Optionen bei Unsicherheit: ausführen, mehr Informationen sammeln, fragen oder stoppen. Die Wahl hängt davon ab, wie umkehrbar die Aktion ist und was ein Fehler kostet.
- **Achtung, Überoptimismus:** Kritiker-Modelle halten gescheiterte Aufgaben oft fälschlich für erfolgreich (arXiv 2609.17653). Die Prüfung sollte deshalb möglichst deterministisch sein und nicht nur auf einem Modellurteil beruhen.

## Daten zu GUI-Owl-1.5 (Sekundärquellen, nicht geprüft)
- OSWorld-Verified: 8B-Instruct ca. **52,3 %**, 8B-Thinking ca. **52,9 %**, 32B ca. 56,5 %.
- **Generalisierung:** Auf dem Benchmark OpenComputer fällt GUI-Owl-1.5-8B laut einer Zusammenfassung auf ca. **5,7 %**. Was auf OSWorld klappt, klappt auf neuen Oberflächen also nicht automatisch.
- Eine offizielle **Fehlertaxonomie nach Kategorien** wurde nicht gefunden. Kandidaten dafür sind der Technical Report „Mobile-Agent-v3.5“ (arXiv 2602.16855) und die Einzelergebnisse von OSWorld pro Aufgabe.

## Idee des Nutzers: „Caution“ anhand der OSWorld-Fehlschläge
**Idee:** Aus den OSWorld-Aufgaben, an denen GUI-Owl gescheitert ist, ableiten, bei welchen Arten von Aufgaben bzw. Situationen es schwach ist. Kommt der Agent in eine solche Situation, ist er vorsichtiger, prüft genauer oder eskaliert vorsorglich.

**Bewertung:** gute Idee als **Vorab-Signal** (Prior), mit zwei Anpassungen:
1. **OSWorld nur als Startwert.** Wegen der schwachen Generalisierung (52 % gegenüber ca. 6 %) passen OSWorld-Schwächen nicht 1:1 zu unseren Programmen.
2. **Eine eigene „Schwachstellen-Karte“ aus unseren Testläufen** baut darauf auf und ersetzt sie nach und nach. Jeder Fehlschlag im Flugschreiber (USP 3) wird einer Kategorie zugeordnet (z. B. Drag, kleine Icons, Tabellen, Dialoge, mehrere Fenster). Kategorien mit hoher Fehlerquote bekommen automatisch die Markierung „Caution“.

## Empfohlenes Konzept: Unsicherheit in vier Schichten
| Schicht | Wann | Signal | Kosten |
|---|---|---|---|
| **A. Vorab: Schwachstellen-Karte** | vor dem Schritt | Situation bzw. Aufgabentyp gehört zu einer Kategorie mit hoher Fehlerquote (erst OSWorld, dann eigene Daten) | praktisch keine |
| **B. Token-Konfidenz** | beim Schritt | Entropie bzw. Wahrscheinlichkeit der Koordinaten- und Aktions-Tokens (vLLM liefert Logprobs) | praktisch keine |
| **C. Selbstkonsistenz** | nur wenn A oder B auffällig sind | 3–5 Samples; Streuung der Klickpunkte bzw. Uneinigkeit über den Aktionstyp | mehr lokale GPU-Zeit, keine API-Kosten |
| **D. Ergebnisprüfung** | nach dem Schritt | Verifikation fehlgeschlagen, Bildschirm unverändert, Schleife erkannt, wiederholte Retries | gering |

**Entscheidung im Harness:**
- Alles unauffällig: ausführen.
- Auffällig, aber die Aktion ist harmlos und umkehrbar: ausführen und genau prüfen.
- Auffällig und folgenreich: an **Sonnet** eskalieren (vorher schwärzen, USP 2).
- Irreversibel oder auch Sonnet ist unsicher: einen **Menschen fragen**.
- Der Schwellwert sinkt, je riskanter die Aktion ist (Absenden, Löschen, Bezahlen).

**Kalibrierung:** Die Schwellwerte werden an den eigenen Testläufen eingestellt. Es gibt einen Zielkonflikt zwischen Eskalationsrate (Kosten, Datenschutz) und Task Success Rate. Das ergibt eine Kurve, die gut in den Bericht passt.

## Nächste Schritte
- [ ] Technical Report zu GUI-Owl-1.5 bzw. Mobile-Agent-v3.5 lesen: Aktionsformat, gibt es Fehleranalysen?
- [ ] Prüfen, ob es OSWorld-Ergebnisse pro Aufgabe für GUI-Owl-1.5-8B gibt (Logs bzw. Trajektorien)
- [ ] PACE- und SafeGround-Paper lesen (Umsetzbarkeit mit vLLM-Logprobs)
- [ ] Kategorien-Schema für die Schwachstellen-Karte festlegen

## Quellen
- PACE: https://arxiv.org/abs/2609.24277
- SafeGround: https://arxiv.org/abs/2602.02419
- GUI-RC: https://arxiv.org/abs/2508.05615
- HyperClick: https://arxiv.org/abs/2510.27266
- Survey Embodied Agents: https://arxiv.org/abs/2610.30108
- Mobile-Agent-v3.5 / GUI-Owl-1.5: https://arxiv.org/abs/2602.16855
- Skill Evolution (Critic-Überoptimismus): https://arxiv.org/abs/2609.17653
- GUI-Owl-1.5 Zahlen: https://www.emergentmind.com/topics/gui-owl-1-5 · https://labnotes.tech/blog/gui-owl-1-5-sets-new-bar-for-open-source-gui-agents
- OpenComputer (Generalisierung): https://learnaivisually.com/ai-explained/opencomputer-verifier-grounded-synthesis
