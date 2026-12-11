"""CLI `eval run` und `eval report` (docs/SPEC-MESSREIHE.md, Abschnitt 3.4).

Kein Docker, kein Netz: `run_series`, `collect_runs` und `write_report` werden ersetzt, und zwar
im definierenden Modul und (falls dort importiert) in `click_agent.cli`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import pytest

from click_agent import cli
from click_agent.eval import report, series
from click_agent.eval.aggregate import SeriesRun, Summary
from click_agent.eval.series import Docker, PreflightError, SeriesConfig

LEAK_PROBE = "sk-ant-TEST-geheim"  # erfundener Wert, darf nirgends erscheinen
TUNNEL = "ssh -N -L 8000:localhost:8000 gpu"


@dataclass
class SeriesSpy:
    configs: list[SeriesConfig] = field(default_factory=list)
    dockers: list[Docker] = field(default_factory=list)
    probes: list[Callable[[], bool]] = field(default_factory=list)
    error: Exception | None = None

    def __call__(
        self, config: SeriesConfig, *, docker: Docker, probe: Callable[[], bool]
    ) -> list[SeriesRun]:
        self.configs.append(config)
        self.dockers.append(docker)
        self.probes.append(probe)
        if self.error is not None:
            raise self.error
        return []


@dataclass
class ReportSpy:
    collected: list[Path] = field(default_factory=list)
    written: list[tuple[list[SeriesRun], list[Summary], Path]] = field(default_factory=list)

    def collect(self, out: Path) -> list[SeriesRun]:
        self.collected.append(out)
        return []

    def write(self, runs: Sequence[SeriesRun], summaries: Sequence[Summary], out_dir: Path) -> None:
        self.written.append((list(runs), list(summaries), out_dir))


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> SeriesSpy:
    fake = SeriesSpy()
    monkeypatch.setattr(series, "run_series", fake)
    monkeypatch.setattr(cli, "run_series", fake, raising=False)
    return fake


@pytest.fixture
def report_spy(monkeypatch: pytest.MonkeyPatch) -> ReportSpy:
    fake = ReportSpy()
    monkeypatch.setattr(series, "collect_runs", fake.collect)
    monkeypatch.setattr(cli, "collect_runs", fake.collect, raising=False)
    monkeypatch.setattr(report, "write_report", fake.write)
    monkeypatch.setattr(cli, "write_report", fake.write, raising=False)
    return fake


def exit_code(argv: list[str]) -> int:
    try:
        return cli.main(argv)
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else 2


def eval_run(out: Path, *extra: str) -> list[str]:
    return [
        "eval",
        "run",
        "--tasks",
        "gnucash-porto,gnucash-kunde",
        "--models",
        "gui-owl,claude-haiku-5-5",
        "--repeat",
        "5",
        "--max-total-cost",
        "5",
        "--out",
        str(out),
        *extra,
    ]


# --- eval run -------------------------------------------------------------------------------------


def test_eval_run_builds_config_from_options(tmp_path: Path, spy: SeriesSpy) -> None:
    env_file = tmp_path / ".env"
    argv = eval_run(tmp_path / "serie", "--env-file", str(env_file), "--image", "img:1")
    assert cli.main(argv) == 0
    [config] = spy.configs
    assert config.tasks == ("gnucash-porto", "gnucash-kunde")
    assert config.models == ("gui-owl", "claude-haiku-5-5")
    assert config.repeat == 5
    assert config.max_total_cost == Decimal("5")
    assert config.out == tmp_path / "serie"
    assert config.env_file == env_file
    assert config.image == "img:1"


def test_eval_run_defaults(tmp_path: Path, spy: SeriesSpy) -> None:
    assert cli.main(eval_run(tmp_path / "serie")) == 0
    [config] = spy.configs
    assert config.image == "click-agent-sandbox"


def test_eval_run_cost_is_exact_decimal(tmp_path: Path, spy: SeriesSpy) -> None:
    argv = eval_run(tmp_path / "serie")
    argv[argv.index("--max-total-cost") + 1] = "0.10"
    assert cli.main(argv) == 0
    assert spy.configs[0].max_total_cost == Decimal("0.10")


def test_eval_run_hands_over_docker_and_probe(tmp_path: Path, spy: SeriesSpy) -> None:
    cli.main(eval_run(tmp_path / "serie"))
    [docker] = spy.dockers
    assert callable(getattr(docker, "run", None))
    assert callable(getattr(docker, "kill", None))
    assert callable(spy.probes[0])


@pytest.mark.parametrize(
    ("option", "value"),
    [
        pytest.param("--models", "gpt-4", id="unbekanntes-modell"),
        pytest.param("--models", "gui-owl,claude-opus", id="ein-modell-unbekannt"),
        pytest.param("--max-total-cost", "-1", id="negativer-deckel"),
        pytest.param("--max-total-cost", "fünf", id="deckel-keine-zahl"),
        pytest.param("--repeat", "0", id="null-wiederholungen"),
        pytest.param("--tasks", "", id="keine-aufgabe"),
    ],
)
def test_eval_run_rejects_invalid_options(
    tmp_path: Path, spy: SeriesSpy, option: str, value: str
) -> None:
    argv = eval_run(tmp_path / "serie")
    argv[argv.index(option) + 1] = value
    assert exit_code(argv) == 2
    assert spy.configs == []


def test_eval_run_needs_no_keys_on_host(
    tmp_path: Path, spy: SeriesSpy, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keys liegen nur in der env-Datei für den Container; der Host braucht sie nicht.
    for name in ("ANTHROPIC_API_KEY", "GUI_OWL_API_KEY", "GUI_OWL_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    assert cli.main(eval_run(tmp_path / "serie")) == 0
    assert len(spy.configs) == 1


def test_eval_run_preflight_error_exits_with_hint(
    tmp_path: Path, spy: SeriesSpy, capsys: pytest.CaptureFixture[str]
) -> None:
    spy.error = PreflightError(f"GUI-Owl nicht erreichbar. Tunnel starten: {TUNNEL}")
    code = exit_code(eval_run(tmp_path / "serie"))
    assert code != 0
    assert TUNNEL in capsys.readouterr().err


def test_eval_run_unknown_task_exits_with_error(
    tmp_path: Path, spy: SeriesSpy, capsys: pytest.CaptureFixture[str]
) -> None:
    spy.error = ValueError("Aufgabendatei nicht lesbar: gnucash-gibtsnicht")
    assert exit_code(eval_run(tmp_path / "serie")) == 2
    assert "gnucash-gibtsnicht" in capsys.readouterr().err


def test_eval_run_never_prints_key_values(
    tmp_path: Path,
    spy: SeriesSpy,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(f"ANTHROPIC_API_KEY={LEAK_PROBE}\n", encoding="utf-8")
    monkeypatch.setenv("ANTHROPIC_API_KEY", LEAK_PROBE)
    spy.error = PreflightError(f"GUI-Owl nicht erreichbar. Tunnel starten: {TUNNEL}")
    exit_code(eval_run(tmp_path / "serie", "--env-file", str(env_file)))
    captured = capsys.readouterr()
    assert LEAK_PROBE not in captured.out
    assert LEAK_PROBE not in captured.err
    assert LEAK_PROBE not in caplog.text


# --- eval report ----------------------------------------------------------------------------------


def test_eval_report_collects_and_writes_into_same_folder(
    tmp_path: Path, report_spy: ReportSpy
) -> None:
    assert cli.main(["eval", "report", str(tmp_path)]) == 0
    assert report_spy.collected == [tmp_path]
    assert report_spy.written == [([], [], tmp_path)]


def test_eval_report_missing_folder_is_an_error(
    tmp_path: Path, report_spy: ReportSpy, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "gibt-es-nicht"
    assert exit_code(["eval", "report", str(missing)]) == 2
    assert report_spy.written == []
    assert "gibt-es-nicht" in capsys.readouterr().err


def test_eval_without_subcommand_is_rejected() -> None:
    assert exit_code(["eval"]) == 2
