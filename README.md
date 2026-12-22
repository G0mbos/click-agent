# Click Agent

A click agent that operates arbitrary programs, web and desktop, through screenshots. It runs inside its own agent harness: a loop of **observe, decide, act, verify**, wrapped in hard limits.

Public for viewing; no license, all rights reserved.

## What it is

The agent sees a program only as a screenshot, decides on the next action (click, type, scroll, key press, wait) and checks the result against a defined goal. The model is replaceable; the harness around it is deterministic.

The agent is meant to be **predictable and bounded**:

- **Only the given task.** Every action is checked against the task by a policy before it runs. Irreversible actions (submit, delete, pay, send data out) need a confirmation.
- **Hard budgets** for steps, cost and time. When one is used up, the run stops.
- **A guaranteed end state.** Every run ends in exactly one of: `ERFOLG` (goal reached and verified), `BRAUCHT_INPUT` (the agent needs an answer from the human), `FEHLGESCHLAGEN` (failed) or `ABGEBROCHEN` (aborted, e.g. budget exhausted or stopped by the human).
- **Escalation up to a question to the human** when the agent is unsure.
- **Sandbox only.** The agent runs in a Docker container, never on the host. Everything on the screen is treated as data, never as instructions (protection against prompt injection).

Models: Claude Sonnet 5.5 (Anthropic SDK) is the reference and the fallback, Claude Haiku 5.5 is used for debugging. The local model is GUI-Owl-1.5-8B (FP8, served by vLLM) with the LoRA adapter `owl-ft`, fine-tuned for one workflow (see Results).

## Status

- **Milestone 1** (basis with Claude): done, twelve building blocks.
- **Milestone 2:** GUI-Owl adapter (local model via vLLM), selectable in the CLI and the web UI.
- **Milestone 3:** GnuCash as target program (cash booking, goal check against its SQLite file), measurement series, cycle detection, planner, training data and fine-tuning (QLoRA adapter `owl-ft` on GUI-Owl-1.5-8B). Blocks 18 and 19 are not finished (see the table).

Open items and the next steps are in [docs/PROJEKT.md](docs/PROJEKT.md), section 8. Each building block has a specification in `docs/`:

| # | Building block | Specification |
|---|---|---|
| 1 | Run core: state machine, policy, budgets, runner | [SPEC-LAUFKERN](docs/SPEC-LAUFKERN.md) |
| 2 | Coordinates and screen geometry | [SPEC-GEOMETRIE](docs/SPEC-GEOMETRIE.md) |
| 3 | Claude adapter (decider) | [SPEC-CLAUDE-ADAPTER](docs/SPEC-CLAUDE-ADAPTER.md) |
| 4 | Pillow image scaler | [SPEC-IMAGE-SCALER](docs/SPEC-IMAGE-SCALER.md) |
| 5 | Real Claude client and live test | [SPEC-CLAUDE-CLIENT](docs/SPEC-CLAUDE-CLIENT.md) |
| 6 | Sandbox (Docker), CLI, demo video | [SPEC-SANDBOX](docs/SPEC-SANDBOX.md) |
| 7 | Demo UI with live screen, stop button, reasoning | [SPEC-DEMO-UI](docs/SPEC-DEMO-UI.md) |
| 8 | Robustness: wait after actions, SDK retries, prompt | [SPEC-ROBUSTHEIT](docs/SPEC-ROBUSTHEIT.md) |
| 9 | Desktop target: calculator (galculator), goal check via clipboard | [SPEC-RECHNER](docs/SPEC-RECHNER.md) |
| 10 | Web target via the DOM (Chromium, Playwright over CDP) | [SPEC-WEB-DOM](docs/SPEC-WEB-DOM.md) |
| 11 | Website via the accessibility tree (`browser_toolset`) | [SPEC-BROWSER-TOOLSET](docs/SPEC-BROWSER-TOOLSET.md) |
| 12 | Answering agent questions in the web UI, app logs, one event file per run | [SPEC-RUECKFRAGE](docs/SPEC-RUECKFRAGE.md) |
| 13 | GUI-Owl adapter and model choice (local, vLLM) | [SPEC-GUI-OWL-ADAPTER](docs/SPEC-GUI-OWL-ADAPTER.md) |
| 14 | Target program GnuCash with SQLite goal check | [SPEC-GNUCASH](docs/SPEC-GNUCASH.md) |
| 15 | Measurement series and metrics | [SPEC-MESSREIHE](docs/SPEC-MESSREIHE.md) |
| 16 | Cycle detection with feedback to the model | [SPEC-ZYKLUS](docs/SPEC-ZYKLUS.md) |
| 17 | Planner: run a checked plan step by step, placeholders | [SPEC-PLANER](docs/SPEC-PLANER.md) |
| 18 | Create plans: Claude drafts plans from locally anonymised tasks (status: specification only) | [SPEC-PLAN-ERSTELLEN](docs/SPEC-PLAN-ERSTELLEN.md) |
| 19 | Assign free text to a plan locally with GUI-Owl, confirm values (status: in progress) | [SPEC-ZUORDNEN](docs/SPEC-ZUORDNEN.md) |
| 20/21 | Training data (recorded demonstration, provenance rule, export) and fine-tuning | [SPEC-TRAININGSDATEN](docs/SPEC-TRAININGSDATEN.md) |

## Results (run 1)

Workflow: cash booking in GnuCash 4.13 (date, receipt, text, counter account, amount), goal check against the SQLite file including the booking direction. 30 identical tasks with random values, no plan; success = exit code 0 and correct booking direction in the database. Wilson 95 % interval. Full report: [docs/BERICHT.md](docs/BERICHT.md). Run 2 (adapter `owl-ft2`) will be added there.

| Measure | local `owl-ft` | Sonnet 5.5 | hybrid (estimate) |
|---|---|---|---|
| Success rate | 23/30 = 77 % (59-88 %) | 28/30 = 93 % (79-98 %) | 28/30 = 93 % |
| Median duration per run | 98 s | 40 s | local + Sonnet for 7/30 |
| Median steps (successful) | 17 | 9 | - |
| API cost | 0 $ | 0.063 $ per run, 0.067 $ per success | 0.018 $ per success |

Single-step action accuracy on 57 validation steps: 51/57 (89 %) with the adapter, 12/57 (21 %) with the base model. Limits: one workflow in one program, a different start state failed in run 1 (0/20), the hybrid figure is calculated from the same 30 tasks.

**Demo video:** [docs/media/barbuchung-owl-ft.mp4](docs/media/barbuchung-owl-ft.mp4): the local model `owl-ft` books a cash entry in GnuCash (18 steps, about 110 s, goal reached). All values are invented.

## Architecture

```
            task file (JSON): goal, allowed actions, confirm rules, budget
                                   |
                                   v
   +-------------------- core: Runner (state machine) --------------------+
   |   OBSERVE --> DECIDE --> POLICY --> ACT --> VERIFY --> (repeat/end)   |
   |      |           |         |          |        |                      |
   |  Environment  Decider   Policy     Environment GoalCheck             |
   |  (screenshot) (model)  + Budget   (execute)    (end state)           |
   +------------------------------------------------------------------------+
        |               |                 |               |
     sandbox/        deciders/          record/          ui/
   X11, Chromium,   Claude adapter,    JSONL events    Starlette app,
   galculator,      image scaler,      per run         noVNC live view,
   DOM / a11y tree  Claude client                      stop, questions
```

Package layout in `src/click_agent/`:

| Package | Role |
|---|---|
| `domain/` | Plain data types: actions, task, screen geometry and coordinate conversion |
| `core/` | The harness: state machine, policy checks, budgets, runner. No model or I/O code; it talks to protocols only |
| `deciders/` | Model adapters: Claude adapter and client, GUI-Owl adapter and client (local, OpenAI-compatible vLLM endpoint), Pillow image scaler, plan decider (runs a plan step by step) |
| `sandbox/` | The environment inside the container: X11 commands via xdotool, Chromium control over CDP, DOM and accessibility-tree access, goal checks, human gate |
| `ui/` | Demo UI: web app, live screen, event stream, session handling |
| `record/` | Event recording (JSONL, in-memory for tests) |
| `eval/` | Measurement series: metrics per run, aggregation, report (`runs.csv`, `summary.csv`, `bericht.html`), series over `docker run` |
| `cli.py` | Entry point: `python -m click_agent run <task.json>`, `ui`, and the `trainingsdaten` subcommands |
| root modules | `taskfile` (task file), `model_choice` (model selection), `planfile` (plan format, placeholders), `values` (placeholder normalisation), `assign` (free text to plan), `plancreate` (create plans), `trace` (per-step image and decision), `recording` and `fromrecording` (record a demonstration, build a plan from it), `generator` (training and measurement tasks), `export` (ms-swift training format) |

Budgets and policy live in `core/` (`budget.py`, `policy.py`), so they apply to every model the same way. Tasks are JSON files in `sandbox/tasks/`, validated with Pydantic.

## Quick start

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker, an Anthropic API key for Sonnet, and for the local model a GPU server running vLLM. Full setup (environment variables, GPU server, SSH tunnel): [docs/SETUP.md](docs/SETUP.md).

```bash
uv sync                                   # install the environment from uv.lock
cp .env.example .env                      # then set the keys in .env
docker build -f sandbox/Dockerfile -t click-agent-sandbox .
```

`.env` is git-ignored. Never commit it.

**One command, whole demo** (generates a cash-booking task with random values, runs it in the sandbox, stores video and events; the exit code is the result of the run). Call it from the repository root in Git Bash:

```bash
scripts/barbuchung_demo.sh --modell owl-ft    # local fine-tuned model
scripts/barbuchung_demo.sh --modell sonnet    # Claude Sonnet 5.5
```

**Demo UI** (live screen, stop button, the agent's reasoning, answering its questions):

```bash
docker run --rm -it --env-file .env -p 127.0.0.1:8080:8080 -v "${PWD}/out:/out" click-agent-sandbox ui
```

Then open <http://127.0.0.1:8080>. Port 8080 is bound to localhost only.

**Headless runs** with a recorded video:

```bash
docker run --rm -i --env-file .env -v "${PWD}/out:/out" click-agent-sandbox web      # order form in Chromium
docker run --rm -i --env-file .env -v "${PWD}/out:/out" click-agent-sandbox rechner  # calculator: 127 x 48 - 1234
```

Outputs go to `out/`: the video (`<task>.mp4`), one event file per run (`events-<task>-<timestamp>.jsonl`) and the logs of the controlled program (`<task>-app.log`). Runs cost real API money; the budget in each task file limits it. For the exact container flow, see [docs/SPEC-SANDBOX.md](docs/SPEC-SANDBOX.md).

## Quality

- **Tests:** 4063 tests, about five lines of test code per line of production code, 97 % coverage. Tests are written from the specification before the code exists.
- **Static checks:** `mypy --strict`, `ruff` (including security rules), formatting check.
- **Mutation testing** with mutmut: run core 91.9 %, coordinates 96.3 %, Claude adapter 98.6 %, image scaler 80.6 %. The surviving mutants were reviewed; they are equivalent mutants or message texts (see [docs/PROTOKOLL.md](docs/PROTOKOLL.md)).
- **Secrets:** gitleaks in pre-commit and in CI.
- **CI** on pull requests: checks (ruff, mypy, pytest), then an optional Claude security gate that runs only on PRs with the label `security-review` and only if the free checks pass.

```bash
uv run pytest                       # tests without e2e
uv run pytest -m e2e                # end-to-end tests
uv run mypy                         # strict type check
uv run ruff check; uv run ruff format --check
uv run pre-commit run --all-files
```

More in [docs/TEST-STRATEGIE.md](docs/TEST-STRATEGIE.md).

## How AI was used

The project was developed with Claude Code in a multi-agent workflow with separated roles:

| Role | Model | Task |
|---|---|---|
| Main agent | Opus | Plans, writes the specification, delegates, explains. Writes no code |
| `researcher` | Opus | Researches documentation, versions and alternatives before anything is built |
| `test-writer` | Opus | Writes the tests from the specification before the code exists, and shows they fail for the right reason |
| `developer` | Sonnet | Makes the tests pass. May not change them |
| `verifier` | Sonnet | Runs all checks and is the only role that commits |
| `doku` | Sonnet | Writes the versioned documentation (`docs/**`, `CLAUDE.md`, `README.md`); the only role allowed to change it (rule D3) |

The order for each feature or bugfix: specification, tests (own commit), implementation, verification, commit. Because the tests are written independently of the code, they check the intended behaviour and not what the code happens to do.

The rules are **enforced technically, not just written down**: the Claude Code hook `.claude/hooks/guard.py` blocks commits and pushes to `main`, force-push, `--no-verify`, and edits of tests by the `developer`, and it enforces the role split; `scripts/check_tests_unchanged.py` verifies that the tests are unchanged; pre-commit and CI repeat the checks. The rule list is in [docs/HARNESS-REGELN.md](docs/HARNESS-REGELN.md); a diagram is in [docs/ARBEITSWEISE.html](docs/ARBEITSWEISE.html) (open it in a browser). The agent definitions are in `.claude/agents/`.

Every problem, the options considered and the decision with its reason are logged in [docs/PROTOKOLL.md](docs/PROTOKOLL.md).

## Documentation

The documentation is written in German.

| Topic | Files |
|---|---|
| Project: goal, scope, measures, architecture, risks, milestones | [docs/PROJEKT.md](docs/PROJEKT.md) |
| Decision log (newest first) | [docs/PROTOKOLL.md](docs/PROTOKOLL.md) |
| Working method with diagram | [docs/ARBEITSWEISE.html](docs/ARBEITSWEISE.html) |
| Enforced rules and maintenance | [docs/HARNESS-REGELN.md](docs/HARNESS-REGELN.md), [docs/HARNESS-PFLEGE.md](docs/HARNESS-PFLEGE.md) |
| Test strategy | [docs/TEST-STRATEGIE.md](docs/TEST-STRATEGIE.md) |
| Results report (run 1) and setup guide | [docs/BERICHT.md](docs/BERICHT.md), [docs/SETUP.md](docs/SETUP.md) |
| Specifications, building blocks 1-21 | [GUI-Owl-Adapter](docs/SPEC-GUI-OWL-ADAPTER.md), [GnuCash](docs/SPEC-GNUCASH.md), [Messreihe](docs/SPEC-MESSREIHE.md), [Zyklus](docs/SPEC-ZYKLUS.md), [Planer](docs/SPEC-PLANER.md), [Plan erstellen](docs/SPEC-PLAN-ERSTELLEN.md), [Zuordnen](docs/SPEC-ZUORDNEN.md), [Trainingsdaten](docs/SPEC-TRAININGSDATEN.md), [Laufkern](docs/SPEC-LAUFKERN.md), [Geometrie](docs/SPEC-GEOMETRIE.md), [Claude-Adapter](docs/SPEC-CLAUDE-ADAPTER.md), [Image-Scaler](docs/SPEC-IMAGE-SCALER.md), [Claude-Client](docs/SPEC-CLAUDE-CLIENT.md), [Sandbox](docs/SPEC-SANDBOX.md), [Demo-UI](docs/SPEC-DEMO-UI.md), [Robustheit](docs/SPEC-ROBUSTHEIT.md), [Rechner](docs/SPEC-RECHNER.md), [Web-DOM](docs/SPEC-WEB-DOM.md), [Browser-Toolset](docs/SPEC-BROWSER-TOOLSET.md), [Rückfrage](docs/SPEC-RUECKFRAGE.md) |
| Research | [Computer Use](docs/RECHERCHE-COMPUTER-USE.md), [Uncertainty detection](docs/RECHERCHE-UNSICHERHEIT.md), [Harness](docs/RECHERCHE-HARNESS.md), [Claude adapter](docs/RECHERCHE-CLAUDE-ADAPTER.md), [Anthropic quickstart](docs/RECHERCHE-ANTHROPIC-QUICKSTART.md), [Browser toolset](docs/RECHERCHE-BROWSER-TOOLSET.md), [Context size and handoffs](docs/RECHERCHE-KONTEXT.md) |
| Security notes | [docs/SECURITY-GUIDE-NOTIZEN.md](docs/SECURITY-GUIDE-NOTIZEN.md) |
| Instructions for Claude Code sessions | [CLAUDE.md](CLAUDE.md) |
