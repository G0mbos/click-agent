"""Messreihe über `docker run` (docs/SPEC-MESSREIHE.md, Abschnitte 3.4 und 6).

Kein echtes Docker: `FakeDocker` schreibt eine Ereignisdatei in den gemounteten Ordner.
Kein Netz außer localhost (Vorab-Prüfung gegen einen lokalen `http.server` auf Port 0).
Festlegungen stehen im Modul-Doc von `click_agent.eval.series`.
"""

from __future__ import annotations

import logging
import socket
import tempfile
import threading
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from eval_fakes import FakeDocker, Outcome, write_events, write_task
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from click_agent.eval.aggregate import SeriesRun
from click_agent.eval.metrics import read_run
from click_agent.eval.series import (
    PreflightError,
    RunSpec,
    SeriesConfig,
    collect_runs,
    docker_argv,
    plan_runs,
    probe_endpoint,
    run_series,
)
from click_agent.model_choice import ModelChoice

HAIKU: ModelChoice = "claude-haiku-5-5"
SONNET: ModelChoice = "claude-sonnet-5-5"
OWL: ModelChoice = "gui-owl"
LEAK_PROBE = "sk-ant-TEST-geheim"  # gitleaks:allow (erfundener Test-Key)
TUNNEL = "ssh -N -L 8000:localhost:8000 gpu"
MARKER = "uebersprungen-kosten"


def make_config(
    root: Path,
    *,
    tasks: tuple[str, ...] = ("gnucash-a",),
    models: tuple[ModelChoice, ...] = (HAIKU,),
    repeat: int = 1,
    cap: str = "5",
    max_cost_usd: str = "0.30",
    max_seconds: float = 300.0,
    startup_seconds: float = 10.0,
    buffer: float = 30.0,
    env_file: Path | None = None,
) -> SeriesConfig:
    tasks_dir = root / "tasks"
    for task_id in tasks:
        write_task(
            tasks_dir,
            task_id,
            max_cost_usd=max_cost_usd,
            max_seconds=max_seconds,
            startup_seconds=startup_seconds,
        )
    return SeriesConfig(
        tasks=tasks,
        models=models,
        repeat=repeat,
        max_total_cost=Decimal(cap),
        out=root / "serie",
        image="click-agent-sandbox",
        env_file=env_file,
        tasks_dir=tasks_dir,
        timeout_buffer_s=buffer,
    )


def reachable() -> bool:
    return True


def never_probe() -> bool:
    msg = "Die Vorab-Prüfung darf ohne gui-owl nicht laufen."
    raise AssertionError(msg)


def key(run: SeriesRun) -> tuple[str, str, int]:
    return (run.model, run.task_id, run.repeat)


# --- plan_runs: verschränkte Reihenfolge ----------------------------------------------------------


def test_plan_interleaves_repeat_then_task_then_model(tmp_path: Path) -> None:
    plan = plan_runs(["a", "b"], [OWL, HAIKU], 2, tmp_path)
    assert [(s.repeat, s.task_id, s.model) for s in plan] == [
        (1, "a", OWL),
        (1, "a", HAIKU),
        (1, "b", OWL),
        (1, "b", HAIKU),
        (2, "a", OWL),
        (2, "a", HAIKU),
        (2, "b", OWL),
        (2, "b", HAIKU),
    ]


def test_plan_run_dir_is_model_task_run_number(tmp_path: Path) -> None:
    plan = plan_runs(["gnucash-porto"], [HAIKU], 3, tmp_path)
    assert [s.run_dir for s in plan] == [
        tmp_path / HAIKU / "gnucash-porto" / f"lauf-{n}" for n in (1, 2, 3)
    ]


def test_plan_size_is_product(tmp_path: Path) -> None:
    assert len(plan_runs(["a", "b", "c"], [OWL, HAIKU], 5, tmp_path)) == 30


def test_plan_rejects_repeat_below_one(tmp_path: Path) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        plan_runs(["a"], [HAIKU], 0, tmp_path)


def test_config_rejects_invalid_values(tmp_path: Path) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        make_config(tmp_path, repeat=0)
    with pytest.raises(ValueError):  # noqa: PT011
        make_config(tmp_path, cap="-1")
    with pytest.raises(ValueError):  # noqa: PT011
        make_config(tmp_path, tasks=())
    with pytest.raises(ValueError):  # noqa: PT011
        make_config(tmp_path, models=())


# --- docker_argv ----------------------------------------------------------------------------------


def spec_of(tmp_path: Path, model: ModelChoice = HAIKU) -> RunSpec:
    return RunSpec(
        model=model,
        task_id="gnucash-porto",
        repeat=2,
        run_dir=tmp_path / model / "gnucash-porto" / "lauf-2",
    )


def after(argv: list[str], flag: str) -> list[str]:
    return [argv[i + 1] for i, item in enumerate(argv[:-1]) if item == flag]


def test_docker_argv_contains_name_model_mount_image_and_task(tmp_path: Path) -> None:
    spec = spec_of(tmp_path)
    env_file = tmp_path / ".env"
    argv = docker_argv(spec, image="img:test", env_file=env_file, container_name="ca-eval-7")
    assert argv[:2] == ["docker", "run"]
    assert after(argv, "--name") == ["ca-eval-7"]
    assert after(argv, "--env-file") == [str(env_file)]
    assert "CLICK_AGENT_MODEL=claude-haiku-5-5" in after(argv, "-e")
    assert f"{spec.run_dir.resolve()}:/out" in after(argv, "-v")
    assert argv[-2:] == ["img:test", "gnucash-porto"]


def test_docker_argv_without_env_file_has_no_env_file_flag(tmp_path: Path) -> None:
    argv = docker_argv(spec_of(tmp_path, OWL), image="img", env_file=None, container_name="c")
    assert "--env-file" not in argv
    assert "CLICK_AGENT_MODEL=gui-owl" in after(argv, "-e")


def test_docker_argv_never_contains_key_values(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"ANTHROPIC_API_KEY={LEAK_PROBE}\nGUI_OWL_API_KEY={LEAK_PROBE}\n", encoding="utf-8"
    )
    argv = docker_argv(spec_of(tmp_path), image="img", env_file=env_file, container_name="c")
    joined = " ".join(argv)
    assert LEAK_PROBE not in joined
    assert "ANTHROPIC_API_KEY" not in joined
    assert "GUI_OWL_API_KEY" not in joined


# --- probe_endpoint (nur localhost) ---------------------------------------------------------------


def _server(status: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    return ThreadingHTTPServer(("127.0.0.1", 0), Handler)


@pytest.fixture(params=[200, 401, 404, 500])
def http_url(request: pytest.FixtureRequest) -> Iterator[str]:
    server = _server(request.param)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1/models"
    finally:
        server.shutdown()
        server.server_close()


def test_probe_accepts_any_http_answer(http_url: str) -> None:
    assert probe_endpoint(http_url, timeout_s=2.0) is True


def test_probe_rejects_closed_port() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    assert probe_endpoint(f"http://127.0.0.1:{port}/v1/models", timeout_s=2.0) is False


def test_probe_rejects_tunnel_without_server_behind() -> None:
    # `ssh -L` nimmt die Verbindung an und schließt sie sofort, wenn der Server fehlt.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]

    def accept_and_close() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:  # Listener schon geschlossen (Prüfung hat sich nicht verbunden)
            return
        conn.close()

    thread = threading.Thread(target=accept_and_close, daemon=True)
    thread.start()
    try:
        assert probe_endpoint(f"http://127.0.0.1:{port}/v1/models", timeout_s=2.0) is False
    finally:
        listener.close()


def test_probe_rejects_non_http_answer() -> None:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]

    def answer_garbage() -> None:
        try:
            conn, _ = listener.accept()
        except OSError:  # Listener schon geschlossen (Prüfung hat sich nicht verbunden)
            return
        with conn:
            conn.recv(1024)
            conn.sendall(b"SSH-2.0-OpenSSH\r\n")

    thread = threading.Thread(target=answer_garbage, daemon=True)
    thread.start()
    try:
        assert probe_endpoint(f"http://127.0.0.1:{port}/", timeout_s=2.0) is False
    finally:
        listener.close()


# --- run_series: Grundablauf ----------------------------------------------------------------------


def test_series_runs_every_planned_run_in_interleaved_order(tmp_path: Path) -> None:
    config = make_config(tmp_path, tasks=("gnucash-a", "gnucash-b"), models=(OWL, HAIKU), repeat=2)
    docker = FakeDocker()
    runs = run_series(config, docker=docker, probe=reachable)
    expected = [
        (OWL, "gnucash-a", 1),
        (HAIKU, "gnucash-a", 1),
        (OWL, "gnucash-b", 1),
        (HAIKU, "gnucash-b", 1),
        (OWL, "gnucash-a", 2),
        (HAIKU, "gnucash-a", 2),
        (OWL, "gnucash-b", 2),
        (HAIKU, "gnucash-b", 2),
    ]
    assert [key(r) for r in runs] == expected
    assert [(c.model, c.task_id, int(c.run_dir.name[5:])) for c in docker.calls] == expected
    assert all(r.status == "done" for r in runs)
    assert all(r.result is not None and r.result.end_state == "erfolg" for r in runs)


def test_each_run_mounts_its_own_directory(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL, HAIKU), repeat=2)
    docker = FakeDocker()
    run_series(config, docker=docker, probe=reachable)
    dirs = [c.run_dir for c in docker.calls]
    assert len(set(dirs)) == 4
    assert (config.out / HAIKU / "gnucash-a" / "lauf-2").resolve() in {d.resolve() for d in dirs}


def test_container_names_are_unique(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL, HAIKU), repeat=3)
    docker = FakeDocker()
    run_series(config, docker=docker, probe=reachable)
    names = [docker.container_name(c) for c in docker.calls]
    assert None not in names
    assert len(set(names)) == len(names)


def test_series_passes_env_file_and_image(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("X=1\n", encoding="utf-8")
    config = make_config(tmp_path, env_file=env_file)
    docker = FakeDocker()
    run_series(config, docker=docker, probe=reachable)
    argv = list(docker.calls[0].argv)
    assert after(argv, "--env-file") == [str(env_file)]
    assert argv[-2:] == ["click-agent-sandbox", "gnucash-a"]


def test_series_writes_report_into_out(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL, HAIKU))
    run_series(config, docker=FakeDocker(), probe=reachable)
    for name in ("runs.csv", "summary.csv", "bericht.html"):
        assert (config.out / name).is_file()


def test_results_are_read_from_event_files(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(HAIKU,))
    docker = FakeDocker(default=Outcome(end_event="loop_detected", cost=Decimal("0.07")))
    [run] = run_series(config, docker=docker, probe=reachable)
    assert run.result is not None
    assert run.result.end_state == "braucht_input"
    assert run.result.end_event == "loop_detected"
    assert run.result.cost_usd == Decimal("0.07")


def test_missing_task_file_fails_before_first_run(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    (config.tasks_dir / "gnucash-a.json").unlink()
    docker = FakeDocker()
    with pytest.raises(ValueError, match="gnucash-a"):
        run_series(config, docker=docker, probe=reachable)
    assert docker.calls == []


# --- Timeout --------------------------------------------------------------------------------------


def test_timeout_is_max_seconds_plus_startup_plus_buffer(tmp_path: Path) -> None:
    config = make_config(tmp_path, max_seconds=120.0, startup_seconds=15.0, buffer=30.0)
    docker = FakeDocker()
    run_series(config, docker=docker, probe=reachable)
    assert docker.calls[0].timeout_s == pytest.approx(165.0)


def test_timeout_kills_the_container_and_counts_the_run(tmp_path: Path) -> None:
    config = make_config(tmp_path, repeat=2)
    docker = FakeDocker(
        outcomes={(HAIKU, "gnucash-a", 1): Outcome(timeout=True, partial=True)},
    )
    runs = run_series(config, docker=docker, probe=reachable)
    assert docker.killed == [docker.container_name(docker.calls[0])]
    assert len(docker.calls) == 2  # die Serie läuft weiter
    first = runs[0]
    assert first.status == "done"
    assert first.result is not None
    assert first.result.end_state == "ungueltig"


def test_run_without_event_file_counts_as_invalid(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    docker = FakeDocker(default=Outcome(write_events=False))
    [run] = run_series(config, docker=docker, probe=reachable)
    assert run.status == "done"
    assert run.result is not None
    assert run.result.end_state == "ungueltig"
    assert run.result.task_id == "gnucash-a"


def test_no_kill_without_timeout(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    docker = FakeDocker()
    run_series(config, docker=docker, probe=reachable)
    assert docker.killed == []


# --- Vorab-Prüfung GUI-Owl ------------------------------------------------------------------------


def test_unreachable_gui_owl_stops_before_first_run(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(HAIKU, OWL))
    docker = FakeDocker()
    with pytest.raises(PreflightError) as error:
        run_series(config, docker=docker, probe=lambda: False)
    assert TUNNEL in str(error.value)
    assert docker.calls == []


def test_preflight_runs_once_when_gui_owl_is_used(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL,), repeat=3)
    probes: list[bool] = []

    def probe() -> bool:
        probes.append(True)
        return True

    run_series(config, docker=FakeDocker(), probe=probe)
    assert probes == [True]


def test_no_preflight_without_gui_owl(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(HAIKU, SONNET))
    runs = run_series(config, docker=FakeDocker(), probe=never_probe)
    assert len(runs) == 2


# --- Kostendeckel (fail closed) -------------------------------------------------------------------


def test_cloud_run_is_skipped_when_budget_would_exceed_cap(tmp_path: Path) -> None:
    # 0 + 0,30 ≤ 0,50 → läuft (kostet 0,25); 0,25 + 0,30 > 0,50 → übersprungen.
    config = make_config(tmp_path, repeat=3, cap="0.50", max_cost_usd="0.30")
    docker = FakeDocker(default=Outcome(cost=Decimal("0.25")))
    runs = run_series(config, docker=docker, probe=reachable)
    assert [r.status for r in runs] == ["done", "skipped_cost", "skipped_cost"]
    assert len(docker.calls) == 1
    assert [r.result is None for r in runs] == [False, True, True]


def test_skipped_run_leaves_marker_file(tmp_path: Path) -> None:
    config = make_config(tmp_path, repeat=2, cap="0.50", max_cost_usd="0.30")
    run_series(config, docker=FakeDocker(default=Outcome(cost=Decimal("0.25"))), probe=reachable)
    lauf = config.out / HAIKU / "gnucash-a"
    assert not (lauf / "lauf-1" / MARKER).exists()
    assert (lauf / "lauf-2" / MARKER).is_file()


def test_cap_exactly_reached_is_allowed(tmp_path: Path) -> None:
    # 0,30 + 0,30 = 0,60 ≤ 0,60 → der zweite Lauf darf noch starten, der dritte nicht.
    config = make_config(tmp_path, repeat=3, cap="0.60", max_cost_usd="0.30")
    docker = FakeDocker(default=Outcome(cost=Decimal("0.30")))
    runs = run_series(config, docker=docker, probe=reachable)
    assert [r.status for r in runs] == ["done", "done", "skipped_cost"]


def test_cap_below_task_budget_skips_every_cloud_run(tmp_path: Path) -> None:
    config = make_config(tmp_path, repeat=2, cap="0.29", max_cost_usd="0.30")
    docker = FakeDocker()
    runs = run_series(config, docker=docker, probe=reachable)
    assert [r.status for r in runs] == ["skipped_cost", "skipped_cost"]
    assert docker.calls == []


def test_cap_uses_actual_costs_not_budgets(tmp_path: Path) -> None:
    # Tatsächlich 0,01 pro Lauf: 0,02 + 0,30 ≤ 0,40 → alle drei laufen.
    config = make_config(tmp_path, repeat=3, cap="0.40", max_cost_usd="0.30")
    docker = FakeDocker(default=Outcome(cost=Decimal("0.01")))
    runs = run_series(config, docker=docker, probe=reachable)
    assert [r.status for r in runs] == ["done", "done", "done"]


def test_cap_counts_costs_of_invalid_runs(tmp_path: Path) -> None:
    # Ein abgeschnittener Lauf hat 0,25 verbraucht; das zählt (fail closed).
    config = make_config(tmp_path, repeat=2, cap="0.50", max_cost_usd="0.30")
    docker = FakeDocker(
        outcomes={(HAIKU, "gnucash-a", 1): Outcome(cost=Decimal("0.25"), partial=True)}
    )
    runs = run_series(config, docker=docker, probe=reachable)
    assert [r.status for r in runs] == ["done", "skipped_cost"]


def test_gui_owl_is_never_capped(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL, HAIKU), repeat=2, cap="0", max_cost_usd="0.30")
    docker = FakeDocker(default=Outcome(cost=Decimal(0)))
    runs = run_series(config, docker=docker, probe=reachable)
    assert {key(r): r.status for r in runs} == {
        (OWL, "gnucash-a", 1): "done",
        (HAIKU, "gnucash-a", 1): "skipped_cost",
        (OWL, "gnucash-a", 2): "done",
        (HAIKU, "gnucash-a", 2): "skipped_cost",
    }
    assert {c.model for c in docker.calls} == {OWL}


def test_cap_is_shared_by_all_cloud_models(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(HAIKU, SONNET), cap="0.50", max_cost_usd="0.30")
    docker = FakeDocker(default=Outcome(cost=Decimal("0.25")))
    runs = run_series(config, docker=docker, probe=never_probe)
    assert [r.status for r in runs] == ["done", "skipped_cost"]


def test_cap_uses_budget_of_the_respective_task(tmp_path: Path) -> None:
    config = make_config(tmp_path, tasks=("gnucash-a", "gnucash-b"), cap="0.40")
    write_task(config.tasks_dir, "gnucash-a", max_cost_usd="0.30")
    write_task(config.tasks_dir, "gnucash-b", max_cost_usd="0.10")
    docker = FakeDocker(default=Outcome(cost=Decimal("0.30")))
    runs = run_series(config, docker=docker, probe=reachable)
    # a: 0 + 0,30 ≤ 0,40 → läuft (0,30); b: 0,30 + 0,10 ≤ 0,40 → läuft auch.
    assert [r.status for r in runs] == ["done", "done"]


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    costs=st.lists(st.integers(min_value=0, max_value=30), min_size=1, max_size=8),
    cap_cents=st.integers(min_value=0, max_value=120),
)
def test_property_cap_is_never_exceeded(costs: list[int], cap_cents: int) -> None:
    # Jeder Lauf kostet höchstens sein Budget (0,30 $); dann bleibt die Summe ≤ Deckel.
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        config = make_config(
            root, repeat=len(costs), cap=str(Decimal(cap_cents) / 100), max_cost_usd="0.30"
        )
        outcomes: dict[tuple[str, str, int], Outcome] = {
            (HAIKU, "gnucash-a", n): Outcome(cost=Decimal(c) / 100)
            for n, c in enumerate(costs, start=1)
        }
        runs = run_series(config, docker=FakeDocker(outcomes=outcomes), probe=reachable)
        spent = sum((r.result.cost_usd for r in runs if r.result is not None), Decimal(0))
        assert spent <= config.max_total_cost
        assert len(runs) == len(costs)


def all_attempt_costs(out: Path) -> Decimal:
    """Kosten aller Ereignisdateien unter `out`, auch alter, ungültiger Versuche."""
    return sum((read_run(p).cost_usd for p in out.rglob("events-*.jsonl")), Decimal(0))


@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    first=st.lists(st.integers(min_value=0, max_value=30), min_size=1, max_size=5),
    second=st.lists(st.integers(min_value=0, max_value=30), min_size=5, max_size=5),
    cap_cents=st.integers(min_value=0, max_value=150),
)
def test_property_cap_counts_all_attempts(
    first: list[int], second: list[int], cap_cents: int
) -> None:
    # Erste Serie: alle Läufe brechen ab (ungültig, aber mit Kosten). Fortsetzen startet sie neu.
    # Über beide Versuche zusammen bleibt die Summe ≤ Deckel (fail closed).
    with tempfile.TemporaryDirectory() as directory:
        config = make_config(
            Path(directory),
            repeat=len(first),
            cap=str(Decimal(cap_cents) / 100),
            max_cost_usd="0.30",
        )
        broken = FakeDocker(
            outcomes={
                (HAIKU, "gnucash-a", n): Outcome(cost=Decimal(c) / 100, partial=True)
                for n, c in enumerate(first, start=1)
            },
            timestamp="20261211-100000",
        )
        run_series(config, docker=broken, probe=reachable)
        retry = FakeDocker(
            outcomes={
                (HAIKU, "gnucash-a", n): Outcome(cost=Decimal(c) / 100)
                for n, c in enumerate(second, start=1)
            },
            timestamp="20261211-130000",
        )
        run_series(config, docker=retry, probe=reachable)
        assert all_attempt_costs(config.out) <= config.max_total_cost


# --- Fortsetzen -----------------------------------------------------------------------------------


def test_resume_skips_runs_with_end_state_and_counts_them(tmp_path: Path) -> None:
    config = make_config(tmp_path, repeat=2)
    done_dir = config.out / HAIKU / "gnucash-a" / "lauf-1"
    write_events(done_dir, "gnucash-a", end_event="budget_exhausted", cost=Decimal("0.11"))
    docker = FakeDocker()
    runs = run_series(config, docker=docker, probe=reachable)
    assert [int(c.run_dir.name[5:]) for c in docker.calls] == [2]
    assert runs[0].status == "done"
    assert runs[0].result is not None
    assert runs[0].result.end_event == "budget_exhausted"
    assert runs[0].result.cost_usd == Decimal("0.11")


def test_resume_counts_existing_costs_towards_cap(tmp_path: Path) -> None:
    # 0,20 schon verbraucht: 0,20 + 0,30 > 0,45 → Lauf 2 wird übersprungen.
    config = make_config(tmp_path, repeat=2, cap="0.45", max_cost_usd="0.30")
    write_events(config.out / HAIKU / "gnucash-a" / "lauf-1", "gnucash-a", cost=Decimal("0.20"))
    docker = FakeDocker()
    runs = run_series(config, docker=docker, probe=reachable)
    assert docker.calls == []
    assert [r.status for r in runs] == ["done", "skipped_cost"]


def test_resume_restarts_run_with_invalid_event_file(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    run_dir = config.out / HAIKU / "gnucash-a" / "lauf-1"
    run_dir.mkdir(parents=True)
    (run_dir / "events-gnucash-a-20261211-100000.jsonl").write_bytes(b"")
    docker = FakeDocker()
    [run] = run_series(config, docker=docker, probe=reachable)
    assert len(docker.calls) == 1
    assert run.result is not None
    assert run.result.end_state == "erfolg"  # die neue (neueste) Datei zählt


def test_restart_keeps_old_invalid_event_file(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    run_dir = config.out / HAIKU / "gnucash-a" / "lauf-1"
    old = write_events(run_dir, "gnucash-a", timestamp="20261211-100000", cost=Decimal("0.05"))
    old.write_bytes(b"".join(old.read_bytes().splitlines(keepends=True)[:-1]))  # ohne Endzustand
    before = old.read_bytes()
    docker = FakeDocker(timestamp="20261211-130000")
    [run] = run_series(config, docker=docker, probe=reachable)
    assert len(docker.calls) == 1
    assert old.read_bytes() == before
    assert len(list(run_dir.glob("events-*.jsonl"))) == 2
    assert run.result is not None
    assert run.result.end_state == "erfolg"


def test_restart_counts_cost_of_old_invalid_attempt(tmp_path: Path) -> None:
    # Alter ungültiger Versuch von Lauf 1 kostete 0,25. Neustart von Lauf 1: 0,25 + 0,30 ≤ 0,80,
    # kostet 0,25 → zusammen 0,50; Lauf 2: 0,50 + 0,30 ≤ 0,80 → läuft (0,25 → 0,75);
    # Lauf 3: 0,75 + 0,30 > 0,80 → übersprungen. Ohne die alten Kosten liefe auch Lauf 3.
    config = make_config(tmp_path, repeat=3, cap="0.80", max_cost_usd="0.30")
    run_dir = config.out / HAIKU / "gnucash-a" / "lauf-1"
    old = write_events(run_dir, "gnucash-a", timestamp="20261211-100000", cost=Decimal("0.25"))
    old.write_bytes(b"".join(old.read_bytes().splitlines(keepends=True)[:-1]))
    docker = FakeDocker(default=Outcome(cost=Decimal("0.25")), timestamp="20261211-130000")
    runs = run_series(config, docker=docker, probe=reachable)
    assert [r.status for r in runs] == ["done", "done", "skipped_cost"]
    assert len(docker.calls) == 2


def test_old_invalid_attempt_alone_can_block_restart(tmp_path: Path) -> None:
    # 0,25 alt + 0,30 Budget > 0,50 → der ungültige Lauf wird nicht neu gestartet.
    config = make_config(tmp_path, cap="0.50", max_cost_usd="0.30")
    run_dir = config.out / HAIKU / "gnucash-a" / "lauf-1"
    old = write_events(run_dir, "gnucash-a", timestamp="20261211-100000", cost=Decimal("0.25"))
    old.write_bytes(b"".join(old.read_bytes().splitlines(keepends=True)[:-1]))
    docker = FakeDocker(timestamp="20261211-130000")
    [run] = run_series(config, docker=docker, probe=reachable)
    assert docker.calls == []
    assert run.status == "skipped_cost"
    assert (run_dir / MARKER).is_file()


def test_resume_reevaluates_runs_skipped_for_cost(tmp_path: Path) -> None:
    config = make_config(tmp_path, cap="5")
    run_dir = config.out / HAIKU / "gnucash-a" / "lauf-1"
    run_dir.mkdir(parents=True)
    (run_dir / MARKER).write_text("", encoding="utf-8")
    docker = FakeDocker()
    [run] = run_series(config, docker=docker, probe=reachable)
    assert len(docker.calls) == 1
    assert run.status == "done"
    assert not (run_dir / MARKER).exists()


def test_second_series_call_starts_nothing(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL, HAIKU), repeat=2)
    first = run_series(config, docker=FakeDocker(), probe=reachable)
    docker = FakeDocker()
    second = run_series(config, docker=docker, probe=reachable)
    assert docker.calls == []
    assert second == first


# --- collect_runs (für `eval report`) -------------------------------------------------------------


def test_collect_runs_reads_series_folder(tmp_path: Path) -> None:
    config = make_config(tmp_path, models=(OWL, HAIKU), repeat=2, cap="0.50")
    docker = FakeDocker(default=Outcome(cost=Decimal("0.25")))
    runs = run_series(config, docker=docker, probe=reachable)
    collected = collect_runs(config.out)
    assert sorted(collected, key=key) == sorted(runs, key=key)
    assert [key(r) for r in collected] == sorted(key(r) for r in collected)
    assert any(r.status == "skipped_cost" for r in collected)


def test_collect_runs_counts_empty_run_folder_as_invalid(tmp_path: Path) -> None:
    (tmp_path / HAIKU / "gnucash-a" / "lauf-1").mkdir(parents=True)
    write_events(tmp_path / OWL / "gnucash-a" / "lauf-1", "gnucash-a")
    marker_dir = tmp_path / HAIKU / "gnucash-a" / "lauf-2"
    marker_dir.mkdir(parents=True)
    (marker_dir / MARKER).write_text("", encoding="utf-8")
    (tmp_path / "runs.csv").write_text("alt\n", encoding="utf-8")  # alter Bericht stört nicht
    collected = {key(r): r for r in collect_runs(tmp_path)}
    assert set(collected) == {
        (HAIKU, "gnucash-a", 1),
        (HAIKU, "gnucash-a", 2),
        (OWL, "gnucash-a", 1),
    }
    empty = collected[(HAIKU, "gnucash-a", 1)]
    assert empty.status == "done"
    assert empty.result is not None
    assert empty.result.end_state == "ungueltig"
    assert collected[(HAIKU, "gnucash-a", 2)].status == "skipped_cost"
    assert collected[(HAIKU, "gnucash-a", 2)].result is None


def test_collect_runs_of_empty_folder_is_empty(tmp_path: Path) -> None:
    assert collect_runs(tmp_path) == []


# --- Keine Keys in Ausgaben -----------------------------------------------------------------------


def test_series_never_leaks_key_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"ANTHROPIC_API_KEY={LEAK_PROBE}\nGUI_OWL_API_KEY={LEAK_PROBE}\n", encoding="utf-8"
    )
    config = make_config(tmp_path, models=(OWL, HAIKU), repeat=2, cap="0.50", env_file=env_file)
    docker = FakeDocker(
        outcomes={(OWL, "gnucash-a", 1): Outcome(timeout=True, partial=True)},
        default=Outcome(cost=Decimal("0.25")),
    )
    run_series(config, docker=docker, probe=reachable)
    captured = capsys.readouterr()
    assert LEAK_PROBE not in captured.out
    assert LEAK_PROBE not in captured.err
    assert LEAK_PROBE not in caplog.text
    for call in docker.calls:
        assert LEAK_PROBE not in " ".join(call.argv)
    for path in config.out.rglob("*"):
        if path.is_file():
            assert LEAK_PROBE.encode() not in path.read_bytes(), path


def test_preflight_message_has_no_key(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"GUI_OWL_API_KEY={LEAK_PROBE}\n", encoding="utf-8")
    config = make_config(tmp_path, models=(OWL,), env_file=env_file)
    with pytest.raises(PreflightError) as error:
        run_series(config, docker=FakeDocker(), probe=lambda: False)
    assert LEAK_PROBE not in str(error.value)
