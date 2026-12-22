# Spezifikation: Laufkern (Meilenstein 1, Baustein 1)

**Stand:** 2026-12-19 · **Status:** Version 3.5 (Abschnitt 12: verbotene Fenster, 2026-12-19); Version 3.4, freigegeben am 2026-12-09 (Version 2 nach Gegenlesen durch den `Plan`-Agenten; Version 3 schließt 9 Lücken, die der `test-writer` gemeldet hat, siehe Abschnitt 11; 3.4: wiederholt abgelehntes Ziel, Bestätigung durch den Menschen)
**Grundlage:** [RECHERCHE-HARNESS.md](RECHERCHE-HARNESS.md) (Abschnitt D), Entscheidungen vom 2026-12-04 in [PROTOKOLL.md](PROTOKOLL.md)

## 1. Ziel
Der Laufkern führt **eine Aufgabe** in der Schleife beobachten → entscheiden → Policy → ggf. bestätigen → ausführen → prüfen aus. Er garantiert:
- Jeder Lauf endet in **genau einem** Endzustand: `ERFOLG`, `BRAUCHT_INPUT`, `FEHLGESCHLAGEN`, `ABGEBROCHEN`. `run` wirft nie.
- Harte Budgets (Abschnitt 6).
- Keine Aktion erreicht die Umgebung ohne Erlaubnis der Policy und, wo verlangt, ohne Bestätigung durch einen Menschen.
- `ERFOLG` setzt nur die deterministische Zielprüfung oder, ohne Zielprüfung, die Bestätigung des Menschen (Version 3.4, Punkt 23); nie das Modell.

Der Kern kennt **kein Modell, keine API, kein Bildformat**. Alles Äußere kommt über Protocols und ist in Tests durch Fakes ersetzbar.

**Nicht enthalten** (spätere Bausteine): Eskalation, Koordinaten-Umrechnung (`geometry`), Erwartungsprüfung pro Aktion, Modell-Adapter, echte Umgebung, JSONL-Recorder, Schwärzung, Zoom.

## 2. Module und öffentliche Namen
Alles unter `src/click_agent/`. Tests importieren nur diese Namen und testen nur über sie.

| Modul | Öffentliche Namen |
|---|---|
| `domain/actions.py` | `ActionKind`, `MouseButton`, `KNOWN_KEYS`, `normalize_key`, `Point`, `Click`, `Drag`, `Scroll`, `TypeText`, `Key`, `Wait`, `RequestInput`, `Finish`, `Action`, `ExecutableAction` |
| `domain/task.py` | `ScreenSize`, `Region`, `ConfirmKey`, `ConfirmRegion`, `ConfirmKind`, `ConfirmRule`, `Task` |
| `core/protocols.py` | `Decider`, `Environment`, `HumanGate`, `GoalCheck`, `Clock`, `Recorder`, `Observation`, `Usage`, `Decision`, `DecisionContext`, `StepRecord`, `StepOutcome`, `RecordedEvent`, `DecisionError`, `ExecutionError` |
| `core/state_machine.py` | `RunState`, `RunEvent`, `TERMINAL_STATES`, `transition`, `InvalidTransition` |
| `core/budget.py` | `BudgetLimits` (die Budget-Buchhaltung selbst ist intern) |
| `core/policy.py` | `PolicyLimits`, `Allow`, `Confirm`, `Deny`, `PolicyVerdict`, `check` |
| `core/runner.py` | `EndCause`, `RunConfig`, `RunnerDeps`, `RunResult`, `run` |
| `record/memory.py` | `InMemoryRecorder` |

Schleifenerkennung und Budget-Buchhaltung sind **intern** und werden nur über `run` getestet.
Fakes (`ScriptedDecider`, `FakeEnvironment`, `FakeHumanGate`, `FakeGoalCheck`, `FakeClock`) schreibt der `test-writer` in `tests/`. Sie müssen die Protocols unter `mypy --strict` erfüllen.

**Typ-Konventionen:**
- Datentypen sind Pydantic-Modelle mit `frozen=True`, `extra="forbid"`.
- Ausnahme: `RunnerDeps` ist eine `@dataclass(frozen=True)`, nur mit Schlüsselwort-Argumenten gebaut. Grund: Ihre Felder sind Bausteine mit Verhalten (Protocols), keine Daten; Pydantic kann Protocol-Typen nicht validieren.
- Geld ist `Decimal`. Felder mit Geld lehnen `float` ab (strict).
- `ActionKind`, `StepOutcome`, `RunState`, `RunEvent`, `EndCause` sind `StrEnum`s mit genau den hier genannten Werten (Kleinschreibung der Namen als Werte).
- `MouseButton = Literal["left", "right", "middle"]`.

## 3. Aktionen (`domain/actions.py`)
`ActionKind`: `click`, `drag`, `scroll`, `type_text`, `key`, `wait`, `request_input`, `finish`. Jede Aktion hat das Feld `kind: Literal[ActionKind.X]`. `Action` und `ExecutableAction` (ohne `request_input`, `finish`) sind `Annotated[Union[...], Field(discriminator="kind")]`.

`Point(x: int, y: int)`, beide `>= 0` (Display-Pixel). Jede **ausführbare** Aktion hat `expectation: str | None = None` (in M1 nur aufgezeichnet).

| Aktion | Felder | Validierung (sonst `ValidationError`) |
|---|---|---|
| `Click` | `point`, `button: MouseButton = "left"`, `count: int = 1` | `count` 1–3 |
| `Drag` | `start`, `end` | – (gilt als linke Taste) |
| `Scroll` | `point`, `dx: int`, `dy: int` | nicht beide 0 |
| `TypeText` | `text: str` | nicht leer |
| `Key` | `keys: tuple[str, ...]` | siehe unten |
| `Wait` | `seconds: float` | `> 0`, endlich (kein inf/NaN) |
| `RequestInput` | `question: str` | nicht leer |
| `Finish` | `claimed: Literal["success", "failure"]`, `reason: str` | – |

**Tasten (`Key`):**
- `keys` ist ein **Akkord**: alle Tasten gleichzeitig gedrückt, Reihenfolge egal.
- `normalize_key(name) -> str`: Leerraum am Rand entfernen, kleinschreiben, Alias auflösen.
  - Aliase: `return`, `kp_enter`, `linefeed` → `enter`; `control` → `ctrl`; `esc` → `escape`; `del` → `delete`; `cmd`, `win`, `meta` → `super`; `option` → `alt`; `pgup` → `pageup`; `pgdn` → `pagedown`.
- Beim Erzeugen wird jede Taste normalisiert und `keys` **sortiert** gespeichert. Damit ist `Key(("s","ctrl")) == Key(("CTRL","s"))`.
- `ValidationError`: leere Liste, leerer Name, Name mit `+` oder Leerraum im Inneren, doppelte Taste nach Normalisierung.
- `KNOWN_KEYS` (frozenset): `a`–`z`, `0`–`9`, `f1`–`f24`, `enter`, `tab`, `space`, `backspace`, `delete`, `escape`, `insert`, `home`, `end`, `pageup`, `pagedown`, `up`, `down`, `left`, `right`, `ctrl`, `alt`, `shift`, `super`, `capslock`, `printscreen`, `menu`, `plus`, `minus`, `comma`, `period`, `slash`. Unbekannte Namen sind beim Erzeugen erlaubt, werden aber von der Policy abgelehnt (Abschnitt 5).

**Gleichheit für die Schleifenerkennung:** alle Felder außer `expectation` gleich (bei `Key` dank Normalisierung unabhängig von Schreibweise und Reihenfolge).

## 4. Aufgabe (`domain/task.py`)
`Task(id: str, goal: str, screen: ScreenSize, allowed_kinds: frozenset[ActionKind], confirm_rules: tuple[ConfirmRule, ...] = ())`
- `ScreenSize(width, height)`, beide `> 0`. `Region(x, y, width, height)`: `x, y >= 0`, `width, height > 0`.
- `allowed_kinds` und `ConfirmKind.kind` dürfen nur **ausführbare** Arten enthalten (sonst `ValidationError`). `RequestInput` und `Finish` sind immer erlaubt.
- Bestätigungsregeln (pro Aufgabe festgelegt), `ConfirmRule` ist die Union:
  - `ConfirmKey(keys: tuple[str, ...])`: Tasten werden wie bei `Key` normalisiert. Trifft eine `Key`-Aktion, wenn die Regel-Tasten eine **Teilmenge** der Aktions-Tasten sind (`ConfirmKey(("enter",))` trifft auch `ctrl+enter`).
  - `ConfirmRegion(region)`: trifft `Click` (jede Taste) und `Scroll` mit Punkt in der Region und `Drag`, wenn Start **oder** Ende in der Region liegt. Rand: `x <= px < x+width`, `y <= py < y+height`. Der Weg eines Drag dazwischen wird nicht geprüft.
  - `ConfirmKind(kind)`: trifft jede Aktion dieser Art.
- **`TypeText` mit `\n` oder `\r`** gilt für `ConfirmKey`-Regeln wie eine `Key`-Aktion mit `enter`, **`\t`** wie eine mit `tab`.

## 5. Policy (`core/policy.py`)
`check(task, action: ExecutableAction, limits: PolicyLimits) -> PolicyVerdict`. `Allow()`, `Confirm(reason: str)`, `Deny(reason: str)` sind Pydantic-Modelle, `PolicyVerdict` ist ihr Typalias. Reine Funktion, prüft **nur Aufgabe und Aktion, nie den Bildschirm**. Der Runner ruft sie nur für ausführbare Aktionen auf. Reihenfolge, erste Regel gewinnt:
1. Art nicht in `task.allowed_kinds` → `Deny`.
2. Ein Punkt außerhalb von `task.screen` (`0 <= x < width`, `0 <= y < height`) → `Deny`. Nicht klemmen.
3. `Key` mit einer Taste außerhalb `KNOWN_KEYS` → `Deny`. `TypeText` mit einem Steuerzeichen (Unicode-Kategorie `Cc`, `Zl` oder `Zp`) außer `\n`, `\r`, `\t` → `Deny`.
4. Wertgrenzen (`PolicyLimits`, Standard): `Wait.seconds <= 10`, `len(TypeText.text) <= 500`, `|dx| <= 20` und `|dy| <= 20`, höchstens 4 Tasten → sonst `Deny`.
5. Eine `ConfirmRule` trifft → `Confirm`.
6. Sonst `Allow()`.

`reason` ist ein verständlicher deutscher Satz. Tests prüfen nicht den Wortlaut, sondern ein Schlüsselwort mit Aussage (Punkt 20).

## 6. Budget (`core/budget.py`) und Schleifenerkennung
**`BudgetLimits`:** `max_steps=30`, `max_cost_usd=Decimal("0.50")`, `max_seconds=300.0`, `max_tokens: int | None = None` (optional, weil das Kostenlimit die Tokens schon begrenzt).
- Ein **Schritt** ist ein Aufruf von `Decider.decide`, auch wenn er `DecisionError` wirft.
- **Vor jedem Schritt** (in `OBSERVE`) ist das Budget erschöpft, wenn `steps >= max_steps`, `cost >= max_cost_usd`, `tokens >= max_tokens` (falls gesetzt) oder `elapsed >= max_seconds`.
- **Nach der Entscheidung** (in `DECIDE`, nachdem die Kosten verbucht sind) ist es erschöpft, wenn `cost > max_cost_usd`, `tokens > max_tokens` oder `elapsed > max_seconds`. Die Schrittgrenze wird hier nicht geprüft.
- Gilt nach der Entscheidung: Budget hat Vorrang vor allem, **außer** vor `Finish(success)`. `Finish(success)` wird dann noch geprüft: Ziel erreicht → `ERFOLG`, sonst `ABGEBROCHEN`.
- Bei Überschreitung prüft der Kern die passende Ursache in der Reihenfolge Schritte, Kosten, Tokens, Zeit.
- **Zeit:** `elapsed = now − start − Summe der Wartezeit bei HumanGate.confirm`. `start` ist der erste `clock.now()`-Aufruf von `run`. Die Wartezeit wird mit `now()` direkt vor und nach `confirm` gemessen. Tests stellen die Uhr in den Fakes weiter (z. B. Decider +10 s) und hängen nie von der Zahl der `now()`-Aufrufe ab.
- Kosten und Tokens können ein Limit höchstens um die letzte Entscheidung überschreiten. Die Zeit kann zusätzlich um Ausführen und Prüfen des laufenden Schritts überschritten werden.

**Schleifenerkennung** (`loop_threshold=3`): zählt nur **ausgeführte** Aktionen. Schlägt an, wenn die letzten 3 ausgeführten Aktionen gleich sind (Abschnitt 3) und bei keiner davon `before != after` galt (Fingerprint vor und nach der Aktion, Abschnitt 8). Ein Deny, Entscheidungs- oder Ausführungsfehler dazwischen setzt die Zählung **nicht** zurück; eine andere ausgeführte Aktion oder eine Bildschirmänderung schon. Auch drei `Wait` ohne Änderung sind eine Schleife.

Ergänzung: Die Zyklus-Erkennung mit Rückmeldung (wiederkehrende Bildschirmzustände) steht in [SPEC-ZYKLUS.md](SPEC-ZYKLUS.md); dort wird auch die Reihenfolge in `VERIFY` erweitert.

## 7. Protocols und Datentypen (`core/protocols.py`)
- `Usage(input_tokens: int = 0, output_tokens: int = 0, cost_usd: Decimal = Decimal(0))`, alle `>= 0`.
- `Observation(fingerprint: str, size: ScreenSize, image: bytes)`.
- `Environment`: `observe() -> Observation`; `execute(action: ExecutableAction) -> None`, wirft `ExecutionError(message)` bei Fehlschlag.
- `Decider`: `decide(ctx: DecisionContext) -> Decision`; wirft `DecisionError(message, usage: Usage | None = None)`, wenn keine gültige Aktion entsteht. Der Runner verbucht `usage` auch dann.
  - `DecisionContext(task, observation, history: tuple[StepRecord, ...])` mit allen StepRecords der vorherigen Schritte.
  - `Decision(action: Action, usage: Usage)`.
- `StepRecord(step: int, action: Action | None, outcome: StepOutcome, detail: str)`. `step` zählt ab 1. **Jeder Schritt erzeugt genau einen StepRecord**, also gilt am Ende `len(history) == steps`. `detail` ist Freitext; Tests prüfen höchstens ein Schlüsselwort (Punkt 20).
- `StepOutcome`: `executed`, `denied`, `execution_error`, `decision_error`, `rejected` (Bestätigung abgelehnt), `budget_exhausted` (Aktion wegen Budget verworfen), `request_input`, `claim_failure`, `goal_met`, `goal_not_met`, `loop_detected` (ersetzt `executed` beim auslösenden Schritt).
- `HumanGate`: `confirm(action: ExecutableAction, reason: str) -> bool`.
- `GoalCheck`: `check(task: Task) -> bool`.
- `Clock`: `now() -> float` (monoton, Sekunden).
- `Recorder`: `append(event: RecordedEvent) -> None`.
- `RecordedEvent(seq: int, timestamp: float, from_state: RunState, to_state: RunState, event: RunEvent, step: int, action: Action | None = None, fingerprint: str | None = None, usage: Usage | None = None, detail: str = "")`. `step` = Anzahl der `decide`-Aufrufe bis dahin. Keine Bilddaten.
- `InMemoryRecorder`: `events: tuple[RecordedEvent, ...]`.

## 8. Zustandsmaschine und Runner
`transition(state, event) -> state`, reine Funktion; jedes nicht aufgeführte Paar wirft `InvalidTransition`. Aus Endzuständen gibt es keine Übergänge.

| Von | Ereignis | Nach |
|---|---|---|
| `INIT` | `START` | `OBSERVE` |
| `OBSERVE` | `OBSERVED` | `DECIDE` |
| `OBSERVE` | `BUDGET_EXHAUSTED` | `ABGEBROCHEN` |
| `OBSERVE` | `SCREEN_MISMATCH` | `FEHLGESCHLAGEN` |
| `DECIDE` | `DECIDED` | `POLICY` |
| `DECIDE` | `REQUEST_INPUT` | `BRAUCHT_INPUT` |
| `DECIDE` | `CLAIM_SUCCESS` | `GOAL_CHECK` |
| `DECIDE` | `CLAIM_FAILURE` | `FEHLGESCHLAGEN` |
| `DECIDE` | `BUDGET_EXHAUSTED` | `ABGEBROCHEN` |
| `DECIDE` | `FAULT` | `OBSERVE` |
| `DECIDE` | `TOO_MANY_FAULTS` | `FEHLGESCHLAGEN` |
| `POLICY` | `ALLOW` | `EXECUTE` |
| `POLICY` | `NEEDS_CONFIRM` | `CONFIRM` |
| `POLICY` | `DENY` | `OBSERVE` |
| `POLICY` | `TOO_MANY_FAULTS` | `FEHLGESCHLAGEN` |
| `CONFIRM` | `APPROVED` | `EXECUTE` |
| `CONFIRM` | `REJECTED` | `BRAUCHT_INPUT` |
| `EXECUTE` | `EXECUTED` | `VERIFY` |
| `EXECUTE` | `FAULT` | `OBSERVE` |
| `EXECUTE` | `TOO_MANY_FAULTS` | `FEHLGESCHLAGEN` |
| `VERIFY` | `VERIFIED` | `DECIDE` |
| `VERIFY` | `BUDGET_EXHAUSTED` | `ABGEBROCHEN` |
| `VERIFY` | `LOOP_DETECTED` | `BRAUCHT_INPUT` |
| `VERIFY` | `SCREEN_MISMATCH` | `FEHLGESCHLAGEN` |
| `GOAL_CHECK` | `GOAL_MET` | `ERFOLG` |
| `GOAL_CHECK` | `GOAL_NOT_MET` | `OBSERVE` |
| `GOAL_CHECK` | `GOAL_REJECTED_REPEATEDLY` | `BRAUCHT_INPUT` (3.4) |
| `GOAL_CHECK` | `BUDGET_EXHAUSTED` | `ABGEBROCHEN` |
| `GOAL_CHECK` | `TOO_MANY_FAULTS` | `FEHLGESCHLAGEN` |
| jeder Nicht-Endzustand außer `INIT` | `CRASH` | `FEHLGESCHLAGEN` |

**Runner:** `run(task, deps: RunnerDeps, config: RunConfig | None = None) -> RunResult`
- `RunnerDeps(decider, environment, human, goal_check, recorder, clock, policy=check)`. `policy` ist austauschbar, damit „Ausnahme in der Policy = Deny“ testbar ist.
- `RunConfig(budget=BudgetLimits(), policy=PolicyLimits(), loop_threshold=3, max_consecutive_faults=3, max_goal_rejections=2)` (`max_goal_rejections` seit 3.4).
- `RunResult(state: RunState, cause: EndCause, reason: str, steps: int, usage: Usage, question: str | None, history: tuple[StepRecord, ...])`.
- `EndCause`: `goal_met`, `goal_rejected` (3.4), `claim_failure`, `request_input`, `confirm_rejected`, `loop`, `too_many_faults`, `screen_mismatch`, `crash`, `budget_steps`, `budget_cost`, `budget_tokens`, `budget_time`.
- `question`: bei `request_input` genau `RequestInput.question`; bei `confirm_rejected` und `loop` ein nicht leerer Text; sonst `None`. `reason` ist Freitext; Tests prüfen ein Schlüsselwort, nicht den Wortlaut (Punkt 20).

**Ablauf:**
1. **Beobachten:** `OBSERVE` ruft `observe()` auf, außer der vorige Zustand war `VERIFY`. Dann gilt die Beobachtung aus `VERIFY`, und `VERIFY` prüft das Budget wie `OBSERVE` vor dem Schritt. `observe()` wird also genau einmal pro ausgeführter Aktion aufgerufen, plus einmal am Anfang und nach jedem Fehler. Nach **jedem** `observe()` gilt: Weicht `observation.size` von `task.screen` ab → `SCREEN_MISMATCH` → `FEHLGESCHLAGEN` (Ursache `screen_mismatch`), vor der Budget-Prüfung.
2. **Entscheiden:** `decide` aufrufen, Kosten verbuchen (auch aus `DecisionError`), Budget nach der Entscheidung prüfen (Abschnitt 6), dann nach Aktion verzweigen.
3. **Fehlerzähler** (aufeinanderfolgend): `DecisionError`, `Deny`, `ExecutionError` und `GOAL_NOT_MET` zählen je 1. Eine ausgeführte Aktion setzt ihn auf 0. Erreicht ein Fehler `max_consecutive_faults`, wird **statt** `FAULT`/`DENY`/`GOAL_NOT_MET` das Ereignis `TOO_MANY_FAULTS` aus dem Zustand ausgelöst, in dem der Fehler entstand. Ist bei `GOAL_NOT_MET` das Budget schon überschritten, gilt `BUDGET_EXHAUSTED` (Vorrang).
4. **Bestätigung:** nur bei `Confirm`. `True` → ausführen; `False` oder Ausnahme in `confirm` → `REJECTED` (fail closed).
5. **Nach dem Ausführen (`VERIFY`):** `observe()`. `before` ist der Fingerprint der Beobachtung, die an `decide` ging, `after` der neue. Schleifenerkennung füttern; Schleife → `LOOP_DETECTED`.
6. **`Finish(success)`** → `GoalCheck`. Nur `True` führt zu `ERFOLG`. Ausnahme in `check` gilt als `False`.
7. **Ausnahmen:** Nur `DecisionError` und `ExecutionError` sind Fehler im Sinne von 3. Eine Ausnahme in `policy` gilt als `Deny`. Jede andere Ausnahme (auch `ValidationError`, auch aus `observe`) → `CRASH`. Eine Ausnahme in `Recorder.append` → `FEHLGESCHLAGEN` mit Ursache `crash`, ohne weiteren Recorder-Aufruf.
8. **Recorder:** Jeder Übergang wird aufgezeichnet, `seq` lückenlos ab 0. Das letzte Ereignis führt in `RunResult.state`.

## 9. Annahmen und bewusste Grenzen
**Bestätigt durch den Nutzer (2026-12-04):** ohne Eskalation; Bestätigungsregeln pro Aufgabe; Schleife → `BRAUCHT_INPUT`; Budgets wie oben; `Finish(success)` darf trotz Budget-Überschreitung noch geprüft werden; Fehler im Bestätigungsdialog = Ablehnung; Token-Limit optional; fehlerhafte Antworten zählen ins Kostenbudget; strenge Tastenregeln (Teilmenge, feste Liste).

**Vom Hauptagenten gesetzt** (aus Version 1, nicht widersprochen): eine Schnittstelle `Environment`; drei Fehler in Folge → `FEHLGESCHLAGEN`; abgelehnte Bestätigung → `BRAUCHT_INPUT`; Wartezeit beim Menschen zählt nicht; „fertig“ ohne Ziel → Rückmeldung und weiter; Wertgrenzen wie in Abschnitt 5; getippter Text wird in M1 vollständig aufgezeichnet (Schwärzung vor dem JSONL-Recorder); kein Zoom.

**Nach Rückfrage aufgenommen (2026-12-04):** Steuerzeichen-Sperre in `TypeText`, Scrollen in einer `ConfirmRegion` braucht Bestätigung, abweichende Bildschirmgröße → `FEHLGESCHLAGEN`.

**Bekannte Grenze:** `TypeText` in ein Feld innerhalb einer `ConfirmRegion` wird nicht erkannt (die Policy sieht den Fokus nicht).

## 11. Klarstellungen Version 3 (freigegeben, gehen den Abschnitten oben vor)
1. **Absturz:** `StepOutcome` bekommt den Wert `crash`. Ein Absturz in `decide` oder `execute` erzeugt einen StepRecord mit `crash`, damit gilt `len(history) == steps` immer. Ein Absturz in `observe` oder außerhalb eines Schritts erzeugt keinen StepRecord.
2. **Tokens:** gegen `max_tokens` zählt die Summe `input_tokens + output_tokens` aller verbuchten `Usage`.
3. **`PolicyLimits`:** Felder `max_wait_seconds: float = 10.0`, `max_text_length: int = 500`, `max_scroll: int = 20`, `max_keys: int = 4`.
4. **`kind`:** hat in jeder Aktion den passenden Standardwert und muss nicht angegeben werden (`Click(point=...)`).
5. **Budget-Vorrang im StepRecord:** Ist das Budget nach der Entscheidung überschritten, bekommt der Schritt `budget_exhausted`, auch bei `DecisionError` und bei `Finish(success)` mit nicht erreichtem Ziel. Bei `Finish(success)` mit erreichtem Ziel: `goal_met`.
6. **`TypeText` und `ConfirmKey`:** Text zählt als Folge einzelner Tastendrücke. Eine Regel mit genau einer Taste (`enter` oder `tab`) trifft, wenn ein passendes Zeichen vorkommt. Eine Regel mit mehreren Tasten trifft bei `TypeText` nie.
7. **`ConfirmKey`-Validierung:** wie bei `Key` (Abschnitt 3): `ValidationError` bei leerer Liste, leerem Namen, `+` oder Leerraum im Namen, doppelter Taste nach Normalisierung.
8. **Reihenfolge in `VERIFY`:** zuerst Bildschirmgröße, dann Schleifenerkennung, dann Budget.
9. **Kleinigkeiten:** `DecisionError` hat das Attribut `usage`; `InMemoryRecorder()` hat keine Konstruktor-Argumente; `RunResult` ist per `==` vergleichbar; der Runner ruft `policy(task, action, limits)` positionell auf.

### Version 3.1 (freigegeben am 2026-12-04, Randfälle aus der Nachrunde des `test-writer`)
10. **StepRecord bei Absturz, Grundregel:** Jeder Aufruf von `decide` erzeugt genau einen StepRecord. Tritt ein Absturz (auch eine Ausnahme in `Recorder.append` oder in `observe` während `VERIFY`) ein, **bevor** der Ausgang des Schritts feststeht, ist der Ausgang `crash`. Steht er schon fest (z. B. Aktion ausgeführt, dann Absturz beim Beobachten), bleibt er (`executed`).
11. **`action` im StepRecord mit `crash`:** die entschiedene Aktion, wenn `decide` eine geliefert hat; `None`, wenn `decide` selbst abgestürzt ist.
12. **`ConfirmKey`:** speichert die Tasten normalisiert und sortiert wie `Key`.
13. **`Finish(failure)` und `RequestInput` bei überschrittenem Budget:** StepRecord-Ausgang `budget_exhausted` (Budget hat Vorrang, Abschnitt 6).

### Version 3.2 (freigegeben am 2026-12-06, offene Fragen des `test-writer` zu 3.1)
14. **Wann der Ausgang feststeht:** sobald der zuständige Baustein geantwortet hat (`decide` mit `DecisionError` → `decision_error`, `policy` mit `Deny` → `denied`, Mensch lehnt ab → `rejected`, `GoalCheck` → `goal_met` bzw. Zielprüfung negativ, `Finish(failure)`, `RequestInput`, Aktion ausgeführt → `executed`, Schleifenerkennung in `VERIFY` meldet Schleife → `loop_detected`; Budget-Vorrang nach Punkt 5 und 13 gilt weiter). Ein danach folgender Ausfall (z. B. `Recorder.append` beim Aufzeichnen von `FAULT`, `DENY`, `REJECTED`, `GOAL_MET`) ändert den Ausgang nicht mehr; der Lauf endet trotzdem in `CRASH`.
15. **Fail closed beim Aufzeichnen:** Jeder Übergang wird aufgezeichnet, **bevor** der nächste Baustein aufgerufen wird. Fällt der Recorder beim Aufzeichnen von `DECIDED` oder `ALLOW` aus, wird die Aktion nicht ausgeführt (Ausgang `crash`, `action` = entschiedene Aktion).
16. **Schleife ohne Fingerprint:** Stürzt `observe` in `VERIFY` ab, gibt es keinen Fingerprint danach und damit keine Schleifenerkennung: Der Schritt bleibt `executed`, auch bei der 3. gleichen Aktion; der Lauf endet in `CRASH`.

### Version 3.3 (freigegeben am 2026-12-06, Befunde aus dem Mutation Testing)
17. **Usage in der Aufzeichnung:** Jede verbuchte `Usage` steht **genau einmal** im Feld `usage` eines `RecordedEvent`, und zwar beim Übergang aus `DECIDE`, der auf den `decide`-Aufruf folgt (`DECIDED`, `CLAIM_SUCCESS`, `CLAIM_FAILURE`, `REQUEST_INPUT`, `FAULT`, `TOO_MANY_FAULTS`, `BUDGET_EXHAUSTED`). Alle anderen Ereignisse tragen `usage=None`. `DecisionError` ohne `usage` → `usage=None` (keine Angabe, nicht `Usage()`). Folge: Die Summe aller `usage` der Aufzeichnung ist gleich `RunResult.usage`, die Kosten pro Aufgabe lassen sich aus der Aufzeichnung allein rekonstruieren. Diese Summen-Garantie gilt für Läufe ohne Ausfall des Recorders (ein Ausfall endet ohnehin in `CRASH`). Eine `Usage()` mit lauter Nullen gilt als verbucht und wird als `Usage()` aufgezeichnet. Stürzt `decide` ab (keine `DecisionError`), wird nichts verbucht; `CRASH` trägt `usage=None`.
18. **Grund bei der Bestätigung:** Der Runner ruft `HumanGate.confirm(action, reason)` mit dem `reason` des `Confirm` der Policy auf, unverändert. So sieht der Mensch, welche Regel greift.
19. **`fingerprint` und `action` im `RecordedEvent`:** `START` trägt beides als `None`. `fingerprint` ist der Fingerprint der zuletzt aufgenommenen Beobachtung (`OBSERVED`: die gerade aufgenommene; `VERIFIED`: die nach der Ausführung). Stürzt `observe` in `VERIFY` ab, trägt das folgende Ereignis `fingerprint=None` (es gibt kein Bild nach der Aktion). `action` ist die Aktion des laufenden Schritts, sobald `decide` sie geliefert hat (z. B. `DECIDED`, `CLAIM_SUCCESS`); Ereignisse aus `VERIFY` (`VERIFIED`, `LOOP_DETECTED`, `SCREEN_MISMATCH`, `BUDGET_EXHAUSTED`) tragen noch die ausgeführte Aktion. Ereignisse aus `OBSERVE` und alle anderen ohne gelieferte Aktion tragen `None`.
20. **Texte in Tests:** `reason`, `detail` und Meldungen von Ausnahmen werden über ein Schlüsselwort mit Aussage geprüft (Regel, Grenzwert, Aktionsart, Zustand, Ereignis), nicht über den Wortlaut. Umformulieren bricht keine Tests; ein leerer oder ersetzter Text fällt auf.

### Version 3.4 (freigegeben am 2026-12-09, wiederholt abgelehntes Ziel und Bestätigung durch den Menschen)
21. **Wiederholt abgelehntes Ziel:** `RunConfig` bekommt `max_goal_rejections: int = 2`. Der Runner zählt pro Lauf jedes negative Ergebnis der Zielprüfung (`GOAL_NOT_MET`); ausgeführte Aktionen setzen diesen Zähler **nicht** zurück (anders als den Fehlerzähler). Erreicht der Zähler `max_goal_rejections`, wird statt `GOAL_NOT_MET` das neue Ereignis `RunEvent.GOAL_REJECTED_REPEATEDLY` (`goal_rejected_repeatedly`) ausgelöst, Übergang `GOAL_CHECK → BRAUCHT_INPUT`, neue `EndCause.GOAL_REJECTED` (`goal_rejected`). Der Schritt schließt mit `StepOutcome.GOAL_NOT_MET`. Die `reason` dieses Endes enthält das Wort „Ziel“, damit UI und Log den Grund erkennen. `RunResult.question`: „Der Agent hat mehrmals Erfolg gemeldet, das Ziel ist aber nicht erreicht. Was soll er tun?“ Vorrang bei gleichzeitigem Zutreffen: Budget überschritten (`BUDGET_EXHAUSTED`) vor `GOAL_REJECTED_REPEATEDLY` vor `TOO_MANY_FAULTS`.
22. **Warum die Schleifenerkennung das nicht abdeckt:** Ein `Finish(success)` wird nicht ausgeführt und zählt deshalb nicht für die Schleifenerkennung (Abschnitt 6). Aktionen wie `TypeText` ändern meist den Bildschirm. Jede ausgeführte Aktion setzt den Fehlerzähler zurück. Ein Modell, das abwechselnd handelt und Erfolg meldet, liefe sonst bis zum Schrittbudget.
23. **Zielprüfung durch den Menschen:** `RunnerDeps.goal_check` ist `GoalCheck | None`. Bei `None` fragt der Runner in `GOAL_CHECK` den Menschen über `human.ask` (`HumanGate.ask`, `docs/SPEC-RUECKFRAGE.md` Abschnitt 1) mit der Frage „Das Modell meldet: Ziel erreicht. Stimmt das? Antworte ja oder nein.“
    - Die Antwort wird mit `strip()` und ohne Groß-/Kleinschreibung verglichen. „ja“, „j“, „yes“, „y“ gelten als bestätigt → `GOAL_MET` (Schritt `goal_met`, `detail` sagt, dass der Mensch bestätigt hat).
    - Jede andere Antwort, `None` (keine Antwort, Timeout, Stopp) oder eine Ausnahme in `ask` gilt als nicht erreicht (fail closed). Der Ablauf ist dann wie bei `GOAL_NOT_MET` und zählt für Punkt 21.
    - Ein Nein des Menschen zählt wie eine maschinelle Ablehnung: für den Zähler `max_goal_rejections` (Punkt 21) und für den Fehlerzähler.
    - Ist das Budget erschöpft und `goal_check=None`, fragt der Runner den Menschen trotzdem nach dem Ziel. Antwort ja → `ERFOLG`; nein oder keine Antwort → `BUDGET_EXHAUSTED`. Mit maschineller Prüfung gilt weiter die Vorrangregel aus Punkt 21 (Budget vor `GOAL_REJECTED_REPEATEDLY` vor `TOO_MANY_FAULTS`).
    - Die Wartezeit zählt wie bei `confirm` und `ask` als Wartezeit des Menschen, nicht zum Zeitbudget.
    - Grund für den Ort im Runner: Nur er rechnet die Wartezeit heraus; so funktioniert es in Web-UI und Konsole gleich.
24. **Stopp durch den Menschen:** `RunEvent.STOPPED`, `EndCause.STOPPED_BY_HUMAN`, Übergang `(OBSERVE, STOPPED) → ABGEBROCHEN` und `RunnerDeps.stop_requested` sind in `docs/SPEC-DEMO-UI.md`, Abschnitt 2, spezifiziert.

## 10. Erwartete Tests (für den `test-writer`, Auswahl)
- **Property-based (Hypothesis):** Für beliebige Folgen von Entscheidungen, `DecisionError`s, Ausführungsfehlern, Bestätigungs-Antworten, Fingerprints und Zielprüfungen gilt: `run` endet in genau einem Endzustand ohne Ausnahme; `steps <= max_steps`; `len(history) == steps`; nach erschöpftem Budget keine Ausführung; keine `Deny`-Aktion und keine nicht bestätigte `Confirm`-Aktion erreicht `execute`; die Recorder-Ereignisse bilden einen gültigen Pfad durch die Tabelle und enden in `RunResult.state`.
- **Zustandsbasiert:** `RuleBasedStateMachine` für `transition` (alle erlaubten Paare, alle verbotenen werfen).
- **Beispiele:** jede Tabellenzeile außer `CRASH` aus unerreichbaren Lagen; jede Policy-Regel mit Rändern (`width-1` erlaubt, `width` verboten; Region-Ränder); Tasten-Normalisierung, Aliase, Teilmenge (`ctrl+enter`), unbekannte Taste; `TypeText` mit `\n` gegen `ConfirmKey(("enter",))` und `\t` gegen `ConfirmKey(("tab",))`; Steuerzeichen (z. B. `\x1b`, U+2028) → `Deny`; `Scroll` in einer `ConfirmRegion` → `Confirm`; abweichende Bildschirmgröße am Anfang und nach einer Aktion → `screen_mismatch`; Schleife genau bei der 3. gleichen Aktion; genau 30 Schritte möglich, kein 31.; Kosten-Grenze `>=` vor und `>` nach der Entscheidung; `Finish(success)` über Budget mit erreichtem Ziel → `ERFOLG`; `GoalCheck=False` → kein `ERFOLG`; Wartezeit beim Menschen zählt nicht; Ausnahmen in `GoalCheck`, `confirm`, `policy`, `observe`, `Recorder` wie in 8.7.
- **Beispiele zu 3.4:**
  - 2. Ablehnung der Zielprüfung → `BRAUCHT_INPUT`, Ursache `goal_rejected`, `question` gesetzt.
  - 1. Ablehnung läuft weiter (`GOAL_NOT_MET → OBSERVE`).
  - Ausgeführte Aktionen zwischen zwei Ablehnungen setzen den Zähler nicht zurück.
  - Budget überschritten hat Vorrang vor `GOAL_REJECTED_REPEATEDLY`.
  - `goal_check=None`: „ja“, „Y “, „yes“ → `ERFOLG`; „nein“, leere Antwort, `None` und eine Ausnahme in `ask` → nicht erreicht.
  - Wartezeit beim Menschen in `ask` zählt nicht zum Zeitbudget.
  - Ein Nein des Menschen zählt für den Fehlerzähler: mit `max_goal_rejections=5` und `max_consecutive_faults=3` führen 3× Nein ohne ausgeführte Aktion dazwischen zu `FEHLGESCHLAGEN`/`too_many_faults` (Übergang aus `GOAL_CHECK`). Eine ausgeführte Aktion dazwischen setzt den Fehlerzähler zurück, nicht aber den Ablehnungszähler.
  - Budget (Kosten, Tokens oder Zeit) erschöpft und `goal_check=None`: Der Mensch wird trotzdem genau einmal gefragt. Ja → `ERFOLG`/`goal_met`; nein, leere Antwort, `None` oder Ausnahme → `ABGEBROCHEN` mit der passenden Budget-Ursache (z. B. `budget_cost`). Das Schrittbudget wird nach der Entscheidung nicht geprüft (Abschnitt 6) und greift hier nicht.
  - Die `reason` des Endes `goal_rejected` enthält „Ziel“, bei maschineller Prüfung und nach zwei Nein des Menschen.
- **Typen:** Fakes erfüllen die Protocols unter `mypy --strict`.

## 12. Verbotene Fenster (2026-12-19)
- **Task-Feld `forbidden_windows`:** Tupel von Textteilen. Jeder Eintrag ist nicht leer, höchstens 100 Zeichen lang und enthält keine Steuerzeichen. Standard: leer.
- **Observation-Feld `windows`:** Titel der sichtbaren Fenster. In der Sandbox liest sie `xdotool`. Wird kein Fenster gefunden, ist die Liste leer; jeder andere Lesefehler ist ein Fehler wie beim Screenshot. Der Schutz wird nie still übersprungen.
- **Prüfung:** nach jeder Beobachtung, direkt nach der Prüfung der Bildschirmgröße. Enthält ein Fenstertitel einen Eintrag als Teilstring (Groß-/Kleinschreibung zählt), endet der Lauf sofort mit Event und `EndCause` `forbidden_window`, Endzustand `FEHLGESCHLAGEN`. Die Meldung nennt den Fenstertitel. Es folgen keine weitere Entscheidung und keine Aktion.
- **Grundsatz:** Der Harness greift ein, bevor etwas Irreversibles passiert, räumt danach aber nicht auf (kein Escape, kein Abbrechen-Klick). Solche Fehler zu vermeiden ist Aufgabe des Modells (Training).
- **Einsatz:** Beispiel GnuCash in `docs/SPEC-GNUCASH.md`, Abschnitt 12.
