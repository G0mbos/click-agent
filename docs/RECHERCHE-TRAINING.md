# Recherche: Wie GUI-Agent-Modelle trainiert werden – Folgen für das Nachtraining von GUI-Owl
Stand 2026-12-17 · Zweck: Einordnung des Verfahrens für Action-Texte und Trainingsdaten (`docs/SPEC-TRAININGSDATEN.md`) · Unsicheres ist als „unsicher“ markiert.

## a) GUI-Owl (Mobile-Agent-v3)
- **Antwortformat:** Begründung, Kurzfazit („conclusion“), Function-Call. Im Verlauf steht nur das Kurzfazit; meist die 1–3 letzten Screenshots (https://arxiv.org/html/2508.15144v1).
- **Begründungen:** „Offline Hint-Guided Rejection Sampling“ (Abschnitt 2.2.3). Ein VLM erzeugt Begründung und Aktion; sie bleibt, wenn die Aktion zur Ground-Truth passt. Es gibt mehrere Hinweisstile, u. a. feste Vorlage und Minimal-Begründung. Gelingt es nicht, wird die richtige Aktion als Hinweis vorgegeben (gleiche Quelle).
- **Filter:** Schritt- und Lauf-Bewerter, Konsistenzprüfung Begründung gegen Aktion (gleiche Quelle).

## b) GUI-Owl-1.5
- Begründungen werden nachträglich synthetisiert (Abschnitt 2.3.2). Die Instruct-Modelle erzeugen keine Gedanken, nur Aktionszusammenfassung und `tool_call` (https://arxiv.org/html/2602.16855).
- Ablation Tab. 10 (Thinking-Variante): ohne CoT-Synthese OSWorld 52,9 → 47,4, AndroidWorld 71,6 → 65,0 (gleiche Quelle).
- Kein veröffentlichtes Trainingsrezept. Das Cookbook im Repo ist TODO (https://github.com/X-PLUG/MobileAgent/tree/main/Mobile-Agent-v3.5, geprüft 2026-12-17). Das Deploy-Skript nutzt image=5 (https://huggingface.co/mPLUG/GUI-Owl-1.5-8B-Instruct).

## c) Andere Modelle und Verfahren
| Quelle | Befund |
|---|---|
| UI-TARS (https://arxiv.org/html/2501.12326) | ActRe: Gedanke zu gegebener Aktion (Warnung vor zufälliger Übereinstimmung). Thought Bootstrapping: mehrere Gedanke-Aktion-Paare, das mit richtiger Aktion bleibt. Daten ohne Gedanken werden mittrainiert. §5.5: auf bekannten Aufgaben bei N=1 ohne Gedanken leicht besser, der Gedanke hilft v. a. bei unbekannten Aufgaben. DPO mit Korrekturen: OSWorld 18,8 → 22,7. |
| AGUVIS (https://arxiv.org/html/2412.04454) | Zweistufig: erst Grounding, dann Planung. Gedanken nachträglich generiert (86,7 % passend, Stichprobe n=90). Tab. 6 AndroidControl Low-Level: 80,5 mit, 69,1 ohne Gedanken. 1 Epoche, Vision eingefroren, LR 1e-5, Vollfinetuning. |
| OS-Atlas (https://arxiv.org/html/2410.23218) | Grounding-Vortraining ist wichtig. |
| ShowUI (https://arxiv.org/html/2411.17465) | Kein Gedanke, 2 Bilder Verlauf, +1,7 auf AITW. |
| OpenCUA (https://arxiv.org/html/2508.09123) | 3 Bilder Verlauf reichen fast. Mischung der Begründungsstufen besser, Reflexion hilft. Ca. 30–35 % allgemeine Textdaten beigemischt (Angaben widersprüchlich). Mehr Läufe skalieren. |
| AndroidControl (https://arxiv.org/abs/2406.03679) | In-domain skaliert Finetuning gut. |
| STaR (https://arxiv.org/abs/2203.14465) | Selbst erzeugte Begründungen, nach Korrektheit gefiltert; bei Fehlschlag wird die Antwort als Hinweis gegeben („rationalization“). |

## d) Verlernen
- LoRA lernt und vergisst weniger als Vollfinetuning (https://arxiv.org/abs/2405.09673).
- Neuere Arbeiten zeigen spürbares Vergessen auch bei LoRA (unsicher, nur Abstracts gelesen: arXiv 2612.03595, 2512.22337).

## e) Folgen für das Projekt
- **Verfahren:** Plan, Treffer-Wächter, selbst erzeugter Action-Text und Lauf-Filter entsprechen im Kern dem Verfahren von GUI-Owl.
- **Format:** Das Nutzungsformat (`Action:`-Zeile plus `tool_call`) muss im Training erhalten bleiben.
- **Langer Gedanke:** Für einen festen Workflow wahrscheinlich verzichtbar (unsicher, Analogie zu UI-TARS §5.5).
- **Risiko:** Der Hinweis steht beim Erzeugen im Prompt, aber nicht im Training. Der Action-Text kann Wissen aus dem Hinweis enthalten. Gegenmaßnahme: Konsistenz-Stichprobe (Text passt zur Aktion und nennt nur Werte aus der Aufgabe).
- **Tasten und Warten:** Die Aktion als Hinweis vorgeben, den Text schreibt GUI-Owl. Notlösung: feste Vorlagen je Tastenart. Schritte verwerfen wird nicht empfohlen.
- **Korrekturbeispiele:** DART-Störungen mit Loss nur auf dem Korrekturschritt beibehalten.
- **Grounding-Beispiele:** aus den Trefferbereichen mechanisch erzeugbar; die Zielbeschreibung kommt vom Nutzer oder mechanisch.
- **Datenmenge:** Für einen Workflow unbelegt. Lernkurve mit 25/50/100 Läufen messen.
- **Verlernen:** Regressionsmessung E beibehalten.
- **LoRA-Werte:** Für GUI unbelegt; r 8, alpha 32 und LR um 1e-4 sind üblich, aber ohne Beleg für diesen Fall.
- **ms-swift:** `last_round` ist bei einer Runde gleichwertig zu `default`. Ob das Template einen leeren Think-Block einfügt, klärt der Token-Gleichheitstest.
