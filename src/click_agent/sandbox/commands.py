"""Externe Befehle ausführen (Spezifikation: docs/SPEC-SANDBOX.md, Abschnitt 3)."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from typing import Protocol

_MAX_STDERR = 200


class CommandError(Exception):
    """Ein externer Befehl ist fehlgeschlagen."""


class CommandRunner(Protocol):
    def run(self, argv: Sequence[str], *, timeout: float) -> bytes: ...


class SubprocessRunner:
    """Führt Befehle ohne Shell aus und liefert stdout.

    Die Meldungen nennen nur `argv[0]`, nie die weiteren Argumente (Text kann privat sein).
    """

    def run(self, argv: Sequence[str], *, timeout: float) -> bytes:
        name = argv[0] if argv else "(leer)"
        try:
            done = subprocess.run(  # noqa: S603  (kein Shell, argv als Liste)
                list(argv), shell=False, capture_output=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired as error:
            raise CommandError(f"{name}: Zeitüberschreitung nach {timeout} s") from error
        except OSError as error:
            raise CommandError(
                f"{name}: konnte nicht gestartet werden ({type(error).__name__})"
            ) from error
        if done.returncode != 0:
            stderr = done.stderr.decode("utf-8", errors="replace")[:_MAX_STDERR]
            raise CommandError(f"{name}: Exit-Code {done.returncode}: {stderr}")
        return done.stdout
