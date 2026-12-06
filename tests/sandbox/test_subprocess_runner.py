"""`SubprocessRunner` mit echten, harmlosen Befehlen (docs/SPEC-SANDBOX.md, Abschnitt 3).

Es läuft nur `sys.executable -c ...`. Geprüft werden stdout, die Fehlerfälle als `CommandError`,
keine Shell und dass die Fehlermeldung keine Argumente außer dem Programmnamen enthält.
"""

from __future__ import annotations

import sys

import pytest

from click_agent.sandbox.commands import CommandError, CommandRunner, SubprocessRunner

SECRET = "GEHEIM-ARG-4711"  # noqa: S105  (Test-Markierung, kein echtes Geheimnis)


def test_subprocess_runner_satisfies_protocol() -> None:
    runner: CommandRunner = SubprocessRunner()
    assert runner is not None


def test_returns_stdout_bytes_unchanged() -> None:
    code = "import sys; sys.stdout.buffer.write(b'hallo\\x00\\xff\\n')"
    assert SubprocessRunner().run([sys.executable, "-c", code], timeout=30) == b"hallo\x00\xff\n"


def test_shell_syntax_in_arguments_is_passed_literally() -> None:
    payload = "$(echo hi); echo x && `id` | cat > datei"
    code = "import sys; sys.stdout.write(sys.argv[1])"
    out = SubprocessRunner().run((sys.executable, "-c", code, payload), timeout=30)
    assert out.decode() == payload


def test_nonzero_exit_raises_command_error_with_code_and_stderr() -> None:
    code = "import sys; sys.stderr.write('FEHLERTEXT'); sys.exit(37)"
    with pytest.raises(CommandError) as info:
        SubprocessRunner().run([sys.executable, "-c", code], timeout=30)
    message = str(info.value)
    assert "37" in message
    assert "FEHLERTEXT" in message


def test_stderr_in_message_is_truncated_to_200_characters() -> None:
    code = "import sys; sys.stderr.write('Q' * 1000); sys.exit(1)"
    with pytest.raises(CommandError) as info:
        SubprocessRunner().run([sys.executable, "-c", code], timeout=30)
    message = str(info.value)
    assert "Q" in message
    assert "Q" * 201 not in message


def test_error_message_names_program_but_no_other_argument() -> None:
    code = f"import sys; sys.exit(2)  # {SECRET}-im-code"
    with pytest.raises(CommandError) as info:
        SubprocessRunner().run([sys.executable, "-c", code, SECRET], timeout=30)
    message = str(info.value)
    assert sys.executable in message
    assert SECRET not in message
    assert SECRET not in repr(info.value)


def test_timeout_raises_command_error_without_arguments() -> None:
    code = "import time; time.sleep(10)"
    with pytest.raises(CommandError) as info:
        SubprocessRunner().run([sys.executable, "-c", code, SECRET], timeout=0.5)
    assert SECRET not in str(info.value)


def test_missing_program_raises_command_error() -> None:
    with pytest.raises(CommandError) as info:
        SubprocessRunner().run(["click-agent-gibt-es-nicht-4711", SECRET], timeout=5)
    assert SECRET not in str(info.value)
