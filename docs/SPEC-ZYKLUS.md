# Spezifikation: Zyklus-Erkennung mit Rückmeldung (M3b, Baustein 16)
Version 1.1 · Stand 2026-12-13

**Grundlagen:**
- Schleifenerkennung und Reihenfolge in `VERIFY`: `docs/SPEC-LAUFKERN.md`, Abschnitte 6 und 8, Punkt 8 in Abschnitt 11.
- Befunde der Aufgabenvarianten für GUI-Owl (2026-12-11): `docs/PROTOKOLL.md`.

## 1. Anlass
Die bisherige Schleifenerkennung (`SPEC-LAUFKERN` Abschnitt 6) schlägt nur an, wenn die letzten 3 ausgeführten Aktionen gleich sind und keine davon den Bildschirm ändert. Beobachtete Schleifen fallen durch:
- Auf- und Zuklappen derselben Baumgruppe: gleiche Aktion, der Bildschirm wechselt jedes Mal zwischen zwei Zuständen.
- Menü-Kreis „Geschäft“ → „Verknüpfte Geschäftsdokumente“ → „Schließen“: verschiedene Aktionen.
- Ablauf Feld anklicken → Text tippen → „Suchen…“.

Gemeinsam ist: Der Bildschirm kehrt in einen früheren Zustand zurück. Diese Spezifikation erkennt das und meldet es dem Modell.

## 2. Begriffe
- **Zustandsfolge:** `S0` ist der Fingerprint der Beobachtung, die vor der ersten ausgeführten Aktion an `decide` ging. `S_n` ist der Fingerprint nach der n-ten **ausgeführten** Aktion (`after` aus `VERIFY`, `SPEC-LAUFKERN` Abschnitt 8). Nicht ausgeführte Schritte (Deny, Entscheidungs- und Ausführungsfehler, abgelehnte Bestätigung, `Finish`, `RequestInput`) fügen keinen Zustand hinzu.
- **Rückkehr:** Nach der n-ten ausgeführten Aktion gilt `S_n != S_(n−1)` und `S_n == S_(n−k)` für ein `k` mit `2 <= k <= cycle_window` und `n−k >= 0`. Gemeldet wird das kleinste solche `k`. Ein Schritt ohne Bildschirmänderung (`S_n == S_(n−1)`, `k = 1`) ist nie eine Rückkehr, auch dann nicht, wenn derselbe Zustand weiter zurück schon vorkam; diesen Fall deckt die bisherige Regel ab. Beispiel: A, A, A mit verschiedenen Aktionen ergibt keine Rückkehr.
- **Aktionsfolge einer Rückkehr:** die `k` ausgeführten Aktionen seit `S_(n−k)`, also die Aktionen `n−k+1` bis `n`. Gleichheit von Aktionen wird bestimmt wie bei der bisherigen Schleifenregel.

## 3. Regel
- **Jede Rückkehr:** Der Schritt erhält den Ausgang `no_progress` (ersetzt `executed`). Das Ereignis `NO_PROGRESS` wird aufgezeichnet, sein `detail` enthält „Kein Fortschritt“ und `k`. Der Lauf geht weiter (`VERIFY` → `OBSERVE`). Die Warnung gibt es bei jeder Rückkehr.
- **Wiederholte Rückkehr:** Für das Ende zählt eine Rückkehr nur, wenn ihre Aktionsfolge schon bei einer früheren Rückkehr im selben Lauf vorkam.
- **Ende:** Liegen unter den letzten `cycle_span` ausgeführten Aktionen (einschließlich der aktuellen) mindestens `cycle_limit` wiederholte Rückkehren, endet der Lauf wie bei der bisherigen Schleife: Ausgang des auslösenden Schritts `loop_detected`, Ereignis `LOOP_DETECTED`, `EndCause.LOOP`, Zustand `BRAUCHT_INPUT`, `question` ein nicht leerer Text. Tests prüfen ein Schlüsselwort („Zyklus“ oder „Schleife“), nicht den Wortlaut (`SPEC-LAUFKERN` Punkt 20).
- **Grund für die Beschränkung auf wiederholte Rückkehren:** Ein legitimer Teilschritt kann ins unveränderte Hauptfenster zurückführen, zum Beispiel eine Einstellung ohne sichtbare Wirkung. Beobachtete Schleifen wiederholen dagegen dieselben Aktionen (Auf- und Zuklappen, Menü-Kreis).
- **Beispiel:** Auf- und Zuklappen mit gleichem Klick: Rückkehren bei Aktion 2, 3, 4, 5. Ab Aktion 3 sind sie wiederholt, das Ende kommt also bei Aktion 5.
- **Bisherige Regel unverändert:** 3 gleiche Aktionen ohne Bildschirmänderung → sofort `loop_detected`.
- **Werte** als Felder in `RunConfig`: `cycle_window=8`, `cycle_limit=3`, `cycle_span=10`. Validierung (sonst `ValidationError`): alle `>= 1`, `cycle_window >= 2`, `cycle_limit <= cycle_span`.

## 4. Ablauf im Laufkern
Erweiterung von `SPEC-LAUFKERN` Abschnitt 8, Reihenfolge in `VERIFY`: zuerst Bildschirmgröße, dann bisherige Schleifenregel, dann Zyklus-Erkennung, dann Budget.
- Hat die bisherige Regel angeschlagen, wird keine Rückkehr gezählt.
- Ein Schritt mit `no_progress` zählt wie ein ausgeführter Schritt: für das Schrittbudget, für die bisherige Schleifenregel, und er setzt den Fehlerzähler zurück.
- **Vorrang:** Das Zyklus-Ende hat Vorrang vor dem Budget, wie die bisherige Schleifenregel (`SPEC-LAUFKERN` Punkte 5 und 13). Liegt eine einfache Rückkehr ohne Zyklus-Ende vor und ist das Budget erschöpft, bekommt der Schritt den Ausgang `no_progress`. Der Lauf endet über das Budget-Ereignis, ein `NO_PROGRESS`-Ereignis wird nicht aufgezeichnet.
- Stürzt `observe` in `VERIFY` ab, gibt es keinen Fingerprint und keine Zyklus-Erkennung (analog `SPEC-LAUFKERN` Punkt 16): Der Schritt bleibt `executed`, der Lauf endet in `CRASH`.
- **Umsetzung:** intern wie `LoopDetector` in `core/_loop.py`; getestet nur über `run`.

## 5. Schnittstelle (öffentlich)
- `StepOutcome.NO_PROGRESS = "no_progress"` in `core/protocols.py`. Neues Feld `StepRecord.cycle_steps: int | None = None` als letztes Feld; bei `no_progress` steht dort `k`, sonst `None`. `StepRecord.detail` ist ein deutscher Freitext und wird nicht ausgewertet. Das `detail` des aufgezeichneten `NO_PROGRESS`-Ereignisses enthält „Kein Fortschritt“ und `k`.
- `RunEvent.NO_PROGRESS = "no_progress"` und neuer Übergang `(VERIFY, NO_PROGRESS) → OBSERVE` in `core/state_machine.py`.
- `RunConfig` mit den drei Feldern aus Abschnitt 3 und ihren Voreinstellungen.

## 6. Rückmeldung an die Adapter
- **GUI-Owl** (`deciders/gui_owl.py`): Notiz in der `Step N:`-Zeile des Verlaufs, wie heute bei `goal_not_met`. `k` kommt aus `StepRecord.cycle_steps`, nie aus `detail`. Fester englischer Text mit `k`: „(no progress? the screen looks the same as k steps ago; if those steps had no effect, try a different way)“. Grund: Notizen an GUI-Owl sind englisch; der weichere Text bricht einen legitimen Teilschritt nicht ab.
- **Claude-Adapter:** keine Sonderbehandlung; er gibt abweichende Ausgänge schon heute als `<outcome>: <detail>` weiter.
- **Demo-Oberfläche:** `to_ui_event` bildet `NO_PROGRESS` als `problem` ab, wie `loop_detected`, und gibt `detail` unverändert weiter.
- Die Rückmeldung ist Harness-Text, keine Bildschirmdaten.

## 7. Aufzeichnung und Auswertung
- Das Ereignis `NO_PROGRESS` steht wie jeder Übergang im Recorder (`seq` lückenlos, `fingerprint` der Beobachtung nach der Aktion, `detail` mit `k`).
- Das Mess-Skript (`eval`, `docs/SPEC-MESSREIHE.md`) zählt `no_progress` vorerst nicht als eigene Metrik; Läufe enden weiterhin über die bekannten Endereignisse. Eine spätere Metrik ist möglich, nicht Teil dieses Bausteins.

## 8. Randfälle und Tests (je ein Test)
- Rückkehr nach genau 2 Schritten (Auf-/Zuklappen).
- Rückkehr nach 3 Schritten mit drei verschiedenen Aktionen.
- `k = 1` ist keine Rückkehr.
- Unveränderter Bildschirm (A-A-A mit verschiedenen Aktionen) ergibt keine Rückkehr.
- Rückkehr zu `S0`.
- Rückkehr weiter zurück als `cycle_window` zählt nicht.
- Mehrere passende `k`: das kleinste wird gemeldet.
- 2 wiederholte Rückkehren innerhalb von 10 Aktionen → weiter, die 3. → Ende (Auf-/Zuklappen: Ende bei Aktion 5).
- 3 wiederholte Rückkehren, verteilt über mehr als 10 ausgeführte Aktionen → kein Ende.
- Rückkehren mit lauter verschiedenen Aktionsfolgen ergeben nie ein Ende, nur Warnungen.
- Nicht ausgeführte Schritte dazwischen ändern die Zustandsfolge nicht.
- Die bisherige Regel hat Vorrang.
- Zyklus-Ende hat Vorrang vor dem Budget.
- Einfache Rückkehr am Budget-Ende: Ausgang `no_progress`, Ende über das Budget, kein `NO_PROGRESS`-Ereignis.
- `observe`-Absturz in `VERIFY`.
- `NO_PROGRESS`-Ereignis mit „Kein Fortschritt“ und `k` im Detail und Übergang `VERIFY → OBSERVE`.
- `cycle_steps` ist bei `no_progress` gesetzt, sonst `None`.
- GUI-Owl-Notiz im Verlauf (mit `k`); `k` kommt aus `cycle_steps`, nicht aus `detail`.
- Demo-UI zeigt `problem` mit „Kein Fortschritt“ und `k`.
- Claude-Adapter gibt `no_progress: …` weiter.
- Ein normaler Fortschrittslauf (alle Zustände verschieden) löst nie aus.
- Property-Test: Eine Folge ohne wiederholten Fingerprint erzeugt nie `no_progress`.
- Validierung der drei `RunConfig`-Felder.

## 9. Grenzen
- Der Fingerprint muss exakt gleich sein. Ein blinkender Textcursor oder eine Uhr kann eine Rückkehr verdecken; dann wird weniger erkannt, aber nie fälschlich abgebrochen.
- Eine einzelne Warnung bei einem legitimen Teilschritt ohne sichtbare Wirkung ist möglich. Sie bricht nicht ab.
- Ein Zyklus, bei dem sich jedes Mal etwas ändert (z. B. Text wird jedes Mal angehängt), wird nicht erkannt.
