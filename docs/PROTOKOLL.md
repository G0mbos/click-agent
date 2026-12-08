# Protokoll: Entscheidungslog

> Wird in **jeder** Claude-Session fortgeführt. Neueste Einträge stehen oben.
> Pro Thema: das Problem, die Ansätze, die Entscheidung mit Grund und die verworfenen Alternativen.
> Es enthält nur Arbeitsweise und Entscheidungswege, keine Lernfragen, Sitzungsnotizen oder persönlichen Angaben.
> Kurze Ergebnisse stehen zusätzlich in `docs/PROJEKT.md` (Entscheidungen bzw. Risiken), Details bleiben hier.

**Format:**
```
## JJJJ-MM-TT – Titel
**Problem:** …
**Ansätze:** … (falls es mehrere gab)
**Gewählt:** … (mit Grund; „Entscheidung des Nutzers“ darf stehen)
**Verworfen:** … (mit Grund)
**Ergebnis:** eine Zeile mit Messzahlen (optional, z. B. mutmut-Score, Testanzahl)
```

---

## 2026-12-08 – GPU-Server verfügbar
**Problem:** Meilenstein 3 braucht einen GPU-Server für GUI-Owl-1.5-8B mit vLLM. Bisher war nur die Hardware aus dem Briefing bekannt (Hetzner GEX45, 24 GB VRAM), nicht geprüft.
**Ergebnis:** BDS421 hat den Server bereitgestellt, der SSH-Zugang per Schlüssel funktioniert. Geprüft: Debian 13, Docker 29.10.1, NVIDIA RTX 4000 SFF Ada mit **20 GB VRAM** (nicht 24 GB), NVIDIA Container Toolkit läuft (GPU im Container sichtbar). Zugangsdaten stehen nicht im Repo.
**Folge:** Mit 20 GB wird es für GUI-Owl-1.5-8B in BF16 (rund 16–17 GB Gewichte) samt KV-Cache und Screenshot-Tokens eng; die Quantisierungsfrage (FP8, AWQ) wird damit wichtiger. Programme mit Oberfläche laufen auf dem Server ohne Bildschirm im Sandbox-Container (virtuelles X11-Display); die Demo-Oberfläche ist per SSH-Tunnel erreichbar.

## 2026-12-07 – Repo öffentlich statt Einladung
**Problem:** BDS421 braucht Lesezugriff. Bei GitHub Free gibt es für private Repos in einem persönlichen Konto keine Rolle „Read“: Collaborators bekommen immer Schreibrechte.
**Gewählt (Entscheidung des Nutzers):** Repo öffentlich gemacht (nach dem Merge von PR #3). Grund: Es enthält nichts Vertrauliches, und die alte Historie, die über die Seiten von PR #1/#2 sichtbar bleibt, ist unkritisch. Vorher lief gitleaks über alle Refs, einschließlich der PR-Refs. Einziger Treffer war der absichtliche Fake-Key aus dem Gate-Gegentest (PR #2, geschlossen).
**Verworfen:** Collaborator (Schreibrechte, kein Branch-Schutz im privaten Repo), GitHub-Organisation mit Rolle „Read“ (Mehraufwand) und ein neues Repo ohne die alten PR-Seiten (Historie unwichtig).
**Folge:** Im öffentlichen Repo ist Branch-Schutz auch mit GitHub Free möglich. Ob er eingerichtet wird, ist noch offen.

## 2026-12-07 – Security Gate: PR zu groß, Befund Hook-Start, Gate nur auf Label
**Problem:**
1. **PR #3 zu groß.** Die GitHub-Diff-API liefert 406, sobald ein Diff mehr als 20.000 Zeilen hat; dieser hatte etwa 36.000. Gewählt: Teilung in 3 gestapelte PRs, PR #4 als Teil 1. Verworfen: den Workflow auf lokalen Diff umbauen (Gate-Änderung, Review zu groß) und das Gate überspringen.
2. **Befund MEDIUM auf PR #4: Hook-Start fail open.** Laut Recherche ist `onFailure: "block"` laut Doku ab v2.1.295 schon fail closed; der Befund war also größtenteils unbegründet. Gewählt: zusätzlich eine Startprüfung in `guard.py` und die Mindestversion dokumentieren, für klare Meldungen. Verworfen: uv als Starter (langsamer Start, neue Abhängigkeit im PATH) und ein Shell-Wrapper `|| exit 2` (deckt Timeout nicht ab).
3. **Gate nur noch mit Label** (Entscheidung des Nutzers: Kosten zu hoch). Daraus folgt: Die Teilung entfällt, PR #4 wird geschlossen, alles geht über PR #3. Verworfen: den Gate-Job entfernen (schwer wieder einzuschalten) und den ganzen Workflow deaktivieren (dann laufen auch die kostenlosen Checks nicht).

## 2026-12-07 – Übergabe an BDS421 vorbereiten
**Problem:** Das Repo soll an BDS421 gehen. Die Doku enthielt persönliche Notizen, Lern-Fragen und veraltete Statusangaben, die README war veraltet, die Commits trugen eine Schuladresse.
**Gewählt (Entscheidungen des Nutzers):**
- Baustein 12 vor dem Cleanup fertig gemacht, weil schon Code existierte.
- Protokoll zum Entscheidungslog umgebaut; versionierte Doku enthält nur Arbeitsweise und Entscheidungswege.
- `LERNPLAN.md` und `LESELISTE.md` aus Git genommen (bleiben lokal), `SPEC-CHAT.md` gelöscht (Chat verworfen).
- Subagent-Definitionen (researcher, test-writer, developer, verifier) und Delegationsregeln ins Repo, damit die Arbeitsweise nachvollziehbar und wiederholbar ist.
- README auf Englisch, ohne Lizenz (privates Repo, alle Rechte vorbehalten).
- **Historie bereinigt nachgebaut** (Entscheidung des Nutzers): Jeder Commit bleibt einzeln erhalten, mit gleicher Reihenfolge, gleichem Datum und gleicher Nachricht. Mit git-filter-repo werden die Autor-Adresse vereinheitlicht, `Claude-Session`-Zeilen aus den Nachrichten entfernt, Lernplan, Leseliste und SPEC-CHAT aus allen Commits genommen und private Textstellen früher Doku-Stände ersetzt.
  - Absicherung: Backup als git-Bundle, ein Prüfskript über jeden Commit (Sperrliste, Adressen), identischer Endstand (`git diff` leer), gleiche Struktur (Anzahl, Datum, Betreff). Hash-Verweise in diesem Protokoll wurden auf die neuen Hashes umgeschrieben.
  - Bestehendes Repo mit einmaligem Force-Push auf `main`, ausgeführt vom Nutzer selbst. Regel und Guard bleiben unverändert.
  - Verworfen: ein neues Repo. Damit wären die alten Commits, die über die PR-Seiten #1 und #2 weiter abrufbar bleiben, wirklich weg gewesen. Der Nutzer nimmt diesen Rest bewusst in Kauf.
- Bereinigung einmalig von Hand.
**Verworfen:** Sperrliste privater Begriffe per pre-commit. Grund: Ein Doku-Agent soll später so eingestellt werden, dass er Persönliches, Lern-Fragen und Sitzungsnotizen automatisch aus der versionierten Doku heraushält.

## 2026-12-07 – Erste echte Läufe mit Baustein 11; Rückfrage über die Web-UI (Baustein 12)
**Problem:**
- Der Web-Lauf (Haiku, toolset browser) war erfolgreich: Das Formular wurde über Refs ausgefüllt, Bestellen bestätigt, die Danke-Seite erkannt. Im Terminal standen aber viele harmlose D-Bus-Meldungen von Chromium, und die Rückfrage ging darin unter.
- Im Modus `ui` hat der Rechner-Lauf richtig gerechnet (Anzeige 4862). Die Zwischenablage-Prüfung meldete trotzdem „nicht erreicht“, Claude fragte deshalb per `ask_human` nach. Das Verhalten bei Unsicherheit stimmte also.
- `out/events.jsonl` wächst über alle Läufe hinweg.

**Vorgabe des Nutzers:** Rückfragen des Agenten in der Web-UI beantworten, nicht im Terminal. Einfach halten, schnell umsetzen, wenige Tests.

**Gewählt:**
- `HumanGate.ask`: Mit einer Antwort läuft der Lauf weiter, ohne Antwort endet er wie bisher in `BRAUCHT_INPUT`. Die Antwort geht als `tool_result` an Claude.
- Die Logs der Programme kommen in `out/<aufgabe>-app.log`, die Konsole gibt sofort aus (flush).
- Pro Lauf gibt es eine eigene Ereignisdatei.
- Spezifikation: `docs/SPEC-RUECKFRAGE.md`.

**Verworfen:** eine neue Sitzung starten, in der die Antwort im Ziel steht. Grund: Der Bildschirmzustand ginge verloren.

**Prüffehler Rechner (geklärt):** Die Vermutung x11vnc war falsch. Belegt im Container: `xclip -i` läuft im Hintergrund weiter und hält die Pipes von `subprocess.run(capture_output=True)` offen. Nach 5 s gibt es eine Zeitüberschreitung, die Prüfung liefert fail closed `False`, und zwar in jedem Modus. **Gewählt:** `CommandRunner.run_detached` mit stdout und stderr auf `DEVNULL` zum Leeren der Zwischenablage. Dazu werden alle gefundenen Fenster-IDs der Reihe nach probiert, weil kurz ein zweites galculator-Fenster sichtbar sein kann (Spezifikation Abschnitt 3).

## 2026-12-07 – Zuschnitt von `browser_toolset` (Baustein 11)
**Problem:** Vor der Spezifikation waren vier Punkte offen: Woher kommt der Baum, welche Befehle gibt es, wie wird „Bestellen“ geschützt, wie wird umgeschaltet.
**Entscheidungen des Nutzers:**
- **Der Baum ist Teil der Beobachtung.** Die Umgebung liefert Screenshot und Baum, der Adapter beantwortet `read_page` daraus. Lesen kostet keinen Schritt. Verworfen: `read_page` als eigener Schritt im Laufkern (mehr Umbau, verbraucht Schrittbudget).
- **Befehle: minimal plus Koordinaten.** `read_page`, `get_page_text`, `screenshot`, `left_click` (Ref **oder** Koordinate), `form_input`, `type`, `key`, `wait`. Verworfen: nur Refs.
- **„Bestellen“ wird über eine Regel mit Rolle und Name geschützt** (Klick über Ref). Für Klicks auf Koordinaten bleibt die bestehende Region, die Enter-Regel bleibt auch. Verworfen: zusätzliche Netzwerk-Sperre (mehr Code) und das Element unter dem Punkt bestimmen (mehr Code).
- **Grundsatz:** Im Web zuerst der Baum. Reichen DOM und Baum nicht, nimmt Claude Screenshots. Desktop-Programme bekommen Screenshots.
- **Kein A/B-Vergleich mehr.** Das ersetzt die Entscheidung „Umschaltbar“ aus dem Eintrag unten. Gemessen wird stattdessen, wie oft Claude auf Koordinaten ausweicht. Grund: einfacher, eine Vorlage, keine doppelten Messkosten.
**Umsetzung (2026-12-07):**
- Spezifikation `docs/SPEC-BROWSER-TOOLSET.md`.
- Der test-writer hat 15 Lücken in der Spezifikation gefunden. Sie sind konservativ entschieden in Version 1.1, Abschnitt 12, darunter: Freitext behält `cdp_url`, ein `FillRef` mit Zeilenumbruch zählt als Enter, nach Fehlern kein Bild.
- Ein Property-Test war nicht erfüllbar, weil ein leerer Text kein gültiges `TypeText` ist. Der test-writer hat ihn korrigiert.
- Container-Smoke ohne API-Kosten:
  - Der Baum bekommt Refs für alle Felder.
  - Das Formular lässt sich über Refs ausfüllen und abschicken, danach meldet `DomGoalCheck` True.
  - Der Viewport ist 1280×800, die Region passt also weiter.
- Offen: Eine Zahl wie 3.0 im `form_input` wird zu „3.0“. Das ist bewusst offen gelassen, weil Claude ganze Zahlen schickt.

## 2026-12-07 – Claude bekommt auf der Website den Accessibility Tree
**Problem:** Bisher las nur der Harness den DOM-Text, und das nur zur Zielprüfung. Das Modell sah nur Screenshots.
- **Widerspruch:** Unsere Leitlinie „Struktur vor Pixeln“ (`docs/PROJEKT.md`) und Anthropics Doku („read the tree before you screenshot“) bevorzugen beide den Baum.
- **Abgrenzung:** Das Modell bekommt den Accessibility Tree, nicht das rohe HTML, damit versteckter Text keine Anweisungen einschleust.

**Entscheidungen des Nutzers:**
- **Anthropics `browser_toolset`.** Claude liest den Baum und handelt über Element-Refs.
  - Verworfen: den Baum als Text neben dem Screenshot mitzuschicken. Dann blieben Klicks per Koordinate, und jeder Schritt kostet Tokens.
- **Umschaltbar.** Der Weg „nur Screenshots“ bleibt für den A/B-Vergleich. (Später ersetzt, siehe Eintrag „Zuschnitt von `browser_toolset`“.)
  - Verworfen: ersetzen, denn dann ist kein Vergleich möglich.
- **Abgleich mit der Angabe (BDS421):** Für das Web nennt die Angabe „Playwright mit Accessibility Tree statt reiner Screenshots“. Für den Desktop sind Screenshots vorgesehen, denn GUI-Owl arbeitet auf Screenshots. Daraus folgt: Für das Bestellformular nutzen wir den Baum, für galculator Screenshots.
- **Für beide Modelle:** Lesen und Handeln über den Baum (Playwright-Executor, Aktionen über Refs) bauen wir modellunabhängig.
  - Claude bekommt den Baum über `browser_toolset`.
  - GUI-Owl bekommt den Baum in M2 als Text im Prompt.
  - Grund: Nur so ist der Vergleich zwischen lokalem Modell und Sonnet fair.
  - Verworfen: nur Claude, weil der Vergleich dann unfair wäre.

**Nächster Schritt:** Der `researcher` klärt die genaue API von `browser_toolset` (`docs/RECHERCHE-BROWSER-TOOLSET.md`), danach folgt die Spezifikation (Baustein 11).

## 2026-12-07 – Kein Chat; Web-Ziel über den DOM prüfen
**Problem:** Das Vorgehen war zu kompliziert. Den Chat braucht der Nutzer nicht, wichtig ist ein Web-Ziel, das über den DOM geprüft wird.
**Entscheidungen des Nutzers:**
- **Chat verworfen.** Die Spezifikation Chat (verworfen) bleibt nur als Archiv in der Git-Historie.
- **DOM-Check prüft die Danke-Seite mit allen Werten**, also: ausgefüllt **und** abgeschickt. Verworfen: nur die Formularfelder prüfen, denn dann zählt das Absenden nicht.
- **Der DOM ersetzt die Datei `/out/bestellung.txt`.** Pro Programm gibt es damit genau eine Prüfung: Web über den DOM, Rechner über die Zwischenablage. Verworfen: beide Prüfungen behalten, das wäre mehr Code bei kaum mehr Sicherheit.
**Umsetzung:** Chromium mit CDP nur an 127.0.0.1, Playwright liest den gerenderten Text, nur der Harness sieht ihn. Spezifikation: `docs/SPEC-WEB-DOM.md` (Baustein 10).
**Befunde bei der Umsetzung:**
- Chromium startet im Container nur mit `--no-sandbox`. Das ist vertretbar, denn der Container ist die Sandbox.
- Der Playwright-Treiber braucht `libatomic1`. Ohne das Paket meldete der Check still `False`, er war also fail closed.
- Die Übersetzen-Leiste ist mit `--disable-features=Translate` abgeschaltet.
- Die Region des Knopfs „Bestellen“ ist für Chromium neu vermessen (y 565).
- Drei Property-Tests liefen nicht wegen des Hypothesis-Health-Checks (Fixture). Der test-writer behebt das.

## 2026-12-07 – Genau zwei Zielprogramme: Web und Taschenrechner
**Problem:** Der Agent soll auf genau 2 Zielprogramme begrenzt werden: eines im Web, eines als Taschenrechner. Bisher gab es das Web-Bestellformular und den Texteditor Mousepad.

**Ansätze:**
- Taschenrechner statt Mousepad oder zusätzlich.
- Freitext nur in den beiden Programmen oder nur feste Aufgaben.
- Rechner: galculator oder gnome-calculator.

**Gewählt (Nutzer):**
- Der Taschenrechner **ersetzt** Mousepad.
- **Freitext ist erlaubt, aber nur im gewählten der beiden Programme.**
- Rechner: **galculator**. Er ist klein und braucht keine GNOME-Pakete im Image.

**Verworfen:**
- Taschenrechner zusätzlich: 3 Ziele bedeuten mehr Aufwand und höhere Messkosten.
- Nur feste Aufgaben: Der Chat würde wegfallen.
- gnome-calculator: Das Image würde groß und der Start langsam.

**Prüfung (Entscheidung des Nutzers: beides, Aufgabe 127 × 48 − 1234 = 4862, nur das Ergebnis zählt):**
- Anthropics Quickstart hat keinen objektiven Prüfer. Dort meldet das Modell selbst den Erfolg, und der Mensch beurteilt das Ergebnis.
- Wir übernehmen die Meldung des Modells und prüfen **zusätzlich** objektiv. Der Unterschied zwischen beidem wird ein Messwert.
- Weg: **Zwischenablage** (Strg+C in galculator, dann `xclip`). Beides im Container getestet.
- Verworfen: die Einstellungsdatei von galculator. Sie entsteht erst beim Beenden, unser Laufkern prüft aber schon während des Laufs.
- Spezifikation: `docs/SPEC-RECHNER.md`. Der Chat wird zu Baustein 10.
- Umsetzung (Spezifikation 1.1): Der test-writer hat einen Widerspruch gefunden. Das Muster für `window_class` erlaubte einen führenden `-`, damit wäre eine Option für xdotool eingeschleust worden. Korrigiert.
- Der Build-Befehl (Kontext ist das Repo) steht in `docs/SPEC-SANDBOX.md`.
- Flaky Test gefunden: Der Leck-Test für den API-Key schlug Alarm, weil Hypothesis zufällig `anthropi` erzeugt hatte. Das steht aber schon im Feldnamen `anthropic_api_key`. Fix: Ein Stück zählt nur als Leck, wenn es nicht auch in der Fehlermeldung eines neutralen Keys steht. Die Prüfung ist dadurch nicht lockerer, und das Gegenbeispiel ist als `@example` festgehalten.
**Ergebnis:** 3465 Tests grün, Coverage 97 %. Das Image enthält galculator und xclip, Mousepad ist entfernt. Der Smoke-Test lief ohne API-Kosten.

## 2026-12-07 – Robustheit nach Anthropics Best Practices (Baustein 8)
**Problem:** Gegenüber Anthropics Quickstart fehlten drei Dinge:
- Nach Aktionen gab es keine Wartezeit. Der Screenshot für VERIFY konnte deshalb noch den alten Zustand zeigen.
- Bei 429 und 5xx gab es kein Backoff. Nach 3 Fehlern in Folge brach der Lauf ab.
- Dem Prompt fehlten Hinweise, z. B. dass sich Koordinaten auf den letzten Screenshot beziehen und dass fremde Dialoge ignoriert werden sollen.

**Ansätze:**
- Backoff selbst bauen oder die eingebaute Retry-Logik des SDK nutzen.
- Nach Aktionen fest warten oder warten, bis der Bildschirm ruhig ist.

**Gewählt:**
- **Retries:** `max_retries=3` im SDK. Das ist wie bei Anthropic und braucht keinen eigenen Code. Das SDK beachtet `retry-after`.
- **Wartezeit:** zuerst eine feste Pause von 0,3 s. Danach Screenshots alle 0,25 s, bis zwei gleich sind, höchstens 2 s.
- **Prompt:** vier Sätze.
- **Prozess:** schlank, ohne mutmut (Vorgabe des Nutzers).

**Verworfen:**
- Datum im Prompt: Die Aufgaben brauchen es nicht, und es würde den Cache täglich ungültig machen.
- Eigener Riegel gegen ein langes `retry-after`: Er würde private Methoden des SDK berühren.

**Restrisiko:** Solange das SDK wartet, greifen weder der Stopp-Knopf noch das Zeitbudget.

**Prüfung des test-writers:** Das SDK begrenzt `retry-after` laut Code nicht auf 60 s. Die Spezifikation wurde deshalb auf 1.1 korrigiert.

**Nachtrag zu Commit `ba468db`:** Tests und Code der Demo-Oberfläche stehen in einem gemeinsamen Commit. Grund: Der mypy-Hook in pre-commit stasht ungestagten Code. Ein Commit nur mit Tests scheitert deshalb an den fehlenden Namen. Das entspricht der Entscheidung „schlank, aber Test-first“.

**Ergebnis:** 3348 Tests grün, Coverage 97 %.

## 2026-12-06 – Abgleich mit Anthropics Quickstart, Chat und DOM
**Problem:**
- Der Agent sollte wie in Anthropics Demo ansprechbar sein (Chat).
- Laut Aufgabenstellung soll bei Web der DOM bzw. Accessibility Tree genutzt werden („Struktur vor Pixeln“). Bisher arbeiten wir nur mit Screenshots.
- Außerdem: Abgleich mit `anthropics/claude-quickstarts/computer-use-best-practices`. Details in `docs/RECHERCHE-ANTHROPIC-QUICKSTART.md`.

**Befunde der Recherche:**
- Das Repo ist nur für macOS und die 4.x-Modelle. Unser gehostetes Toolset ist besser, weil nur dort die Klassifikatoren gegen Prompt Injection laufen.
- **Es fehlen uns:**
  - eine Wartezeit nach Aktionen (im Code bestätigt)
  - Backoff bei 429 und 5xx
  - kleine Ergänzungen am System-Prompt
- Den Verlauf nicht kürzen: Das ist für 5.5 richtig.

**Ansätze für den Chat:**
- A: jede Nachricht ein neuer Lauf
- B: Fortsetzung auf demselben Claude-Verlauf
- C: Nachrichten in den laufenden Lauf einspeisen

**Gewählt (Nutzer):**
- Chat-Variante B, mit Budget und Endzustand pro Nachricht. (Der Chat wurde später verworfen, siehe Eintrag „Kein Chat“.)
- Sitzungsbudget hart max. 1,00 $, pro Nachricht weiter max. 0,30 $.
- DOM in zwei Schritten:
  1. Zielprüfung im Harness über den DOM
  2. danach Anthropics `browser_toolset_20260801` für Claude, mit Messung gegen „nur Screenshots“
- Web-Demo mit Playwright und **Chromium** statt Firefox ESR.

**Verworfen:**
- A, weil Claude dabei Bilder und Thinking der Vorläufe verliert.
- C, weil es die Vorhersagbarkeit bricht und es das bei Anthropic auch nicht gibt.
- AT-SPI für Desktop jetzt: groß und unerprobt, kommt in M4.
- Firefox mit Playwright: DOM-Snapshot mit Refs unbelegt.

**Geplante Reihenfolge:**
1. Robustheit: Wartezeit, Backoff, Prompt
2. Chat
3. Playwright mit Chromium und DOM-Zielprüfung
4. `browser_toolset` mit A/B-Messung

## 2026-12-06 – Klicks im Demo-Video sichtbar machen, Demo-Oberfläche
**Problem:**
- Im Video `editor.mp4` sind die Klicks kaum zu erkennen.
- Der Click Agent soll wie eine Demo der großen Anbieter gezeigt werden.

**Recherche:** `researcher`, abgelegt in `docs/RECHERCHE-HARNESS.md`, Abschnitt G. Es gibt vergleichbare Demos. Unterscheidend ist die Kombination aus vorhersagbarem Harness, fairem Vergleich lokal gegen Claude und Test-first.

**Ansätze:**
- (a) Mauszeiger im Video: nur als Zusatz
- (b) Live-Overlay auf dem X-Display: **verworfen**, weil es die Screenshots des Agenten verfälscht
- (c) Nachbearbeitung aus `events.jsonl` (so macht es Warp)
- Live-Demo wie bei Anthropic: noVNC plus Bedienfläche

**Gewählt:** Demo-Oberfläche „wie bei Anthropic, mit Extras“:
- im Browser auf localhost
- links Aufgabe (Freitext, dazu Vorlagen für Bestellformular und Mousepad), Programmauswahl, Start und Stopp, Schritt-Log mit Begründung, Kosten und Budget, Ja/Nein-Knöpfe für Rückfragen
- rechts der Live-Bildschirm per noVNC, **nur ansehen**
- Klick-Ringe als Overlay in der Webseite, damit sie nicht in den Screenshots des Agenten landen

**Verworfen:**
- „Übernehmen“ wie bei OpenAI: Der Agent sähe fremde Änderungen, das widerspricht „vorhersagbar und begrenzt“. Kommt eventuell später als eigener Baustein.
- nur Vorlagen: weniger überzeugend in der Demo

Bei Freitext prüft der Harness kein Ziel, das Modell meldet „fertig“. Das Log kennzeichnet solche Läufe.

**Technik:** Laut Recherche fällt die Wahl auf x11vnc mit `-viewonly`, noVNC 1.7.0 als Tarball und Starlette mit uvicorn auf einem Port, inklusive WebSocket-Proxy. Die Seite ist nur über 127.0.0.1 erreichbar, dazu kommen eine Host- und Origin-Prüfung.

**Weitere Entscheidungen des Nutzers:**
- **Begründung:** Der System-Prompt verlangt einen Satz pro Aktion, ersatzweise gilt die Thinking-Zusammenfassung. Verworfen wurde, nur Thinking zu nutzen, weil es bei Haiku oft leer ist.
- **Stopp:** eigene Endursache `stopped_by_human`. Verworfen wurde, den Container hart zu beenden, weil es dann keinen sauberen Endzustand gibt.
- **Freitext:** Ergebnis „ungeprüft“ (`verified=false`). Verworfen wurde, das wie Erfolg zu behandeln, weil die Anzeige dann nicht ehrlich wäre.
- **Budget:** in der UI einstellbar, hart begrenzt auf höchstens 0,30 $.

**Spezifikation:** `docs/SPEC-DEMO-UI.md` 1.0. **Nächster Schritt:** test-writer, dann developer, dann verifier.

---

## 2026-12-06 – Erster Live-Lauf (Haiku 5.5, Aufgabe „editor“): zwei Befunde
**Ergebnis:** FEHLGESCHLAGEN/CRASH nach 2 Schritten, Kosten 0,0005 $. Die API nimmt `x-api-key` an (Spezifikation Client, 10.5).

**Befund 1:** Klick auf (640, 400) endete mit „xdotool: Zeitüberschreitung nach 10 s“.
- Ursache: Bei Xvfb steht der Zeiger nach dem Start genau dort. `mousemove --sync` wartet dann ewig auf eine Bewegung.
- Gewählt: `--sync` entfällt (Spezifikation Sandbox 1.1).

**Befund 2:** Danach kam 400 von der API.
- Mit einer Probe des Hauptagenten (etwa 0,05 Cent) bestätigt: `all content must be type text if is_error is true`.
- Damit ist die offene Frage aus Spezifikation Adapter, Abschnitt 6 geklärt.
- Ansätze:
  - Bild erst im nächsten erfolgreichen `tool_result`. Nachteil: Claude sieht den Bildschirm nach einem Fehler nicht.
  - Bild als eigener Block hinter den `tool_result`s. Die Probe hat das als gültig bestätigt.
- Gewählt: der eigene Block (Spezifikation Adapter 1.3). Grund: Claude sieht sofort, was nach dem Fehler auf dem Bildschirm ist.

**Weiter:** Test-first-Korrektur (test-writer, dann developer), danach erneuter Lauf „editor“.

**Zweiter Lauf nach der Korrektur:**
- Ergebnis: **ERFOLG/GOAL_MET** in 9 Schritten: Klick, Text tippen, Ctrl+S, Dialog bedienen, Pfad tippen, Finish.
- Verbrauch: 105.274 Eingabe- und 1.021 Ausgabe-Tokens, Kosten **0,0035 $**.
- `out/notiz.txt` enthält „Hallo BDS421“. Das Video `out/editor.mp4` ist 26,7 s lang.

---

## 2026-12-06 – Planänderung: schlanker Prozess für das Demo-Video
**Problem:** Es wird bald ein Demo-Video gebraucht, in dem der Click Agent mit Claude ein Programm so bedient, wie es geplant ist. Mit dem bisherigen Prozess (eigene Spezifikation pro Baustein, getrennte Commits für Tests und Code, Mutation Testing) wäre das in der verfügbaren Zeit nicht zu schaffen.

**Ansätze:**
- voller Prozess wie bisher
- schlank, aber Test-first
- Prototyp ohne Tests

**Entscheidungen des Nutzers:**
- **Prozess:** Schlank, aber Test-first.
  - Die Rollen und die Regel „Tests vor Code“ bleiben.
  - Tests und Code kommen pro Baustein in einen gemeinsamen Commit.
  - Statt eigener Spezifikationen gibt es kurze Abschnitte, gesammelt in `docs/SPEC-SANDBOX.md`.
  - Docker wird nur über einen e2e-Rauchtest geprüft.
  - **Kein Mutation Testing mehr.**
  - Grund: Zeit, bei weiterhin professionellem Code.
- **Programme:** eine Website (lokales Bestellformular in Firefox) und ein einfaches Desktop-Programm (Mousepad). (Später ersetzt durch Chromium und galculator.)
- **Ort des Harness:** komplett im Container (Xvfb, xdotool, ffmpeg).
  - Grund: Regel „nur Sandbox“. Der Host bleibt unberührt.
- **Modell:** nur Haiku 5.5. Grund: Kosten.
  - Budget pro Lauf: höchstens 0,30 $.
  - Vor jedem bezahlten Lauf fragt der Hauptagent.

---

## 2026-12-06 – Echter Client: .env laden und Live-Test
**Problem:** Der Adapter liest bewusst keinen Key. Für den ersten Live-Test braucht es einen echten Client und einen Weg, den API-Key aus `.env` zu laden.
**Ansätze:**
- Laden der `.env`:
  - pydantic-settings: geprüft, Key als `SecretStr`
  - python-dotenv: einfach, aber ohne Prüfung
  - nur die Umgebungsvariable: keine Abhängigkeit, aber unbequem
- Form des Live-Tests:
  - pytest-Test mit dem Marker `e2e`, nur manuell gestartet
  - eigenes Skript mit Ausgabe
  - beides
**Gewählt:** pydantic-settings und ein manueller pytest-e2e-Test. Grund: Die Code-Regel verlangt, Daten von außen mit Pydantic zu prüfen. Durch `SecretStr` taucht der Key in keinem Log auf. Der e2e-Test läuft nie automatisch, er kostet also nur Geld, wenn man ihn bewusst startet.
**Verworfen:** python-dotenv (keine Prüfung), Skript bzw. beides (mehr Aufwand ohne Nutzen für die erste Prüfung).
**Nächster Schritt:** Der `researcher` klärt die Details von pydantic-settings und SDK. Danach folgt die Spezifikation `docs/SPEC-CLAUDE-CLIENT.md`.

## 2026-12-06 – Pillow-ImageScaler umgesetzt
**Problem:** Umsetzung der Spezifikation und Bewertung der Mutanten.
- **Commits:**
  - `ee83319`: Doku, Spezifikation 1.1
  - `9fcedca`: Tests, Platzhalter und `pillow` 13.0.0, außerdem die Füll-Antwort im Property-Test des Adapters
  - `92d7e0a`: Umsetzung, Spezifikation 1.2
- **Eigene Festlegung des `developer`, übernommen:** Der Scaler prüft die Chunk-Längen selbst. Grund: Pillow liest bei einer zu großen Längenangabe einfach bis zum Dateiende und würde ein kaputtes PNG annehmen. Das steht als Spezifikation 7.7 drin. Die Warnungen werden nur lokal unterdrückt (7.8).
- **mutmut, erster Lauf:** 46 von 67 getötet (68,7 %). Der wichtigste Fund: Ohne `formats=["PNG"]` blieben die Tests grün, denn JPEG und andere Formate scheiterten nur zufällig an der Prüfung der Chunk-Längen. Es gab 8 echte Lücken: Formatbeschränkung, Grenzen der Chunk-Längen einschließlich einer Länge ≥ 2³¹ und Kompressionsstufe bzw. `optimize`. Der `test-writer` hat sie mit Tests geschlossen: ein winziges PPM bzw. PGM, Grenzfälle der Chunk-Längen und ein Byte-Vergleich mit einer Pillow-Referenz im selben Prozess.
- **mutmut, zweiter Lauf:** 54 von 67 getötet (**80,6 %**). Die restlichen 13 Mutanten sind äquivalent, nämlich `"png"` statt `"PNG"` und weggelassene Parameter, deren Standardwert gleich ist, oder sie betreffen nur Meldungstexte.
**Gewählt (Hauptagent):** Für `ImageScaleError(None)` gibt es keinen eigenen Test, weil Meldungstexte wie beim Adapter ausgenommen sind. Ein größeres BMP- oder GIF-Testbild kommt nicht dazu, weil es keinen weiteren Mutanten tötet.
**Ergebnis:** 164 Tests für den Scaler, Coverage von `image_scaler.py` 100 %, insgesamt 2736 Tests grün, mutmut 80,6 %.

## 2026-12-06 – ImageScaler: Spezifikation 1.1 (Rückfragen aus den Tests)
**Problem:** Beim Schreiben der 162 Tests hat der `test-writer` Lücken gefunden.
- Pillow 13 prüft die IDAT-CRC nicht.
- Ein PNG ohne `IEND` lädt fehlerfrei.
- Riesige Kopfdaten scheitern schon in `Image.open`.
- Offen war außerdem, ob jeder Fehler eine `__cause__` trägt.
**Gewählt (alles nach Empfehlung):**
- Keine eigene CRC-Prüfung. Die Spezifikation spricht jetzt von „kaputten komprimierten Daten“.
- Ein PNG ohne `IEND` wird akzeptiert, weil die Pixel vollständig sind.
- Bei der Bombengrenze von Pillow reicht `ImageScaleError`, ein eigener Leser für die Kopfdaten ist nicht nötig.
- Jeder Fehler trägt immer die Pillow-Ursache, außer bei der eigenen 8K-Grenze.
- Festlegung des Hauptagenten: Das Format der Maße in der Meldung ist frei, eine Testlaufzeit bis etwa 15 s ist in Ordnung.
**Verworfen:** eigene CRC- oder Chunk-Prüfung bzw. eigener IHDR-Leser, weil das mehr Logik bedeutet, ohne Nutzen für eigene Screenshots.
**Nächster Schritt:** Der `test-writer` ergänzt einen Test für ein PNG ohne `IEND`, danach folgt der `Tests:`-Commit.

## 2026-12-06 – Property-Test des Adapters rot (Testfehler)
**Problem:** Der Test `test_any_answer_yields_valid_action_or_expected_error` wurde nach der Pillow-Installation rot. Hypothesis hat zufällig eine Antwort mit `tool_use` `screenshot` gefunden. Der Adapter beantwortet sie laut Spezifikation intern und stellt einen zweiten Request. Der Test hatte aber nur eine Antwort vorbereitet. Der Fehler liegt im Test, nicht im Adapter. Hypothesis speichert den Fall, deshalb ist er seitdem jedes Mal rot.
**Gewählt:** Der `test-writer` gibt dem Test Füll-Antworten, wie es der Nachbartest bereits tut. Das geschieht zusammen mit den Scaler-Tests im `Tests:`-Commit.

## 2026-12-06 – Pillow-ImageScaler: Spezifikation 1.0
**Problem:** Der Adapter braucht eine echte Umsetzung von `ImageScaler`. Sie soll deterministisch, sicher gegenüber kaputten oder bösartigen PNGs und mypy-sauber sein.
**Recherche (`researcher`):**
- Pillow 13.0.0 vom 2026-10-16 schließt Sicherheitslücken, darunter GHSA-wqgw-9xfh-qf2g (eXIf-DoS in PNG), und bringt eigene Typen mit.
- Beim Speichern übernimmt Pillow still `icc_profile` und `transparency` aus `info`.
- Die Wheels nutzen seit 11.1 zlib-ng. Deshalb sind gleiche Bytes nur in derselben Umgebung belegbar.
- Die Computer-Use-Referenz von Anthropic skaliert mit ImageMagick, was Lanczos entspricht.
**Gewählt (alles nach Empfehlung):**
- Filter LANCZOS. Verworfen: MKS2021, zu neu; BICUBIC, weicher.
- Alpha wird verworfen. Verworfen: auf Weiß oder Schwarz legen, weil Screenshots ohnehin deckend sind.
- Bei abweichendem Seitenverhältnis wird gestreckt. Verworfen: einen Fehler werfen, weil `fit_image` für das Verhältnis zuständig ist und Rundung eine Toleranzregel bräuchte.
- Eigene Pixelgrenze 8K (7680 × 4320 Pixel als Produkt). Verworfen: Pillow-Standard, weil er nur warnt und schwer zu testen ist.
- Kaputtes Bild führt zu eigenem `ImageScaleError` und damit zu CRASH. Verworfen: `DecisionError`, weil dafür der Adapter geändert werden müsste und der Fehler in unserer Kette liegt, nicht beim Modell.
- Bei gleicher Größe wird trotzdem neu kodiert. Verworfen: Durchreichen, weil dann Metadaten und Modus von der Quelle abhängen.
- Determinismus wird nur für dieselbe Umgebung zugesagt. Verworfen: plattformübergreifend, weil das nicht belegbar ist.
- `compress_level` 6 (Standard). Das beeinflusst nur die Dateigröße, nicht die Tokens.
**Nächster Schritt:** [SPEC-IMAGE-SCALER.md](SPEC-IMAGE-SCALER.md) 1.0. Platzhalter und Abhängigkeit durch den `developer`, danach Tests durch den `test-writer`.

## 2026-12-06 – Nach dem Adapter: Reihenfolge und API-Key
**Problem:** Für den ersten Live-Test fehlen noch drei Teile: der Pillow-`ImageScaler`, der echte Client und der Live-Test selbst. Außerdem ist offen, wie der `ANTHROPIC_API_KEY` bereitgestellt wird.
**Ansätze:**
- Reihenfolge: (a) Scaler → Client → Live-Test, (b) Client und Live-Test zuerst, damit wir früh echte API-Fakten haben, (c) nur den Scaler bauen und dann neu entscheiden.
- Key: `.env`-Datei, Windows-Umgebungsvariable oder später entscheiden.
**Gewählt:** (a), weil Geld erst ganz am Ende fließt und jeder Schritt vorher ohne Kosten mit Fakes getestet wird. Key in einer `.env` im Projektordner: Die Datei steht in `.gitignore` und wird von gitleaks geprüft. Der Code liest den Key nur aus der Umgebung des Aufrufers.
**Verworfen:** (b), weil der Live-Test ohne Scaler nur unskalierte Bilder schicken könnte. Umgebungsvariable, weil danach ein Neustart nötig ist und der Key systemweit sichtbar wäre.

## 2026-12-06 – Claude-Adapter umgesetzt
**Problem:** Umsetzung der Spezifikation und Bewertung der Mutanten.
- **Commits:** `1630b5e` (Doku Spezifikation 1.0), `c856156` (Tests und Platzhalter, Abhängigkeit `anthropic==2.17.0`), `d69accd` (Spezifikation 1.2), `69886be` (Umsetzung `deciders/claude.py`).
- **mutmut:** 754 von 765 Mutanten getötet. Es gab weder Timeouts noch Mutanten mit dem Status „no tests“ oder „suspicious“. Die 11 Überlebenden:
  - **Echte Lücke (1):** Kein Test prüft, dass `bool` in `wait.duration` abgelehnt wird. Die Umsetzung macht das schon. Die Spezifikation wurde in Abschnitt 12.3 ergänzt, und der `test-writer` schließt die Lücke.
  - **Kleine Lücken (2):** ein leeres `detail` im Fehlerergebnis und eine riesige Zahl, bei der `float` überläuft. Diese Tests kommen mit dazu.
  - **Unwichtig (8):** Nur Meldungstexte ändern sich. Die Art des Fehlers bleibt `DecisionError`.
- **Eigene Festlegungen des `developer`, geprüft und übernommen:**
  - Der Adapter prüft Tastennamen gegen `KNOWN_KEYS`, weil `Key` das noch nicht tut.
  - Ein negativer Scroll-Betrag ist ein `DecisionError`.
  - Der Verlauf wird erst nach einer erfolgreichen Antwort übernommen. Ein API-Fehler ändert ihn also nicht.
  - API-Fehler werden mit `from None` geworfen, damit weder Key noch Request in einem Traceback stehen.
  - Eine Antwort, die nur aus Thinking besteht, bleibt im Verlauf und gilt als leer, also als `DecisionError`.
- **Laufzeit von mutmut:** etwa 30 Minuten für ein Modul unter Windows. Bei weiteren Modulen kann der manuelle Linux-Job in GitHub Actions helfen ([TEST-STRATEGIE.md](TEST-STRATEGIE.md)).
**Ergebnis:** 241 neue Tests, insgesamt 2510 grün, Coverage von `claude.py` 98 %, mutmut 98,6 %.

## 2026-12-06 – Nächster Baustein: Claude-Adapter (Grundentscheidungen)
**Problem:** Der nächste Baustein sollte laut Plan „Eskalation und Adapter“ sein. Die Eskalation (GUI-Owl → Sonnet → Mensch) braucht aber zwei Modelle, und GUI-Owl kommt erst in Meilenstein 3.
**Entscheidungen des Nutzers:**
- Als Nächstes kommt der **Claude-Adapter**, getestet mit aufgezeichneten Antworten, also ohne API-Kosten. Die Eskalation folgt in Meilenstein 3.
  Verworfen: Docker-Umgebung, Eskalation nur Claude → Mensch, Recorder als Datei.
- **Rohe Messages API** mit eigener Schleife. Die SDK-Typen werden höchstens zum Auslesen der Antworten genutzt.
  Verworfen: SDK-Treiberklasse mit Tool Runner (Beta), weil sie am Laufkern vorbeiliefe.
- **Thinking an.** Der Verlauf wird nur ergänzt, nie gekürzt (Doku-Empfehlung A1).
- **Zoom vorerst aus.** Grund: fairer Vergleich mit GUI-Owl, das kein Zoom hat, und etwa 410 Tokens weniger pro Request.
**Modellwahl:** Welches Claude-Modell für Computer Use am besten passt, hat eine `researcher`-Recherche geklärt, Details in `docs/RECHERCHE-HARNESS.md`, Abschnitt F.
- Kurzfassung: Anthropic nennt Opus 5.5 für Computer Use. Die Werte bei OSWorld 2.1 (Teilpunkte) und die Kosten pro Aufgabe mit 20 Schritten:

  | Modell | OSWorld 2.1 | Kosten pro Aufgabe |
  |---|---|---|
  | Fable 5.2 | 89 % | ~0,78 $ |
  | Opus 5.5 | 87 % | ~0,43 $ |
  | Sonnet 5.5 | 84 % | ~0,22 $ |
  | Haiku 5.5 | 72 % | ~0,01 $ |

- **Gewählt:**
  - **Sonnet 5.5** als Referenz und für die Messung. Grund: nur gut 3 Punkte hinter Opus bei halbem Preis, schneller, so im Briefing. Verworfen: Opus 5.5 und Sonnet mit Opus-Kontrolle.
  - **Haiku 5.5** für die Fehlersuche, etwa 1–2 Cent pro Aufgabe.
  - **Effort `medium`**, fest pro Lauf. Grund: Doku-Empfehlung für mehrschrittige Tool-Nutzung, weniger Thinking-Tokens. Verworfen: `high` und konfigurierbar.
- **Später (Meilenstein 3):** Als Fallback in der Eskalation ist Opus 5.5 vorgeschlagen. Ein Modellwechsel braucht dann einen neuen Gesprächsabschnitt mit Zusammenfassung, weil der Cache und die Thinking-Blöcke an das Modell gebunden sind.
- **Bildlimit über 20 Bilder:** kein Problem. Die zweite Recherche (`docs/RECHERCHE-CLAUDE-ADAPTER.md`) zeigt: Bis 3.000 px pro Seite ist man sicher, und unsere Bilder haben höchstens 1280×800.
**Weitere Entscheidungen des Nutzers zum Adapter** (nach der zweiten Recherche, jeweils die Empfehlung):
- **Ende und Rückfrage:** über eigene Tools `finish` und `ask_human`. Reiner Text wird zu `RequestInput`, nie zu Erfolg. Verworfen: Text per Schlüsselwort deuten.
- **API-Fehler nach Art trennen:**
  - Vorübergehende Fehler (429, 5xx, 529, Timeout) werden zu `DecisionError`.
  - Dauerhafte Fehler (400, 401, 403, 413) führen zu Absturz und damit `FEHLGESCHLAGEN`.
  - SDK-Retries aus, Timeout 90 s. (Die Retries wurden später auf 3 gesetzt, siehe Baustein 8.)
  - Verworfen: alles als `DecisionError`, SDK-Retries an.
- **`screenshot`-Aufruf** intern beantworten und höchstens einmal neu fragen. Verworfen: als Fehler werten.
- **Übrige Punkte nach Empfehlung:**
  - genau eine Aktion pro Antwort
  - Eingaben, die sich nicht abbilden lassen, als Fehler an Claude
  - 6 Member-Tools aus
  - Tests über einen Fake-Client und einen Integrationstest mit gemocktem HTTP-Transport
- **Ergebnis:** Entwurf `docs/SPEC-CLAUDE-ADAPTER.md` 1.0. Darin sind Hauptagent-Entscheidungen enthalten, die der Nutzer freigeben musste:
  - `ImageScaler` als eingesteckte Schnittstelle, Pillow-Umsetzung später
  - `refusal` → `RequestInput`
  - `model_context_window_exceeded` → Absturz
- **Freigabe:** Der Nutzer hat die Spezifikation 1.0 am 2026-12-06 freigegeben.
- **Nachtrag 1.1 (2026-12-06):** Beim Platzhalter fiel auf, dass das SDK auch 408 (`RequestTimeoutError`) und 499 (`ClientClosedRequestError`) kennt; die Spezifikation hätte sie als dauerhaft gewertet. Entscheidung des Nutzers: **vorübergehend** (`DecisionError`), weil es Zeitüberschreitungen bzw. Abbrüche sind wie der eigene Timeout. Verworfen: Lauf beenden (ein kurzer Netzhänger würde die Aufgabe abbrechen).
- **Nachtrag 1.2 (2026-12-06), offene Stellen aus den Tests:** Der Nutzer hat jeweils die Empfehlung gewählt.
  - Ein zweiter Screenshot verbucht die Kosten beider Requests. Verworfen: nur den letzten verbuchen, weil das Budget sonst zu niedrig geschätzt wird.
  - Eine leere Antwort kommt nicht in den Verlauf, und Leerraum gilt als leer. Verworfen: im Verlauf behalten, weil das Risiko eines Fehlers 400 besteht.
  - Koordinaten müssen ganze Zahlen sein; `10.0` ist erlaubt, `10.5` ist ein Fehler. Die Wartezeit darf eine Kommazahl sein. Verworfen: runden, weil der Klick dann an einer anderen Stelle landet.
  - Fehlertyp: der Klassenname aus dem SDK.
  - Details: Spezifikation, Abschnitt 12.

## 2026-12-06 – Koordinaten umgesetzt
**Ergebnis:** Tests + typisierter Platzhalter `01d3df6` (93 Tests, 75 rot) → Umsetzung `26d13d0` (2269 grün, Tests unverändert, `geometry.py` 100 % Coverage). mutmut nur für `geometry`: 107 Mutanten, 103 getötet, 4 überlebt (96,3 %). Überlebende: 2 äquivalent (`<=` → `<` in `fit_image`, bei Gleichheit gleiches Ergebnis), 2 Meldetext des Validators (Spezifikation verlangt dort keinen Inhalt). Kein echter Fehler.
**Problem unterwegs:** Der Tests-Commit scheiterte am mypy-Hook, weil das neue Modul fehlte. **Gewählt:** typisierter Platzhalter wie beim Laufkern (`91656d7`), Regel jetzt in `docs/TEST-STRATEGIE.md`. **Verworfen:** den Hook zu umgehen. Dabei fielen 3 mypy-Fehler in den Tests auf (Zuweisung auf frozen-Modelle), vom test-writer mit `# type: ignore[misc]` samt Begründung markiert.
**Nächster Schritt:** nächster Baustein laut `docs/RECHERCHE-HARNESS.md`, Abschnitt D: Eskalation und Adapter.

## 2026-12-06 – Koordinaten (Baustein 2): Grundentscheidungen
**Problem:** Das Modell nennt Punkte im verkleinerten Bild, ausgeführt wird in Bildschirmpixeln. Sonnet 5.5 lehnt zu große Bilder ab.
**Ansätze:** Umfang nur Umrechnung oder auch Bildgröße; Punkte außerhalb ablehnen oder an den Rand klemmen; feste Bildgröße (1024×768, 1280×720) oder „passt in“ mit erhaltenem Seitenverhältnis; GUI-Owl-Raum 0–1000 jetzt mit Parameter oder später.
**Gewählt (Nutzer):** Umrechnung + Bildgröße; ablehnen (Anthropic-Doku: nicht klemmen); passt in 1280×800, nie vergrößern, Höchstmaß als Parameter; GUI-Owl-Raum erst in Meilenstein 3. Grund: Die Bedeutung von 0–1000 ist unklar (README, Prompt und Referenzcode widersprechen sich) und erst mit dem echten Modell messbar. Später nötig: normierter Raum mit Skala-Parameter, ggf. `smart_resize` nachrechnen, Adapter. Vom Hauptagenten vorgeschlagen: Umrechnung Mitte auf Mitte mit ganzzahliger Rechnung (Hin und zurück exakt). Entwurf in `docs/SPEC-GEOMETRIE.md`, freigegeben am 2026-12-06.
**Rückfragen des test-writer (Nutzer: alle Empfehlungen, Version 1.1):** Meldung von `to_image` nennt die Bildschirmgröße; Vorbehalt „bis auf max(1, …)“ gestrichen (begrenzende Seite trifft das Höchstmaß exakt); `max_size` ist `ImageSize`.
**Nächster Schritt:** Test-first: test-writer → Tests-Commit → developer → verifier.

## 2026-12-06 – Spezifikation 3.3 umgesetzt, mutmut abgeschlossen
**Ergebnis:** Tests `9bad8dc` (16 rot) → Runner `a357c27` (2176 grün, Tests unverändert, Coverage 99 %, runner.py 98 %). Neuer voller mutmut-Lauf (leeres `mutants/`, 18 min): 679 Mutanten, 622 getötet, 2 Timeout, 55 überlebt, 0 „no tests“, 0 „suspicious“, Score 91,9 %.
**Bewertung der Überlebenden:** Die 50 aus dem letzten Lauf sind unverändert eingeordnet (Meldetexte, `None` statt `False`, Startwerte, unerreichbare Schutzprüfungen wie `_decided_action` `or`→`and`). Die 5 neuen sind äquivalent: Startwerte von `_pending_usage`/`_confirm_reason` (werden vor dem Lesen gesetzt) und drei Mutanten in `_record` rund um das Zurücksetzen von `_pending_usage` (`_on_decide` setzt es zu Beginn jedes Schritts zurück, gelesen wird es nur im Zustand DECIDE). Score sinkt leicht, weil getötete Mutanten des entfernten festen Bestätigungstexts wegfallen. Kein echter Fehler.
**Gewählt:** mutmut für den Laufkern abgeschlossen; keine `# pragma: no mutate`-Markierungen (die Bewertung steht hier).
**Nächster Schritt:** Koordinaten (`domain/geometry.py`).

## 2026-12-06 – Tests gegen überlebende Mutanten
**Ergebnis:** 51 neue Tests (2090 → 2141, alle grün; nur Ergänzungen, kein Produktionscode). mutmut danach: 626 getötet, 2 Timeout, 50 überlebt (Score 92,6 %). Die 50 sind bewertet: 26 bewusst akzeptiert (`XX`-Rahmen um unveränderten Text), 22 äquivalent (z. B. `None` statt `False`, Startwerte, die vor dem Lesen neu gesetzt werden, unerreichbare Schutzprüfungen), 2 unwichtig (Freitext `detail`). Kein echter Fehler im Produktionscode.
**Offene Spezifikationsfragen (test-writer):** (1) Usage aus `DecisionError`, `RequestInput` und `Finish(failure)` wird verbucht, aber nicht aufgezeichnet – Kosten pro Lauf so nicht aus der Aufzeichnung rekonstruierbar. (2) Welchen `fingerprint`/`action` trägt ein `RecordedEvent` (getestet: aktuelle Beobachtung, Aktion des Schritts). (3) `HumanGate.confirm` bekommt einen festen Text statt `Confirm.reason` der Policy. (4) Spezifikation sagt noch „reason/detail nicht geprüft“ – Schlüsselwort-Prüfung nachtragen.
**Gewählt (Nutzer):** (1) jede verbuchte Usage genau einmal aufzeichnen, ohne Angabe `None`; damit ist auch die alte Frage `None` vs. `Usage()` entschieden. (2) Der Mensch sieht bei der Bestätigung den Grund der Policy. (3) und (4) festgeschrieben. Alles als Spezifikation 3.3, Punkte 17–20; Umsetzung Test-first. Nachfragen des test-writer (Nutzer, alle Empfehlungen): `Usage()` wird aufgezeichnet; Absturz in `decide` verbucht nichts; Summen-Garantie nur ohne Recorder-Ausfall; Ereignisse aus VERIFY tragen die ausgeführte Aktion, aus OBSERVE `None`; nach Absturz von `observe` in VERIFY `fingerprint=None`.

## 2026-12-06 – Erster voller mutmut-Lauf über den Laufkern
**Ergebnis:** 678 Mutanten in 32 min (4 Prozesse): 533 getötet, 5 Timeout (gelten als erkannt), 140 überlebt, 0 „no tests“, 0 „suspicious“. Mutation-Score 79 %. Die Zuordnung Test → Funktion ist gesund (46 Funktionen); Sperre M1 in Commit `60faf31`.
**Überlebende, gruppiert:** (1) Meldetexte (ca. 49: policy, normalize_chord, runner, state_machine) – geprüft wird die Ausnahme, nicht der Wortlaut. (2) Runner-Interna (ca. 85) – z. B. `goal_check(None)` statt Aufgabe, `observation = None` im aufgezeichneten Ereignis: Fakes ignorieren Argumente, Tests prüfen den Inhalt der Aufzeichnung nicht vollständig. (3) Budget (4): `add_human_wait` summiert nicht (`+=` → `=`) – echte Lücke. (4) Policy.check (3).
**Gewählt (Nutzer):** Lücken bei Budget und Runner schließen (Summen, vollständiger Inhalt der Aufzeichnung, Fakes merken sich Argumente); Meldetexte nur im Kerninhalt prüfen (Schlüsselwort wie Regel oder Grenzwert, nicht der ganze Satz), damit Umformulierungen keine Tests brechen. Danach erneuter mutmut-Lauf.

## 2026-12-06 – Ursache „no tests“ bei mutmut gefunden
**Problem:** mutmut zeigte „<no tests>“ für Funktionen hinter Pydantic-Validatoren und `record/memory.py`.
**Ursache (researcher, am Code von mutmut 3.10.0 belegt, vom Hauptagenten nachgeprüft):** Ein Fehler in mutmut: `mutmut print-time-estimates` leert die Zuordnung Test → Funktion in `mutants/mutmut-stats.json` (`_cleanup_stale_stats`, `__main__.py:442`/`886`, weil `current_function_hashes` nur bei `mutmut run` gefüllt wird). Pydantic, `.pth`-Datei, Windows und Hypothesis sind nicht die Ursache. Der Probelauf selbst hatte Tests.
**Exit 35 („suspicious“):** Absturz außerhalb der Tests. Wahrscheinlich bauen vier Testmodule schon beim Import ein `Task`, und der Mutant lässt das scheitern (fachlich getötet).
**Abhilfe-Optionen:** `mutants/` löschen und neu laufen lassen; `print-time-estimates` meiden (Doku, ggf. `guard.py`); Tasks in Tests von Modulebene in Fixtures verschieben (test-writer); Test auf den Text der Fehlermeldung.
**Gewählt (Nutzer):** alle Empfehlungen: Doku + Sperre in `guard.py` (Test-first), Tasks in Fixtures (test-writer), Test auf den Meldungstext, voller Lauf erst nach den Umbauten. Sonderfälle der Sperre M1 (Optionen, Interpreter-Namen, `&`, Groß-/Kleinschreibung, `show print-time-estimates` erlaubt) nach Empfehlung des test-writer übernommen.

## 2026-12-06 – mutmut-Probelauf auf `domain/task.py`
**Ergebnis:** Lauf funktioniert nativ (34 s, 3 Mutanten in `_only_executable`): 0 getötet, 2 überlebt (Text der Fehlermeldung wird nicht geprüft), 1 „suspicious“ (`in` → `not in`, Abbruch außerhalb eines Tests). Projekt gesamt 678 Mutanten, grob geschätzt 18 min mit 4 Prozessen.
**Problem:** mutmut ordnet Funktionen, die nur über Pydantic-Validatoren oder beim Import laufen (`task._only_executable`, `actions.normalize_chord`/`normalize_key`, `record.memory`), keine Tests zu („no tests“). Ein voller Lauf würde diese Mutanten nicht prüfen und die Testqualität falsch darstellen.
**Gewählt (Nutzer):** Ursache jetzt klären (`researcher`), danach voller Lauf.

## 2026-12-06 – Mutation Testing unter Windows
**Problem:** mutmut 3.10 brach ab; der `verifier` vermutete fehlendes `os.fork`.
**Recherche (`researcher`):** Seit mutmut 3.9.0 (2026-11-28, PR #640) läuft mutmut nativ unter Windows mit `spawn` (langsamer, nur Wanduhr-Timeout). Der echte Abbruch: mutmut führt die Tests in einer Kopie (`mutants/`) aus, in der `.claude/hooks` fehlt, also scheitert `tests/hooks/test_guard.py`. Alternativen: WSL, Docker, Linux-Job in GitHub Actions (Free: 12 USD/Monat Guthaben für private Repos), cosmic-ray (gepflegt, aufwendiger), mutatest (verwaist seit 2022).
**Gewählt (Nutzer):** nativ unter Windows mit `[tool.mutmut]` (nur Laufkern mutieren und testen), zuerst Probelauf auf `domain/task.py` zum Messen; bei zu langer Laufzeit zusätzlich CI-Job. **Verworfen (vorerst):** WSL (unnötig), Docker (mehr Aufwand), cosmic-ray.
**Außerdem erledigt:** Kommentare an den 5 `except Exception` in `core/runner.py`; 2 Tests für `DecisionError` ohne `usage` (Zweig jetzt abgedeckt). Offen aus dem Test: Welche `usage` trägt das `RecordedEvent` bei `DecisionError` ohne `usage` (`None` oder `Usage()`)? Spezifikation legt es nicht fest. (Entschieden im Eintrag „Tests gegen überlebende Mutanten“.)

## 2026-12-06 – Laufkern grün und committet
**Ablauf:** `test-writer` (3.1, dann 3.2) → `developer` Platzhalter → `verifier` „Tests:“-Commit `91656d7` → `developer` Implementierung → `verifier` Commit `9327fbd`. Tests unverändert (`check_tests_unchanged.py` Exit 0).
**Entwurf:** Übergangstabelle als Daten; Runner mit einer Methode pro Zustand; Ereignis wird aufgezeichnet, bevor der Zustand wechselt (fail closed, 11.15); Ausgang wird vor dem Aufzeichnen festgehalten (11.14); Schleifenerkennung intern in `core/_loop.py`.
**Problem Mutation Testing:** mutmut 3.10 läuft auf nativem Windows nicht (kein `os.fork`; Statistiklauf bricht an `tests/hooks/test_guard.py` ab). Nicht umgangen, Weg siehe Eintrag „Mutation Testing unter Windows“.
**Ergebnis:** 1946 Tests grün, Coverage `src/click_agent` 99 % (runner.py 98 %: zwei unerreichbare Schutzpfade, ein erreichbarer Zweig `DecisionError` ohne `usage` ungetestet).

## 2026-12-06 – `RunnerDeps` als Dataclass statt Pydantic-Modell
**Problem:** Beim Anlegen der Platzhalter scheiterte `RunnerDeps` als Pydantic-Modell (`SchemaError`), weil die Felder Protocol-Typen sind (`Decider`, `Environment` …), die Pydantic nicht validieren kann.
**Ansätze:** `@dataclass(frozen=True)`; Pydantic mit `arbitrary_types_allowed` (prüft dann nichts, nur Schein-Validierung); Protocols `runtime_checkable` machen (prüft nur Methodennamen, nicht Signaturen).
**Gewählt (Nutzer):** Dataclass, in der Spezifikation (Abschnitt 2, Typ-Konventionen) als Ausnahme festgehalten. Grund: Bausteine sind Objekte mit Verhalten, keine Daten; die Typprüfung übernimmt mypy. **Verworfen:** die beiden Pydantic-Varianten (Validierung ohne echten Nutzen).

## 2026-12-06 – Commit „Tests:“ scheitert an Import-Sortierung und Zeilenenden
**Problem:** Doku-Commit `7f1f8f5` ging durch, der Commit mit Tests und Platzhaltern scheiterte im pre-commit an `ruff check` (I001 in 9 Testdateien) und `mixed-line-ending` (6 Dateien mit CRLF, vom Hook auf LF korrigiert).
**Ursache:** ruff erkennt eigene Pakete daran, ob das Modul existiert. Beim Schreiben der Tests fehlten `click_agent.core`/`.domain`, also wurden ihre Imports als Drittanbieter sortiert; mit den Platzhaltern kippte die Einstufung. Ein Test-first-Problem, das sich jeden Zyklus wiederholt hätte.
**Gewählt (Hauptagent, mechanisch):** `known-first-party = ["click_agent"]` in `pyproject.toml` (erzwingt eine stabile Sortierung), Tests einmal per `ruff --fix --select I` durch den `test-writer` neu sortiert (nur Import-Zeilen). **Verworfen:** Tests per Hand durch den Hauptagenten ändern (Rollenregel).
**Zeilenenden:** `.gitattributes` erzwingt bereits `* text=auto eol=lf` (Repo bekommt immer LF). Der Hook `mixed-line-ending` bemängelt nur die Arbeitskopie (vom `developer` mit CRLF geschrieben) und korrigiert sie selbst; danach neu stagen. Keine neue Regel nötig.

## 2026-12-06 – Laufkern: Tests für 3.1 ergänzt, Spezifikation 3.2
**Problem:** Der `test-writer` hat die Tests für 3.1 (Punkte 10–13) ergänzt (rot nur wegen fehlender Module, ruff grün) und drei offene Fragen gemeldet: Wann steht der Ausgang bei einem Recorder-Ausfall am Schrittende fest? Wird nach einem Ausfall beim Aufzeichnen von `DECIDED`/`ALLOW` noch ausgeführt? Gibt es `loop_detected`, wenn `observe` in `VERIFY` abstürzt?
**Ansätze:** (1) Ergebnis bleibt / immer `crash` / offen lassen; (2) fail closed festschreiben / Ausführung erlauben; (3) `executed` / `loop_detected`.
**Gewählt (Nutzer):** jeweils die Empfehlung: Ausgang steht fest, sobald der Baustein geantwortet hat; fail closed festgeschrieben; ohne Fingerprint keine Schleife (`executed`). Grund: gleiche Logik wie „executed bleibt“, vorhersagbarer Agent, nichts ausführen, was nicht protokolliert ist. **Verworfen:** „immer crash“ (verwirft ein bekanntes Ergebnis), „offen lassen“ (unbestimmtes Verhalten).
**Umgesetzt:** Spezifikation 3.2 (Abschnitt 11, Punkte 14–16). Nachfrage des `test-writer`: Recorder-Ausfall beim Aufzeichnen von `LOOP_DETECTED` → **Gewählt (Nutzer):** `loop_detected` bleibt (Schleifenerkennung zählt als Baustein, der geantwortet hat), in Punkt 14 ergänzt. **Verworfen:** `executed`. Tests danach auf 3.2 verschärft, keine Ausgangs-Alternativen mehr.
**Randfälle aus der Nachrunde des `test-writer` (2026-12-04):** Tests an Spezifikation 3 angepasst (969 bestehende Tests grün), 5 Randfälle gemeldet. **Gewählt (Nutzer):** als Spezifikation 3.1 übernehmen (Abschnitt 11, Punkte 10–13), mit kurzer Test-Ergänzung. Die Laufkern-Tests wurden erst zusammen mit den Platzhalter-Modulen committet (mypy).
**Nächster Schritt:** `test-writer` verschärft die Tests auf 3.2 → `developer` Platzhalter → `verifier` Commits (Doku, dann „Tests:“).

## 2026-12-04 – Kontextlimit, Compaction und Übergaben bei Subagents
**Problem:** Die Qualität von Claude sinkt bei sehr langem Kontext; Subagents sollen ein Limit bekommen, vorher kompaktieren und für einen Nachfolger eine Übergabe hinterlassen.
**Recherche:** [RECHERCHE-KONTEXT.md](RECHERCHE-KONTEXT.md). Eine feste 200k-Grenze ist nicht belegt, ein allmählicher Qualitätsverlust schon. Subagents haben eigene Fenster und eigene Compaction; ein Token-Limit gibt es nicht, harter Stopp nur über `maxTurns`.
**Gewählt (Nutzer):** in den Agent-Definitionen `maxTurns` und Pflicht-Übergabebericht (Status fertig/pausiert/blockiert, 9 Abschnitte); nur `maxTurns`, kein experimenteller Kontext-Hook; Übergaben in `.claude/handoffs/` (gitignored). **Verworfen:** Kontext-Hook über das Transkript (undokumentiertes Format), Übergaben versioniert in `docs/`.
**Umgesetzt:** Agent-Definitionen ergänzt, `.gitignore` erweitert. Abweichung vom Vorschlag: `maxTurns` höher als vom `researcher` geschätzt, weil seine eigene Recherche schon 59 Schritte brauchte.
**Offen:** Live-Test der Kompaktier-Hooks und der Vererbung der Grenze; `SubagentStop`-Hook zur Prüfung der Berichte als eigener Test-first-Baustein.

## 2026-12-04 – Harness-Recherche und Laufkern-Spezifikation
**Ergebnis:** [docs/RECHERCHE-HARNESS.md](RECHERCHE-HARNESS.md), recherchiert vom `researcher`, Schwerpunkt Click-Agent-Harness.
**Wichtigste Punkte:** Bei Sonnet 5.5 keine Screenshots clientseitig kürzen; neues `computer_toolset_20260801` lehnt zu große Bilder ab und kostet etwa 4,5k Tokens pro Request; UI-TARS-desktop archiviert; GUI-Owl-Referenzcode fehlerhaft, nur Prompt und Schema übernehmen; Papers 2026 stützen Erwartungsprüfung, harten Schleifenfilter und „DONE nur nach Endzustandsprüfung“.
**Empfehlung des `researcher`:** eigener Kern, übernommene Teile (Hybrid). Erster Baustein: Laufkern (Zustandsmaschine, Budgets, Loop-Detector, Policy, Runner) mit Fakes.
**Gewählt (Nutzer):** Eigener Kern mit übernommenen Teilen (Hybrid). Rückfragen und Bestätigungen in Meilenstein 1 nur über die CLI, Web-UI später.
**Kostenschätzung (Preise Stand 2026-11-03, laut claude-api-Referenz):** Sonnet 5.5 kostet 2 $ Input, 10 $ Output, 0,10 $ Cache-Read pro 1 Mio. Tokens; Haiku 5.5 kostet 0,10 $ / 0,50 $. Ein Lauf mit 20 Schritten kostet mit Caching etwa 0,20–0,35 $, ohne Caching etwa 1 $. Messreihe nur mit Sonnet (5 Abläufe × 20 Läufe): etwa 20–35 $.
**Ziel für die Ausführung durch Dritte:** Kein Claude Code nötig. Lokal reicht Docker, Python/uv und ein GUI-Owl-Endpoint (GPU). Für Sonnet oder hybrid kommt ein Anthropic-API-Key dazu. Schnellstart mit `docker compose` und `.env.example` in der README.
**Budgets (Nutzer bestätigt):** 30 Schritte, 0,50 $, 5 Minuten pro Lauf, Schleifenerkennung nach 3 gleichen Aktionen.
**Neue Regel (Nutzer):** Bei Unklarheit immer zuerst den Nutzer fragen, statt selbst zu entscheiden. Steht in der CLAUDE.md unter „Kommunikation und Pflege“. Technisch nicht erzwingbar (Verhalten im Gespräch), deshalb nur als Text.
**Laufkern geklärt (Nutzer):** erster Baustein ohne Eskalation; irreversible Aktionen werden pro Aufgabe festgelegt (Bestätigungsregeln); Schleife → `BRAUCHT_INPUT`; Code-Regel zum Screenshot-Verlauf auf „pro Modell im Adapter“ geändert.
**Gegenlesen durch den `Plan`-Agenten:** 8 kritische, 11 wichtige, 8 kleine Befunde, u. a. Schrittgrenze doppeldeutig, Strg+Enter umgeht eine Enter-Regel, Ausgänge der History fehlen. Klarstellungen eingearbeitet (Version 2).
**Entscheidungen des Nutzers dazu:** strenge Tastenregeln (Teilmenge, feste Liste) ja; `Finish(success)` darf trotz Budget-Überschreitung noch geprüft werden (Abweichung von der Empfehlung); Fehler im Bestätigungsdialog = Ablehnung; Token-Limit optional (code.md angepasst), fehlerhafte Antworten zählen ins Kostenbudget. **Nicht angekreuzt:** Steuerzeichen sperren, Scrollen in Zonen bestätigen, Bildschirmgröße prüfen. Nach Rückfrage: alle drei aufgenommen.
**Freigabe:** Spezifikation Version 2 vom Nutzer freigegeben, Doku-Commit `86cf260`.
**`test-writer`:** 870 Tests in 10 Dateien, rot nur wegen fehlender Module. Zur Kontrolle hat er eine Referenzimplementierung im Scratchpad gebaut (870 grün, 12 eingebaute Fehler erkannt). Sie wurde auf Wunsch des Nutzers gelöscht, damit der `developer` sie nicht sieht.
**Problem:** pre-commit (mypy über tests/) blockiert den Commit roter Tests, weil die Module fehlen. **Gewählt (Nutzer):** Der `developer` legt typisierte Platzhalter-Module an (nur Signaturen, `NotImplementedError`), Commit zusammen mit den Tests wie in Runde 1 (`330fbf8`). **Verworfen:** `SKIP=mypy` (weicht die erzwungene Regel auf).
**Spezifikation Version 3 (Nutzer: alle 9 Vorschläge übernehmen):** 9 Lücken aus dem Bericht des `test-writer` geklärt (Abschnitt 11). Nächster Schritt: kurze Nachrunde des `test-writer`, dann Platzhalter durch den `developer`, dann Commit über den `verifier`.

## 2026-12-04 – Keine dritte Guard-Runde, weiter mit Harness-Recherche
**Problem:** Nach Runde 2 sind noch Umgehungen des Guards offen (`timeout`, Backticks, `{ }`, Funktionen, `source`, `Start-Process`).
**Ansätze:** dritte Runde jetzt oder später.
**Gewählt (Nutzer):** Keine dritte Runde. Grund: Die Lücken treten nur bei absichtlicher Umgehung auf, pre-commit und CI fangen sie zusätzlich ab, und das eigentliche Projekt hat noch keinen Code. Die Lücken bleiben als bekannte Grenze in `docs/HARNESS-REGELN.md`.
**Nächster Schritt:** Harness-Recherche mit Schwerpunkt Click-Agent-Harness durch den `researcher` (siehe voriger Eintrag).

## 2026-12-03 – Guard-Hook live (erster vollständiger Test-first-Durchlauf)
**Ablauf:**
1. Spezifikation `docs/HARNESS-REGELN.md` (Hauptagent).
2. `test-writer` (Opus) schreibt 564 Tests, rot.
3. `verifier` committet die Tests (`330fbf8`).
4. `developer` implementiert, alle Tests grün, Tests unverändert.
5. `verifier` prüft und committet (`eef1bd3`).

**Live geprüft:**
- Ein Write des Hauptagenten nach `src/` wird mit D1 blockiert.
- `git commit --no-verify` wird in Bash und PowerShell mit G2 blockiert.
- Beim Hauptagenten fehlt `agent_type`. Damit ist die Annahme aus der Recherche bestätigt.

**Problem unterwegs:** Der pre-commit-Hook verlangte grüne Tests schon beim Commit, Test-first braucht aber einen Commit mit roten Tests. **Gewählt:** pytest läuft jetzt beim Push (`pre-push`), ruff und mypy weiter beim Commit.
**Befunde des `verifier`:** Verschachtelte Shells (`bash -c`, `eval` usw.), die Abkürzungen `--ha` und `--for` und ein Fehlalarm bei Heredocs waren nicht abgedeckt.
**Runde 2 (Entscheidung des Nutzers):**
- Ablauf: Spezifikation, 405 Tests (`d2e4b81`), Implementierung in drei Modulen (`c99af51`).
- Alle Lücken aus Runde 1 sind geschlossen. Neu ist G4: Unprüfbare Befehle wie kodierte Befehle, `curl | bash` oder offene Anführungszeichen werden blockiert. Heredocs gelten als Daten.
- Der Guard-Code liegt jetzt in drei Dateien, deshalb musste der Nutzer die Änderungen am Guard bestätigen (C1).
- Noch offen (Gegenprobe des `verifier`): `timeout`, Backticks, `{ }`, Funktionen, `source`, `Start-Process`. Sie stehen als bekannte Grenze in `docs/HARNESS-REGELN.md`.
**Ergebnis:** insgesamt 969 Tests grün.

## 2026-12-03 – Determinismus: Was heißt „deterministischer Click Agent“?
**Problem:** Der Agent soll keine fremde Aufgabe ausführen, keine Tokens endlos verbrennen und bei Unsicherheit zurückfallen, z. B. auf eine Rückfrage beim Menschen.
**Einordnung:**
- Streng deterministisch heißt: gleiche Eingabe, gleiche Ausgabe. Das schafft ein LLM nicht garantiert, auch nicht mit Temperatur 0.
- Gemeint ist deshalb **vorhersagbar und begrenzt**. Der Harness drumherum ist deterministisch, das Modell nur ein Baustein darin.
- Die Rückfrage beim Menschen gehört dazu. Für „ich weiß nicht weiter“ ist eine feste Reaktion definiert, statt dass das Modell improvisiert.

**Gewählt (Nutzer):**
- **Endliche Zustandsmaschine:** Jeder Lauf endet in genau einem von vier Endzuständen: `ERFOLG` (Endzustand geprüft), `BRAUCHT_INPUT` (Rückfrage), `FEHLGESCHLAGEN`, `ABGEBROCHEN` (Budget).
- **Harte Budgets** für Schritte, Tokens, Kosten und Zeit, dazu eine Schleifenerkennung.
- **Aufgabenbindung:** Eine Policy prüft jede Aktion gegen Aufgabe und Allowlist, bevor sie ausgeführt wird (siehe Sicherheit).
- **Eskalation:** Replay (voll deterministisch) → GUI-Owl → Sonnet → Mensch.
- **Varianz senken:** Temperatur 0, feste Modellversion und Seed (vLLM).

**Tests:** Property-based bzw. zustandsbasiert (Hypothesis): Jeder Lauf terminiert in einem der vier Endzustände, Budgets werden nie überschritten, und keine Aktion außerhalb der Policy wird ausgeführt.

## 2026-12-03 – Harness-Pflege (Reddit-Thread „57 papers“, ausgewertet vom `researcher`)
**Material:** Reddit-Thread aus r/ClaudeAI und die ausführliche Fassung von Marmelab („The State Of AI Harness Engineering 2026“, 24.09.2026).
**Kernaussagen, belegt:**
- Die Instruktionsdatei bleibt kurz und dient als Inhaltsverzeichnis (OpenAI, 11.02.2026).
- Regeln werden durch Hooks, Linter und CI erzwungen statt nur als Prosa.
- Wenige, breite Tools statt vieler kleiner.
- Regeln regelmäßig pflegen und überflüssige streichen.

**Zahlen aus dem Thread, korrigiert:**
- „6x“ heißt 12 % gegen 2 % bei 50 Aufgaben, also 6 gelöste Aufgaben gegen 1.
- Vercel: n = 5 Aufgaben, Tokens −37 %. „Mehr als halbiert“ stimmt nicht, 724 → 141 s war nur der schlechteste Einzelfall.
- „4–16 %“ misst, wie viele Regeln eine technische Kontrolle *haben könnten*, nicht wie viele wirken.

**Gefunden im eigenen Setup:**
- Fast alle Regeln waren nur Prosa.
- Die CLAUDE.md hatte 322 Zeilen.
- Regeln standen mehrfach an verschiedenen Stellen.

**Entscheidung des Nutzers (2026-12-03):** alle Vorschläge umsetzen, dazu der Grundsatz **„erzwingen statt beschreiben“**: Regeln werden technisch durchgesetzt, Dateien sollen eindeutig referenziert sein, damit nicht gesucht oder die falsche Datei geöffnet wird.
**Umgesetzt:**
1. Git-, Test- und Rollenregeln als Claude-Code-Hook `.claude/hooks/guard.py` (Spezifikation in `docs/HARNESS-REGELN.md`, Tests vom `test-writer`) und als Prüfskript für unveränderte Tests.
2. pre-commit (ruff, mypy, pytest, gitleaks, kein Commit auf main) und CI-Job „Checks“ vor dem bezahlten Gate.
3. `CLAUDE.md` von 322 auf ca. 80 Zeilen gekürzt (Inhaltsverzeichnis plus harte Regeln). Die Details stehen in `docs/PROJEKT.md`, die Code-Regeln in `.claude/rules/code.md` (lädt nur bei Code-Dateien). Ein Prüfskript erzwingt ≤ 200 Zeilen und gültige Verweise.
4. Pflege-Checkliste `docs/HARNESS-PFLEGE.md`.

**Zum Vorschlag `@`-Import:** Laut Claude-Doku sparen `@`-Importe keine Tokens, die Datei wird bei jedem Start komplett geladen. Deshalb kommt nur in die CLAUDE.md, was immer gebraucht wird. Alles andere ist verlinkt oder liegt in `.claude/rules/` mit Pfadfilter. Das Prüfskript stellt sicher, dass jeder Verweis auf eine existierende Datei zeigt.
**Kontext (Nutzer, 2026-12-03):** Ab 100.000 bis 200.000 Tokens sinkt die Qualität der Antworten. Deshalb werden Sitzungen früh kompaktiert.

## 2026-12-03 – Recherche über den `researcher` statt aus dem Gedächtnis
**Problem:** Claude hat die Frage „mypy, pyright oder ty?“ aus dem Trainingswissen beantwortet, das bis Mitte 2026 reicht. Der aktuelle Stand (z. B. die Reife von ty) war damit unsicher.
**Gewählt (Nutzer):** Bei Fragen, die Claude nicht sicher beantworten kann, wird der `researcher` gestartet. Material des Nutzers (z. B. Reddit-Diskussionen) geht ebenfalls an den `researcher`, der daraus ein Fazit und Tipps für das Agentic Coding und das Projekt ableitet. Die Regel gilt global für alle Projekte des Nutzers.
**Erster Einsatz:** Vergleich der Type Checker mypy, pyright und ty (Ergebnis im Eintrag „Keine Typfehler“).

## 2026-12-03 – Keine Typfehler
**Problem:** Python prüft Type Hints zur Laufzeit nicht. Typfehler fallen sonst erst beim Ausführen auf.
**Gewählt (Nutzer):** Es darf keine Typfehler geben.
**Umsetzung:** `mypy --strict` über das ganze Paket als Pflicht in pre-commit, CI und beim `verifier`. Pydantic validiert alle Daten von außen. `# type: ignore`, `Any` und `cast` nur mit Fehlercode und Begründung. Regeln in den Agenten `developer`, `test-writer` und `verifier` sowie in `docs/TEST-STRATEGIE.md`. Konfiguration und CI-Job kommen in Meilenstein 1, weil es noch kein Python-Paket gibt.
**Recherche (`researcher`, 2026-12-03):** mypy 2.4.1, basedpyright 1.40.2 und ty 1.1.0 verglichen.
- **ty** ist erst seit dem 01.12.2026 stabil. Es hat keinen Strict-Schalter, erzwingt keine Annotationen, und Minor-Releases dürfen neue Fehler bringen.
- **basedpyright** ist am strengsten, meldet aber viele Fehlalarme bei Bibliotheken ohne Typen und bei Pydantic.
- **mypy** hat ein klares `--strict`, ein offizielles Pydantic-Plugin und ist am weitesten verbreitet.

**Gewählt:** mypy bleibt. **Verworfen (vorerst):** ty; wird später als zusätzlicher, unverbindlicher CI-Check erwogen. Details zur Umsetzung stehen in `docs/TEST-STRATEGIE.md`.

## 2026-12-03 – Test-first, alle Testarten
**Problem:** Wenn KI Tests nach dem Code schreibt, sind sie oft auf die Implementierung zugeschnitten und prüfen nichts Wesentliches.
**Gewählt (Nutzer):** Alle sinnvollen Testarten. Tests entstehen **vor** dem Code.
**Umsetzung:** Test-first allein reicht nicht, wenn derselbe Agent danach den Code schreibt und die Tests anpassen darf. Deshalb getrennte Rollen: neuer Subagent `test-writer` (kennt die Implementierung nicht), Tests als eigener Commit, `developer` darf Tests nicht ändern, `verifier` prüft per Diff, dass die Tests unverändert sind, und misst die Teststärke mit Mutation Testing (`mutmut`). Testarten und Werkzeuge in `docs/TEST-STRATEGIE.md`.
**Verworfen:** visuelle Regressionstests der eigenen Oberfläche und Lasttests (nicht relevant).

## 2026-12-03 – Arbeit über Subagents statt im Hauptagenten
**Problem:** Der Hauptagent soll nicht selbst entwickeln, recherchieren und verifizieren. Spezialisierte Subagents sollen das mit passenden Skills übernehmen.
**Gewählt (Nutzer):** Drei Subagents (global für alle Projekte): `researcher` (Recherche vor dem Programmieren, nur lesen), `developer` (Code nach TDD bzw. systematischem Debugging, kein Commit oder Push) und `verifier` (Prüfung mit Belegen vor jeder Fertig-Meldung, führt Commit, Push oder PR nur auf ausdrücklichen Auftrag aus). Triviales macht der Hauptagent direkt, aber Commit, Push und PR laufen immer über den `verifier`. Modelle (zunächst gemischt, noch am selben Tag präzisiert): **Opus für Planung** (Hauptagent, `Plan`, `researcher`), **Sonnet für Coding** (`developer`) und Verifikation (`verifier`).
**Verworfen:** „Immer delegieren“ (auch Trivialfälle), weil jeder Subagent den Kontext neu aufbaut und Tokens kostet. Nur dieses Projekt: Der Nutzer will es global.
**Ersetzt:** die bisherige Regel „Subagents nur, wenn es sich lohnt“.
**Verwendete Skills:** `developer` nutzt `test-driven-development`, bei Fehlern `systematic-debugging` und bei Playwright-Code `playwright-best-practices`. `verifier` nutzt `verification-before-completion` und beim Branch-Abschluss `finishing-a-development-branch`. Nicht verwendet: `setup-pre-commit` (Husky/JS statt Python, für Python nehmen wir `pre-commit`).
**Nachtrag (Nutzer, 2026-12-03):** Der `test-writer` läuft auf **Opus** statt Sonnet, weil gute Tests gründliches Durchdenken der Randfälle brauchen und sie die Qualität des ganzen Codes absichern.

## 2026-12-03 – MCP-Server für die Entwicklung
**Problem:** Würde ein MCP-Server bei der Arbeit an diesem Projekt helfen?
**Ansätze:** GitHub-MCP, Doku-Server (z. B. Context7), Playwright-MCP, Docker-MCP, Datenbank- bzw. Filesystem-MCP.
**Gewählt (Nutzer):** Zwei Kandidaten merken: **Doku-Server** (aktuelle Doku zu vLLM, Playwright und Anthropic-SDK) und **Playwright-MCP** (Web-Test-Apps erkunden). Vorerst nichts installieren.
**Verworfen:** GitHub-, Docker- und Filesystem-MCP. Grund: `gh`, `docker` und die eingebauten Tools decken das ab. Jeder Server kostet Kontext-Tokens und vergrößert die Angriffsfläche für Prompt Injection.
**Nächster Schritt:** Doku-Server ab Meilenstein 1, falls veraltete Doku stört. Playwright-MCP ab Meilenstein 2 beim Erkunden der Testprogramme. Idee für den Bericht: den Click Agent selbst als MCP-Server anbieten.

## 2026-12-01 – PR #1 gemergt, Kostenregel für Branches
**Gemergt:** PR #1 (Security-Gate, gitleaks 8.30.1, Doku) als Merge-Commit `a89e934`, Branch gelöscht. Das Gate war im letzten Lauf grün.
**Vorgabe (Nutzer):** Damit die Kosten nicht steigen, so viel wie möglich in **einem Branch** erledigen.
**Regel:** ein Branch pro Meilenstein bzw. Arbeitspaket. Lokal committen, erst pushen bzw. den PR öffnen, wenn das Paket fertig ist. Fixes nach dem Review gesammelt in einem Push. Keine Einzel-Pushes nur für Doku. Steht in der CLAUDE.md unter „Harte Regeln“.
**Nächster Branch:** `feat/m1-basis` für Meilenstein 1 (Projektgerüst und Basis mit Claude).

## 2026-12-01 – Gegentest des Gates mit hartcodiertem Fake-Key (PR #2)
**Test:** Ein Test-PR mit einem Fake-Anthropic-Key (`sk-ant-api03-…`) hartcodiert in `src/click_agent/anthropic_client.py`.
**1. Lauf:** Claude ❌ (1 HIGH-Befund, Inline-Kommentar im PR), **gitleaks ✅, also nicht erkannt.**
**Ursache:** `gitleaks-action` v3.0.0 installiert standardmäßig gitleaks **8.24.3**, und das hat **keine Regel `anthropic-api-key`**. Erst neuere Versionen haben sie (aktuell 8.30.1).
**Gewählt:** `GITLEAKS_VERSION: 8.30.1` in beiden Workflows gepinnt.
**2. Lauf:** gitleaks ❌ (`anthropic-api-key`) **und** Claude ❌. Beide Schichten lehnen ab, wie gewünscht.
**Erkenntnis:** Das ist ein gutes Beispiel für den Sinn von zwei Schichten. Die deterministische Prüfung hatte eine Lücke, die KI-Prüfung hat sie abgefangen.
**Aufgeräumt:** PR #2 geschlossen, Test-Branch gelöscht. Der Fake-Key war nie auf `main`.

## 2026-12-01 – Erster Test des PR-Security-Gates (PR #1)
**Ergebnisse:**
- Ohne bzw. mit leerem Key: ❌ wie erwartet (fail closed funktioniert).
- Bug im eigenen Workflow: `find -prune` mit `-delete` → Exit-Code 1. Behoben mit `-not -path './.git/*'`.
- Mit Key: ✅ nach ca. 30 s. Laut Ergebnis-JSON sind 8 Dateien geprüft, `review_completed: true`, 0 Befunde. Claude CLI 2.1.197.
- Warnung „Keine Prüfanweisungen auf main“: erwartet, die Datei kommt erst mit diesem PR auf `main`.
**Entdeckt:** Der Fehlalarm-Filter der Action nutzt fest eingebaut `claude-3-5-haiku-20241022` (seit 19.02.2026 abgeschaltet → 404). Der Filter schaltet sich dann selbst ab, und es greifen nur die festen Ausschlussregeln. Das ist die **sichere Richtung** (eher mehr Befunde), aber es gibt keine Fehlalarm-Filterung. Beheben ließe sich das nur per Fork.
**Offen:**
- Positivtest mit absichtlich eingebauter Schwachstelle bzw. Injection, um zu prüfen, ob das Gate wirklich ❌ zeigt (erledigt im Eintrag „Gegentest des Gates“).
- Node-20-Deprecation-Warnung der Action (nicht kritisch).

## 2026-12-01 – Kosten der CI und `claude-code-security-review` für PRs härten
**Problem:** Was kostet die CI, und lässt sich `claude-code-security-review` für Pull Requests nutzen und zusätzlich gegen Prompt Injection härten?
**Kosten:**
- API-Tokens (Sonnet 5.5: 2 $ / 10 $ pro 1 Mio. Tokens).
- Geschätzt ca. 0,10–0,50 $ pro Review. Die Security-Review-Action macht zusätzlich einen Filterlauf gegen False Positives.
- Dazu GitHub-Actions-Minuten (für private Repos gilt ein monatliches Freikontingent).
**Analyse der Action** (Stand: letzter Commit `0c6a49f` vom 11.02.2026):
- Sie läuft nur bei `pull_request`.
- Sie startet `claude` mit nur `--disallowed-tools Bash(ps:*)` im Repo-Ordner. `GITHUB_TOKEN` und `ANTHROPIC_API_KEY` liegen in der Prozess-Umgebung.
- **Hauptrisiko:** Claude lädt die Projekt-Settings (`.claude/settings.json`, `.mcp.json`, `CLAUDE.md`) **aus dem PR-Branch**. Ein manipulierter PR könnte sich so selbst Bash bzw. Web freischalten und die Secrets abgreifen.
- Das Standardmodell ist alt (`claude-opus-4-1`).
**Vorgeschlagene Härtung:**
- Nur PRs aus dem eigenen Repo, keine Forks, kein `pull_request_target`.
- SHA-Pinning.
- Minimale Rechte (`contents: read`, `pull-requests: write`).
- **Projekt-Claude-Config vor dem Lauf entfernen.**
- **Managed Settings im Runner** mit Deny für Bash, Write, Edit, WebFetch und WebSearch sowie gesperrtem Bypass. Die Managed-Policy ist laut Guide nicht überschreibbar. Pfad und Wirkung sind beim Bauen zu verifizieren.
- Egress-Allowlist per `harden-runner` (optional).
- Eigene Injection-Anweisungen über `custom-security-scan-instructions`, Modell `claude-sonnet-5-5`.
**Gewählt (Nutzer):** **PR-Workflow.** Claude analysiert jeden PR und entscheidet, ob er gemergt werden darf.
**Umgesetzt:**
- `pr-security-gate.yml`: gitleaks plus das gehärtete `claude-code-security-review` (SHA `0c6a49f`, Sonnet 5.5, `run-every-commit`). Der eigene Entscheidungsschritt (fail closed) blockiert bei HIGH- oder MEDIUM-Befunden, bei Fehlern und bei fehlendem Key.
- Prüfregeln in `.github/security-review/scan-instructions.txt`, sie werden aus `main` geladen.
- Push auf `main`: nur noch `secret-scan.yml` mit gitleaks. Der alte Workflow `security-review.yml` ist entfernt.
- Managed-Settings-Pfad und -Keys sind laut Claude-Code-Doku verifiziert (`/etc/claude-code/managed-settings.json`, Bare-Tool-Deny, `allowManagedPermissionRulesOnly` ignoriert auch `--allowedTools`).
**Entdeckt:** Die Action ist **fail open** (Fehler werden zu 0 Befunden) und prüft ohne `run-every-commit` nur den ersten Stand eines PRs. Beides ist im Workflow abgefangen.
**Problem:** Branch Protection und Rulesets sind im privaten Repo mit GitHub Free **nicht verfügbar** (API: „Upgrade to GitHub Pro or make this repository public“). Das Gate zeigt ❌, verhindert den Merge aber nicht technisch.
**Offen:** GitHub Pro holen, das Repo später öffentlich machen oder das Gate per Disziplin einhalten?

## 2026-12-01 – Security-Review-Agent als CI/CD bei Push auf main
**Problem:** Der Enterprise Security Guide soll in einen Subagenten münden, der bei jedem Push auf `main` läuft, wie eine CI/CD-Pipeline.
**Umgesetzt:**
- Notizen in `docs/SECURITY-GUIDE-NOTIZEN.md`.
- Subagent `.claude/agents/security-reviewer.md` (Prüfliste: Secrets, Abhängigkeiten inkl. CLAUDE.md, `.claude/` und Workflows, Datenabfluss, Injection-Abwehr im Harness, Sandbox, CI).
- Workflow `.github/workflows/security-review.yml` mit zwei Schichten: **gitleaks** (deterministisch, kostenlos) und **Claude-Review** (Sonnet 5.5, max. 25 Turns, 15 Min. Timeout).
- `dependabot.yml` für Action-Updates.
**Sicherheitsentscheidungen nach dem Guide:**
- Token nur mit `contents: read`. Der Agent hat kein Bash und kein Web, der Diff wird vorab berechnet.
- Actions auf Commit-SHA gepinnt.
- Fail closed: kein Report oder unbekanntes Urteil lässt den Job scheitern.
- Repo-Inhalte gelten als Daten.
**Verworfen:**
- Die offizielle `claude-code-security-review`-Action: Sie unterstützt nur PRs (wir pushen direkt auf `main`), ist laut README nicht gegen Prompt Injection gehärtet und nur als `@main` verfügbar. (Später für PRs doch gehärtet eingesetzt, siehe Eintrag oben.)
- Ein lokaler Git-Hook: Er kostet bei jedem Commit API-Geld und lässt sich umgehen.
**Offen:**
- Ungeprüft ist, ob `claude-code-action` bei Push-Events ohne GitHub App bzw. `id-token: write` läuft. Das zeigt sich beim ersten Lauf.
- Kosten pro Lauf beobachten.

## 2026-12-01 – GitHub-Repo angelegt
**Gewählt (Nutzer):** Repo `click-agent`, **privat**. BDS421 wird gezielt eingeladen, das Repo kann später öffentlich werden. Der Name beschreibt das Projekt unabhängig vom Firmennamen.
**Umgesetzt:** `git init` (Branch `main`), `.gitignore` (Secrets, Python, Laufdaten), Kurz-README, erster Commit, Push nach GitHub.
**Gewählt:** `uv` als Python-Paketmanager.

## 2026-11-27 – Architekturprinzipien aus Anthropic-Artikeln
**Anlass:** Aktualitätsprüfung der Quellen: Der Security-Guide ist aktuell (23.11.2026). Managed Agents (08.04.2026) ist die aktuelle Referenz. „Building effective agents“ (12/2024) verweist selbst auf Managed Agents, die Prinzipien gelten weiter.
**Erkenntnisse mit möglichen Folgen für die Architektur (noch nicht entschieden):**
- Session-Log, zustandsloser Harness und Sandbox trennen.
- Das Log ist die Quelle der Wahrheit (trägt den Flugschreiber).
- Den Zielabgleich ohne Bildschirminhalt prüfen (Schutz vor Injection).
- Fail closed.
- Keine Zugangsdaten in der Sandbox.
- Menschliche Freigabe nur ergänzend.

## 2026-11-27 – Alleinstellungsmerkmale (USPs)
**Ziel:** Alleinstellungsmerkmale, die das Projekt von bestehenden Lösungen abheben.
**Ansätze:** (1) selbstheilende Automatisierung, (2) datenschutz-konformer Hybrid mit Schwärzung, (3) Flugschreiber und Dashboard, (4) Testreihe gegen Prompt Injection mit Kennzahl, (5) Wirtschaftlichkeitsrechnung, (6) Aufgaben per Sprache.
**Gewählt (Nutzer):** 1, 2, 3. **Vielleicht:** 6 (wird noch geprüft).
**Verworfen:** 4 und 5 als eigene USPs. Der Schutz vor Prompt Injection bleibt trotzdem Kernanforderung, und Kostenvergleich bzw. Break-even stehen ohnehin im Briefing.
**Reihenfolge:** Die USPs kommen erst nach dem sauberen Kern.
**Offen:** Mit welchen Werkzeugen wird geschwärzt (z. B. OCR + Mustererkennung)?

## 2026-11-27 – Unsicherheitserkennung bei GUI-Owl (für USP 2)
**Problem:** Der Harness muss erkennen, wann GUI-Owl unsicher ist, um an Sonnet oder einen Menschen zu eskalieren.
**Idee des Nutzers:** Aus den OSWorld-Testfällen, an denen GUI-Owl gescheitert ist, eine „Caution“ ableiten: In solchen Situationen ist der Agent vorsichtiger bzw. eskaliert.
**Recherche-Ergebnis:**
- Die Selbsteinschätzung des Modells ist unzuverlässig (HyperClick).
- Besser sind Token-Konfidenz (PACE) und Streuung beim Mehrfach-Sampling (SafeGround, GUI-RC).
- GUI-Owl-8B schafft ca. 52 % auf OSWorld, aber laut Sekundärquelle nur ca. 6 % auf OpenComputer, generalisiert also schwach.
- Eine offizielle Fehlertaxonomie wurde nicht gefunden.
**Gewählt (Nutzer):** vier Schichten. (A) Schwachstellen-Karte: die Idee des Nutzers, OSWorld als Startwert, dann eigene Testdaten. (B) Token-Konfidenz. (C) Selbstkonsistenz nur bei Auffälligkeit. (D) Ergebnisprüfung. Der Schwellwert hängt vom Risiko der Aktion ab und wird an eigenen Läufen kalibriert.
**Offen:** Den Technical Report zu GUI-Owl-1.5 und OSWorld-Ergebnisse pro Aufgabe prüfen, ein Kategorien-Schema festlegen. Details in `docs/RECHERCHE-UNSICHERHEIT.md`.

## 2026-11-27 – Kosteneffizienz
**Vorgabe (Nutzer):** Entwicklung und Testing so kosteneffizient wie möglich.
**Gewählt:** Den Harness zuerst ohne Modell testen. Haiku 5.5 für die Fehlersuche, Sonnet 5.5 für echte Messungen. Prompt Caching, Schrittlimits, Kosten pro Schritt loggen. Volle Messreihen erst bei stabilen Abläufen und nach Kostenschätzung (Details in `docs/PROJEKT.md`). Die Screenshot-Historie wird bei Sonnet 5.5 nicht gekürzt (siehe Harness-Recherche).
**Grenze:** Für den fairen Vergleich bleiben die Vergleichsmessungen beim Modell aus dem Briefing.

## 2026-11-27 – Reihenfolge: zuerst Claude, dann Server
**Entschieden (Nutzer):** Zuerst die Basis mit Claude bauen (Harness-Kern, Claude-Adapter, Docker-Umgebung, Logging). Erst wenn sie steht, kommt der **SSH-Key für den GPU-Server**.
**Grund:** Die Basis lässt sich ohne Serverkosten entwickeln und testen. Wenn danach GUI-Owl dazukommt, lassen sich Fehler klar dem Modell zuordnen.
**Offen:** Für Claude wird ein Anthropic-API-Key benötigt.

## 2026-11-27 – Quantisierung für GUI-Owl (offene Frage)
**Problem:** 8B-Gewichte in BF16 belegen ca. 16–17 GB der 24 GB VRAM. Für KV-Cache und Screenshot-Tokens bleibt dann wenig Platz.
**Ansätze:** BF16 (keine Quantisierung), FP8, AWQ bzw. GPTQ 4-Bit.
**Kriterien:** VRAM-Bedarf, Verlust bei der Klickgenauigkeit, vLLM-Unterstützung, fertige Gewichte verfügbar.
**Gewählt (Nutzer):** Wird **empirisch getestet, sobald die GPU-Rechenleistung gemietet ist**. Dann die Varianten mit den Messwerten vergleichen (v. a. Action Accuracy, Task Success Rate, Execution Time). Bis dahin keine Festlegung.

## 2026-11-27 – Messwerte für die Bewertung
**Vorgabe (Nutzer):** Task Success Rate, Action Accuracy, Execution Time, Number of Steps, Recovery Rate, Cost per Task. Details in `docs/PROJEKT.md`.
**Konsequenz:** Das Logging im Harness muss alle sechs Werte pro Schritt bzw. Aufgabe erfassbar machen, darunter Verifikationsergebnis, Fehler- bzw. Recovery-Markierung und Tokens.
**Offen:** Wie wird „korrekte Aktion“ genau definiert (Referenzablauf oder Verifikation)? Soll zusätzlich die Widerstandsfähigkeit gegen Prompt Injection gemessen werden?

## 2026-11-27 – Agent Harness
**Problem:** Ein Modell, das direkt Aktionen ausführt, ist unsicher, unzuverlässig und schwer zu messen.
**Gewählt (Nutzer):** Wir verwenden einen **Agent Harness** und achten dabei bewusst auf dessen Gestaltung. Der Harness kontrolliert Schleife, Beobachtung, Ausführung, Kontext, Sicherheit, Verifikation, Fallback und Logging. Das Modell wählt nur die nächste Aktion.
**Offen:** Eigenen Harness bauen oder einen bestehenden nutzen bzw. erweitern (z. B. Claude Agent SDK, Computer-Use-Toolset)? Kriterium: Er muss neben Claude auch GUI-Owl über vLLM unterstützen.
**Klärung (2026-11-27):** Wegen des lokalen Modells braucht das Projekt einen **eigenen Harness**. Das Claude Agent SDK und das Computer-Use-Tool sind Claude-spezifisch, GUI-Owl hat ein eigenes Aktionsformat, und für einen fairen Vergleich müssen beide Modelle durch **dieselbe** Schleife laufen. Vorschlag: ein eigener, modellunabhängiger Kern plus **Modell-Adapter** (GUI-Owl über vLLM, Claude über das Computer-Use-Tool) und eine Ausführungsschicht. Wiederverwendbar sind die Docker-Umgebung aus der Anthropic-Computer-Use-Demo, das Aktionsformat und die Prompts aus dem GUI-Owl-Repo sowie Ideen aus OSWorld und UI-TARS. Noch nicht geprüft: Inhalt und Lizenzen dieser Repos.
**Nächster Schritt:** Recherche, welche Methoden für den Harness am besten sind (Ergebnis siehe Eintrag „Harness-Recherche und Laufkern-Spezifikation“).

## 2026-11-27 – Verpasste Notifications zwischen Screenshots
**Problem:** Der Agent sieht nur einzelne Screenshots. Erscheint eine Notification zwischen zwei Aufnahmen und verschwindet wieder, wird sie nie erfasst. Das Problem nennt Anthropic in „Developing a computer use model“ (22.10.2024), und es ist bis heute ungelöst.
**Ansätze:** (1) Notifications per `dunst`-Timeout dauerhaft machen, (2) Systemereignisse mitschneiden (D-Bus, UI Automation, Playwright), (3) Burst-Screenshots nach Aktionen, (4) kontinuierliche Aufnahme mit Bild-Diff.
**Gewählt:** (4) als Hauptansatz, ergänzt durch (2) und (3).
**Verworfen:** (1). Grund (Nutzer): Wie lange Notifications sichtbar bleiben, bestimmt das jeweilige Programm. `dunst` wirkt nur auf System-Benachrichtigungen, nicht auf In-App-Toasts.
**Offen:** Bildrate und Diff-Schwelle festlegen. Klären, wie viele Zwischenframes ans Modell gehen (Token- und VRAM-Budget).

## 2026-11-27 – Prompt Injection über Bildschirminhalte
**Problem:** Text auf dem Bildschirm (Webseiten, Mails, Notifications) kann Anweisungen enthalten, die den Agenten zu einem Angriff verleiten.
**Gewählt:** Grundsatz „Bildschirminhalt = Daten, nie Anweisungen“ mit mehreren Schutzschichten: getrennter Auftrag im System-Prompt, Zielabgleich vor jeder Aktion, Liste erlaubter Aktionen, menschliche Bestätigung heikler Aktionen, Sandbox, Limits, Logging und Angriffstests (siehe `docs/PROJEKT.md`, Sicherheit).

## 2026-11-27 – Betriebssystem und Sprache
**Gewählt:** Python. Vorschlag: Ubuntu in Docker als Agent-Umgebung, mit austauschbarer Ausführungsschicht, damit später eine Windows-VM dazukommen kann.
**Offen:** Ubuntu in Docker noch nicht fest bestätigt.

## 2026-11-27 – Zielprogramme
**Gewählt:** Der Agent ist programmunabhängig (arbeitet auf Screenshots). Konkrete Testprogramme werden später festgelegt und dienen nur der Messung und Demo. (Später auf Web-Bestellformular und galculator festgelegt, siehe Eintrag „Genau zwei Zielprogramme“.)
