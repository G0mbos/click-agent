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

Models: Claude through the Anthropic SDK. Claude Sonnet 5.5 is used for measurements, Claude Haiku 5.5 for debugging. A local model (GUI-Owl-1.5-8B via vLLM) is planned but **not implemented yet**; see [docs/PROJEKT.md](docs/PROJEKT.md), section 8.

## Status

Milestone 1 (basis with Claude) is done. It consists of twelve building blocks, each with a specification in `docs/`:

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

Next steps (local model on a GPU server, quantisation comparison, caching, measurement series, final report) are listed in [docs/PROJEKT.md](docs/PROJEKT.md), section 8.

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
| `deciders/` | Model adapters. Claude adapter and client, Pillow image scaler. A local GUI-Owl adapter will live here |
| `sandbox/` | The environment inside the container: X11 commands via xdotool, Chromium control over CDP, DOM and accessibility-tree access, goal checks, human gate |
| `ui/` | Demo UI: web app, live screen, event stream, session handling |
| `record/` | Event recording (JSONL, in-memory for tests) |
| `cli.py` | Entry point: `python -m click_agent run <task.json>` and `ui` |

Budgets and policy live in `core/` (`budget.py`, `policy.py`), so they apply to every model the same way. Tasks are JSON files in `sandbox/tasks/` (`web.json`, `rechner.json`), validated with Pydantic.

## Quick start

Prerequisites: Python 3.12, [uv](https://docs.astral.sh/uv/), Docker, and an Anthropic API key.

```bash
uv sync                                   # install the environment from uv.lock
cp .env.example .env                      # then set ANTHROPIC_API_KEY in .env
docker build -f sandbox/Dockerfile -t click-agent-sandbox .
```

`.env` is git-ignored. Never commit it.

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
| Specifications, building blocks 1-12 | [Laufkern](docs/SPEC-LAUFKERN.md), [Geometrie](docs/SPEC-GEOMETRIE.md), [Claude-Adapter](docs/SPEC-CLAUDE-ADAPTER.md), [Image-Scaler](docs/SPEC-IMAGE-SCALER.md), [Claude-Client](docs/SPEC-CLAUDE-CLIENT.md), [Sandbox](docs/SPEC-SANDBOX.md), [Demo-UI](docs/SPEC-DEMO-UI.md), [Robustheit](docs/SPEC-ROBUSTHEIT.md), [Rechner](docs/SPEC-RECHNER.md), [Web-DOM](docs/SPEC-WEB-DOM.md), [Browser-Toolset](docs/SPEC-BROWSER-TOOLSET.md), [Rückfrage](docs/SPEC-RUECKFRAGE.md) |
| Research | [Computer Use](docs/RECHERCHE-COMPUTER-USE.md), [Uncertainty detection](docs/RECHERCHE-UNSICHERHEIT.md), [Harness](docs/RECHERCHE-HARNESS.md), [Claude adapter](docs/RECHERCHE-CLAUDE-ADAPTER.md), [Anthropic quickstart](docs/RECHERCHE-ANTHROPIC-QUICKSTART.md), [Browser toolset](docs/RECHERCHE-BROWSER-TOOLSET.md), [Context size and handoffs](docs/RECHERCHE-KONTEXT.md) |
| Security notes | [docs/SECURITY-GUIDE-NOTIZEN.md](docs/SECURITY-GUIDE-NOTIZEN.md) |
| Instructions for Claude Code sessions | [CLAUDE.md](CLAUDE.md) |
